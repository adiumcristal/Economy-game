from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ui.ui_tasks import *

from engine.actions import *

from engine.companies import *

from engine.resources import GameResourceTypes, Resource
from engine.buildings import Building, GameBuildingTypes, round_half_up, upgrade_type, apply_cost_factors, set_scale
from engine.market import Market
from engine.sabotage import SABOTAGE_CHANCE, SABOTAGE_COOLDOWN, sabotage_loot
from bot import Bot, set_bot_advantages
from engine.control import Control
from engine.plots import price_for_owner
from engine import magnificent, finance, technology
from engine.magnificent import Threat
from ui.turn_draft import TurnDraft

import math
import random

if TYPE_CHECKING:
    from ui.ui import GameUI


@dataclass
class GameConfig:
    """Defines the configuration for a game"""

    bot_dificulty: int = 3
    starting_money: int = 300000
    total_plots: int = 30
    # Debug options (create game screen)
    debug_control_bots: bool = False      # you play the bots' turns
    debug_show_inventories: bool = False  # see other companies' goods
    debug_player_money: int = 0           # players' starting money (0 = starting_money)
    # Length of the game: when this many rounds are over, the company with
    # the highest heritage wins (victory by heritage)
    max_rounds: int = 500
    # Victory by wealth: the first company whose heritage reaches this wins
    # (0 = off). Default: about what the best level 3 bot usually
    # has after 500 rounds (about 77 000 M in simulations), so it's a victory
    # for whoever plays better than that and gets there first
    wealth_target: int = 170_000_000_000
    # Victory by investment: own at least this percent of every other company
    # (counting the shares of the companies you control, see
    # engine/control.py) for investment_rounds rounds in a row. 0 = off
    investment_percent: int = 50
    investment_rounds: int = 150
    # Victory by magnificent buildings: the first company that owns this
    # many finished magnificent buildings wins. 0 = off
    magnificent_target: int = 4
    # Magnificent buildings in this game, by name (None = all of them)
    magnificent_enabled: list | None = None
    # Cheaper buildings (short games): every building costs less, magnificent
    # ones much less (see CHEAP_FACTORS)
    cheaper_buildings: bool = False
    # Victory by technology: the first company to research the final
    # technology wins (see engine/technology.py)
    tech_victory: bool = True
    # What technologies cost, as a part of technologies.csv (shorter games
    # have a cheaper tree)
    tech_cost_factor: float = 1.0


# Game length presets (create game screen): the rounds and the victory
# conditions that fit them. Shorter games make the victories easier, but not
# in proportion: the economy grows faster and faster, so the targets were
# measured with bots (tools/simulate.py --preset N). To add a preset (e.g.
# 750 or 1000 rounds), add a line and tune it with that tool.
# Measured with 7 level 3 bots, 20 games each (tools/simulate.py), how the
# games end (± 10 points):
#   100 rounds (cheaper buildings): wealth 40%, investment 35%, technology 12%, magnificent 8%
#   250 rounds: technology 30%, heritage 20%, investment 20%, wealth 20%, magnificent 6%
#   500 rounds: investment ~35%, technology ~30% (tech_cost_factor 0.65 gave 37%,
#               0.8 gave 4%), wealth 20%, magnificent and heritage the rest
# (measured with the technology tree, era-scaled buildings, levels up to 10
# and research funding, 24-32 games each). The tree grows much faster at
# the end (research buildings, funding), so its cost factor isn't
# proportional to the rounds.
# The wealth target is about what the usual leader has at the end.
PRESETS: dict[int, dict[str, int]] = {
    100: {"wealth_target": 1_200_000_000, "investment_rounds": 20, "magnificent_target": 3,
          "cheaper_buildings": True, "tech_cost_factor": 0.05},
    250: {"wealth_target": 28_000_000_000, "investment_rounds": 75, "magnificent_target": 4,
          "cheaper_buildings": False, "tech_cost_factor": 0.28},
    500: {"wealth_target": 170_000_000_000, "investment_rounds": 150, "magnificent_target": 4,
          "cheaper_buildings": False, "tech_cost_factor": 0.72},
}
DEFAULT_PRESET = 500

# Cheaper buildings: what normal and magnificent buildings cost (materials
# and manpower), as a part of their normal cost
CHEAP_FACTORS = {"normal": 0.9, "magnificent": 0.75}


def format_short_money(amount: float) -> str:
    """1 234 567 890 -> "1 235 M" """
    return f"{amount / 1e6:,.0f} M".replace(",", " ")


def preset_config(rounds: int, **fields) -> "GameConfig":
    """A GameConfig with the rounds and victory conditions of a preset."""
    return GameConfig(max_rounds=rounds, **{**PRESETS[rounds], **fields})


@dataclass
class VictoryStanding:
    """Who is winning one kind of victory (for the Victories screen).
    To add a new victory, add its standing in Game.victory_standings."""
    name: str                            # "Heritage", "Wealth"...
    how: str                             # how to win it, one sentence
    ranking: list[tuple["Company", int]]  # best first, with each one's score (€)
    target: int = 0                      # score that wins right away (0 = none)
    status: str = ""                     # e.g. "120 rounds left"
    details: dict = field(default_factory=dict)  # {company: extra line}
    progress: dict = field(default_factory=dict)  # {company: % towards the target}, if not score/target
    unit: str = "money"                  # what the scores are: "money" (€) or a count ("buildings")


@dataclass
class HistoryEvent:
    """Something important that happened (for the History screen)."""

    round: int  # the round it happened in (see Game.round)
    text: str


class Game:
    """The class that will run the game."""

    COMPANY_NAMES = [
        "Ruby", "Emerald", "Silver", "Golden", "Crimson",
        "Azure", "Ivory", "Amber", "Scarlet", "Violet",
        "Obsidian", "Crystal", "Velvet", "Hollow", "Silent",
        "Ancient", "Forgotten", "Hidden", "Eternal", "Distant",
        "Radiant", "Mystic", "Arcane", "Phantom", "Ethereal",
        "Iron", "Steel", "Copper", "Bronze", "Marble",
        "Onyx", "Jade", "Pearl", "Opal", "Sapphire",
        "Topaz", "Diamond", "Cobalt", "Indigo", "Turquoise",
        "Blackwood", "Whitehall", "Ashford", "Whitmore", "Blackwell",
        "Westbrook", "Eastwood", "Northstar", "Southgate", "Fairchild",
        "Morgan", "Anderson", "Thompson", "Harrison", "Bennett",
        "Crawford", "Montgomery", "Sinclair", "Sterling", "Wellington",
        "Rockefeller", "Kensington", "Harrington", "Windsor", "Lancaster",
        "Kingsley", "Bradford", "Winchester", "Chesterfield", "Cavendish",
        "Redwood", "Oakwood", "Greenwood", "Ravenwood", "Thornfield",
        "Raven", "Falcon", "Eagle", "Wolf", "Lion",
        "Phoenix", "Dragon", "Griffin", "Viper", "Serpent",
        "Atlas", "Titan", "Olympus", "Orion", "Apollo",
        "Hermes", "Prometheus", "Aether", "Helios", "Chronos",
        "Pioneer", "Frontier", "Summit", "Vanguard", "Legacy",
        "Fortune", "Liberty", "Prosperity", "Dominion", "Triumph",
        "Noble", "Royal", "Majestic", "Imperial", "Regal",
        "Prime", "Superior", "Supreme", "Premier", "Ultimate",
        "Dynamic", "United", "Universal", "Global", "Continental",
        "National", "International", "Metropolitan", "Central", "Pacific",
        "Atlantic", "Northern", "Southern", "Eastern", "Western",
        "Evergreen", "Everest", "Pinnacle", "Vertex", "Apex",
        "Quantum", "Nexus", "Nova", "Stellar", "Cosmic",
        "Solar", "Lunar", "Astral", "Celestial", "Galactic",
        "Midnight", "Twilight", "Shadow", "Dusk", "Dawn",
        "Whisper", "Echo", "Mirage", "Horizon", "Voyager",
        "Endeavor", "Odyssey", "Discovery", "Pioneer", "Pathfinder",
        "Ardent", "Valiant", "Resolute", "Fierce", "Bold",
        "Steadfast", "Enduring", "Relentless", "Unbroken", "Fearless",
        "Brighton", "Kingsford", "Ashbourne", "Rothwell", "Whitestone",
        "Blackstone", "Goldsmith", "Silverstone", "Rutherford", "Kingswell",
        "Crestwood", "Stonebridge", "Riverside", "Highland", "Lowell",
        "Monarch", "Sovereign", "Aristocrat", "Chancellor", "Ambassador",
        "Meridian", "Equinox", "Solstice", "Zenith", "Axiom",
        "Palisade", "Bastion", "Citadel", "Fortress", "Stronghold",
        "Redstone", "Greystone", "Bluewater", "Ironwood", "Stormwell"
    ]


    COMPANY_SUFFIXES = [
        "Corp", "Corporation", "Inc", "Incorporated", "Ltd",
        "Limited", "LLC", "PLC", "Group", "Holdings",
        "Industries", "Enterprises", "Associates", "Partners", "Ventures",
        "Capital", "Investments", "Resources", "Properties", "Estates",
        "International", "Global", "Worldwide", "National", "Continental",
        "Technologies", "Technology", "Systems", "Solutions", "Innovations",
        "Dynamics", "Engineering", "Mechanics", "Electronics", "Industrials",
        "Manufacturing", "Production", "Development", "Construction", "Infrastructure",
        "Logistics", "Distribution", "Transport", "Shipping", "Freight",
        "Trading", "Commerce", "Merchants", "Markets", "Exchange",
        "Financial", "Finance", "Banking", "Credit", "Trust",
        "Insurance", "Consulting", "Advisors", "Management", "Services",
        "Energy", "Power", "Petroleum", "Mining", "Metals",
        "Steelworks", "Foundries", "Chemicals", "Materials", "Minerals",
        "Agriculture", "Farming", "Plantations", "Foods", "Beverages",
        "Textiles", "Garments", "Apparel", "Fashion", "Fabrics",
        "Automotive", "Motors", "Vehicles", "Aerospace", "Aviation",
        "Telecommunications", "Communications", "Networks", "Broadcasting", "Media",
        "Entertainment", "Publishing", "Studios", "Pictures", "Records",
        "Software", "Computing", "Digital", "Cybernetics", "Robotics",
        "Research", "Laboratories", "Sciences", "Biotechnology", "Pharmaceuticals",
        "Healthcare", "Medical", "Clinics", "Hospitals", "Wellness",
        "Retail", "Wholesale", "Outlets", "Superstores", "Marketplaces",
        "Hotels", "Hospitality", "Resorts", "Leisure", "Tourism",
        "Realty", "Real Estate", "Developers", "Builders", "Contractors",
        "Architecture", "Design", "Interiors", "Decor", "Furnishings",
        "Security", "Defense", "Armaments", "Ammunition", "Aviation",
        "Shipping Lines", "Railways", "Airlines", "Transit", "Mobility",
        "Utilities", "Waterworks", "Sanitation", "Waste Management", "Recycling",
        "Forestry", "Timber", "Lumber", "Paper", "Packaging",
        "Printing", "Stationery", "Supplies", "Equipment", "Machinery",
        "Tools", "Hardware", "Appliances", "Components", "Electrics",
        "Holdings Group", "Investment Group", "Trading Company", "Business Group",
        "Industrial Group", "Financial Group", "Commercial Group", "Corporate Group",
        "Development Group", "Technology Group", "Resource Group", "Global Partners",
        "Strategic Ventures", "United Enterprises", "National Industries", "Premier Holdings",
        "Advanced Systems", "Integrated Solutions", "General Industries", "Associated Companies",
        "Consolidated Industries", "Standard Corporation", "Central Holdings", "Universal Enterprises",
        "Commercial Industries", "Industrial Partners", "International Trading", "Global Resources",
        "Economic Development", "Strategic Industries", "Modern Manufacturing", "Advanced Technologies"
    ]

    def start_game(self, game_ui, player_amount: int = 2, bot_amount: int = 5, game_config: GameConfig | None = None):
        self.game_ui = game_ui

        game_rng = random.Random()
        self.rng = game_rng

        if game_config is None:
            game_config = GameConfig()
        self.game_config = game_config
        # Building costs of this game (they're shared: set them every game)
        if game_config.cheaper_buildings:
            apply_cost_factors(CHEAP_FACTORS["normal"], CHEAP_FACTORS["magnificent"])
        else:
            apply_cost_factors()
        technology.set_cost_factor(game_config.tech_cost_factor)

        company_names = game_ui.do_task(AskCompanyNames(player_amount))

        if not isinstance(company_names, list):
            raise Exception("Actions must come in the form of a list, even if it is only one.")
        else:
            if not isinstance(company_names[0], CompanyNames):
                raise Exception("Ilegal action. Expected CompanyName")

        self.companies:list[Company] = []

        for name in company_names[0].names:
            starting_plot = self._starting_plot(f"{name}'s fields")
            # Every player starts with a Crops building on their first plot (bots too, below)
            starting_plot.buildings.append(Building(GameBuildingTypes.CROPS.building))
            money = self.game_config.debug_player_money or self.game_config.starting_money
            self.companies.append(Company(name=name, type=CompanyType.PLAYER, money=money, plots=[starting_plot]))
        for bot in range(bot_amount):
            new_company_name = random.choice(self.COMPANY_NAMES)
            new_company_suffix = random.choice(self.COMPANY_SUFFIXES)
            starting_plot = self._starting_plot(f"{new_company_name} fields")
            # Bots also start with a Crops building on their first plot
            starting_plot.buildings.append(Building(GameBuildingTypes.CROPS.building))
            bot = Company(name=f"{new_company_name} {new_company_suffix}", type=CompanyType.BOT, money=self.game_config.starting_money, plots=[starting_plot])
            set_bot_advantages(bot, self.game_config.bot_dificulty)
            # Some bots try to win by investment (see bot.py)
            roll = self.rng.random()
            if roll < self.INVESTOR_CHANCE:
                bot.strategy = "investor"
            elif self.game_config.tech_victory and roll < self.INVESTOR_CHANCE + self.SCIENTIST_CHANCE:
                bot.strategy = "scientist"
            self.companies.append(bot)

        random.shuffle(self.companies)

        # Goods markets (exterior and interior), see engine/market.py
        self.market = Market(game_rng)

        self.available_plots:list[Plot] = []

        for i in range(self.game_config.total_plots):
            self.available_plots.append(self._new_market_plot())



        # Important events, oldest first (see HistoryEvent)
        self.history: list[HistoryEvent] = []

        self.playing = True
        self.turn = 0
        self.total_turns = 0
        self.next_plot_turn = self._roll_next_plot_turn()
        self._setup_magnificent()
        # Victory by investment: round when each company started owning
        # enough of everyone (see _check_investment_victory)
        self.investment_since: dict[Company, int] = {}
        # Heritage everyone starts with: 0% of the way to the wealth target
        self.starting_heritage = min(self.heritage(c)["total"] for c in self.companies)

        self.run()

    def __getstate__(self):
        # Not saved: the UI, the turn snapshot and caches
        skip = ("game_ui", "snapshot", "_threats_cache", "_threats_round")
        return {k: v for k, v in self.__dict__.items() if k not in skip}

    def resume(self, game_ui) -> None:
        """Go on with a loaded game (see engine/save.py)."""
        self.game_ui = game_ui
        self.run()

    def run(self) -> None:
        """Play turns until the game is over."""
        # The game ends when the last round is over, or when someone wins
        # earlier (e.g. by wealth, checked after every turn): see _end_game
        while self.playing:
            self._game_loop()
            if not self.playing:
                break
            self.total_turns += 1
            self.turn = self.total_turns % len(self.companies)
            # Every NEW_PLOT_TURNS turns (random, counted in turns, not
            # rounds) a new plot goes on sale
            if self.turn == 0:
                self._unlock_magnificent()
            if self.total_turns >= self.next_plot_turn:
                self._add_market_plot()
                self.next_plot_turn = self._roll_next_plot_turn()
            # The last round is over: victory by heritage
            if self.turn == 0 and self.round > self.game_config.max_rounds:
                self._end_game()

    # A new plot goes on sale every NEW_PLOT_TURNS turns ± NEW_PLOT_JITTER
    # (random each time), so the market doesn't run out of plots
    NEW_PLOT_TURNS = 20
    NEW_PLOT_JITTER = 5

    def _roll_next_plot_turn(self) -> int:
        """Turn (total_turns) when the next plot goes on sale."""
        return self.total_turns + self.rng.randint(self.NEW_PLOT_TURNS - self.NEW_PLOT_JITTER,
                                                   self.NEW_PLOT_TURNS + self.NEW_PLOT_JITTER)

    @property
    def round(self) -> int:
        """Current round: one round = every company plays one turn.
        Round 1 is everyone's first turn."""
        return self.total_turns // len(self.companies) + 1

    def _new_market_plot(self) -> Plot:
        """A random plot for the market: 0-3 resources, random size and
        random features."""
        rng = self.rng
        resources_amount = rng.randint(0, 3)
        new_plot_resources: list[Resource] = []
        new_resource_types: list[GameResourceTypes] = rng.sample(list(GameResourceTypes), resources_amount)
        for i in range(resources_amount):
            new_plot_resources.append(Resource(new_resource_types[i], rng.randint(1, 5)))
        return Plot(name="", size=rng.randint(4, 50), resources=new_plot_resources, rng=rng)

    # Chance of each bot to play for the victory by investment (see bot.py)
    INVESTOR_CHANCE = 0.3
    # ... and to play for the victory by technology
    SCIENTIST_CHANCE = 0.25

    # Every company (players and bots) starts with the same plot: size 20,
    # 5 wild cows to mine, and no features (nobody starts with luck)
    STARTING_PLOT_SIZE = 20
    STARTING_COWS = 5


    def _starting_plot(self, name: str) -> Plot:
        return Plot(name=name, size=self.STARTING_PLOT_SIZE, relief=0,
                    resources=[Resource(GameResourceTypes.WILD_COW, self.STARTING_COWS)],
                    rng=self.rng, features=[])

    # ---------- Heritage (victory by heritage) ----------

    def _heritage_without_shares(self, company: Company) -> dict[str, int]:
        """Everything a company owns except its shares of other companies."""
        return own_heritage(company, self.market)

    def heritage(self, company: Company) -> dict[str, int]:
        """Total heritage of a company and its parts: money, plots, buildings
        (what was spent on them), goods (at market price), shares of other
        companies, and minus the part of its own things that belongs to its
        shareholders. Like in accounting, every euro counts once: if A owns
        30% of B, A counts 30% of B's things and B only its 70%.
        Shares are valued with the other company's own things (without its
        shares), so cross-ownership doesn't count anything twice.
        "total" is the sum of the parts."""
        parts = self._heritage_without_shares(company)
        own = sum(parts.values())
        parts["shares"] = sum(
            round(sum(self._heritage_without_shares(other).values()) * other.shareholders[company] / 100)
            for other in self.companies if company in other.shareholders
        )
        parts["shareholders"] = -round(own * company.owned_by_others / 100)
        parts["total"] = sum(parts.values())
        return parts

    @property
    def rounds_left(self) -> int:
        """Rounds left after the current one."""
        return max(0, self.game_config.max_rounds - self.round)

    def victory_standings(self) -> list[VictoryStanding]:
        """Who is winning each victory right now, best first."""
        by_heritage = sorted(((c, self.heritage(c)["total"]) for c in self.companies),
                             key=lambda cv: cv[1], reverse=True)
        left = self.rounds_left
        standings = [VictoryStanding(
            "Heritage", "The highest total heritage when the last round is over.", by_heritage,
            status=f"{left} rounds left" if left else "Last round!")]
        target = self.game_config.wealth_target
        if target:
            standings.append(VictoryStanding(
                "Wealth", "The first company whose heritage reaches the target wins at once. "
                          "The % is logarithmic: doubling your heritage always adds the same.",
                by_heritage, target=target,
                progress={c: self.wealth_progress(h) for c, h in by_heritage}))
        percent = self.game_config.investment_percent
        if percent:
            standings.append(self._investment_standing(percent))
        if self.game_config.magnificent_target:
            standings.append(self._magnificent_standing(self.game_config.magnificent_target))
        if self.game_config.tech_victory:
            standings.append(self._tech_standing())
        return standings

    def _tech_standing(self) -> VictoryStanding:
        """Who is closest to the final technology (points spent on its path)."""
        progress = {c: round(100 * technology.victory_progress(c.researched, c.research_progress))
                    for c in self.companies}
        ranking = sorted(self.companies, key=lambda c: (progress[c], len(c.researched)), reverse=True)
        details = {}
        for c in self.companies:
            now = f"researching {c.research.name}" if c.research else "[$error]researching nothing[/]"
            details[c] = now
        path = technology.VICTORY_PATH
        return VictoryStanding(
            "Technology", f"The first company to research {technology.FINAL_TECH} wins at once "
                          f"(with the {len(path) - 1} technologies it needs first). "
                          f"The % counts the points spent on them.",
            [(c, len(c.researched & path)) for c in ranking], target=len(path),
            details=details, progress=progress, unit="technologies")

    def _magnificent_standing(self, target: int) -> VictoryStanding:
        """Who has more magnificent buildings (and which ones)."""
        owned = {c: self.magnificent_of(c) for c in self.companies}
        building = {c: [b for p in c.plots for b in p.buildings
                        if b.building_type.is_magnificent and b.under_construction] for c in self.companies}
        ranking = sorted(self.companies, key=lambda c: (len(owned[c]), len(building[c])), reverse=True)
        details = {}
        for c in self.companies:
            parts = [", ".join(b.building_type.name for b in owned[c]) or "None yet"]
            if building[c]:
                parts.append("building: " + ", ".join(b.building_type.name for b in building[c]))
            details[c] = "  ·  ".join(parts)
        return VictoryStanding(
            "Magnificent", f"The first company with {target} finished magnificent buildings wins at once.",
            [(c, len(owned[c])) for c in ranking], target=target, details=details, unit="buildings")

    def _investment_standing(self, percent: int) -> VictoryStanding:
        """Who has more invested (the value of its shares) and, if someone
        already owns enough of everyone, that one first."""
        control = self.control()
        others = len(self.companies) - 1
        invested = {c: self.heritage(c)["shares"] for c in self.companies}
        qualified = [c for c in self.companies if c in self.investment_since]
        ranking = sorted(self.companies, key=lambda c: (c in qualified, invested[c]), reverse=True)
        details = {}
        for c in self.companies:
            left = self.investment_rounds_left(c)
            if left is not None:
                details[c] = f"[b $success]Owns {percent}% of everyone[/]: wins in {left} rounds"
            else:
                details[c] = (f"Controls {len(control.controlled[c])} of {others} companies  ·  "
                              f"at least {control.lowest_stake(c)}% of everyone")
        if qualified:
            leader = qualified[0]
            status = (f"[b $success]{leader.name}[/] owns {percent}% of everyone: "
                      f"wins in {self.investment_rounds_left(leader)} rounds")
        else:
            status = "Nobody owns that much of everyone yet. Money invested by each company:"
        return VictoryStanding(
            "Investment",
            f"Own at least {percent}% of every company (shares of the companies you control count) "
            f"for {self.game_config.investment_rounds} rounds in a row.",
            [(c, invested[c]) for c in ranking], status=status, details=details)

    def control(self) -> Control:
        """Who controls whom right now (real shares)."""
        return Control(self.companies, lambda c: c.shareholders)

    def _check_investment_victory(self):
        """After every turn: a company that owns at least investment_percent
        of every other company (counting the ones it controls) for
        investment_rounds rounds in a row wins."""
        percent = self.game_config.investment_percent
        if not percent or not self.playing or len(self.companies) < 2:
            return
        control = self.control()
        for company in self.companies:
            enough = control.lowest_stake(company) >= percent
            if enough and company not in self.investment_since:
                self.investment_since[company] = self.round
                text = (f"{company.name} owns {percent}% of every company: it wins by investment "
                        f"if it keeps it {self.game_config.investment_rounds} rounds")
                self.history.append(HistoryEvent(self.round, text))
                self.game_ui.do_task(ShowMessage("Investment", text))
            elif not enough and company in self.investment_since:
                del self.investment_since[company]
                self.history.append(HistoryEvent(
                    self.round, f"{company.name} no longer owns {percent}% of every company"))
        # Won as soon as the last round needed is over (checked with the round
        # the next turn is in), so it never shows "0 rounds left"
        next_round = (self.total_turns + 1) // len(self.companies) + 1
        winners = [c for c, since in self.investment_since.items()
                   if next_round - since >= self.game_config.investment_rounds]
        if winners:
            self._end_game("investment", winners[0])

    def _round_threats(self) -> dict:
        """threats(), computed once per round (it's slow: every heritage)."""
        if getattr(self, "_threats_round", None) != self.round:
            self._threats_round = self.round
            self._threats_cache = self.threats()
        return self._threats_cache

    def threats(self) -> dict:
        """How close each company is to winning (0-1), by its best victory:
        heritage (compared with the richest, more as the end comes), wealth
        (log %), investment (lowest stake / percent needed) or magnificent
        (owned / needed). Bots sabotage mostly the ones closest to winning."""
        cfg = self.game_config
        heritage = {c: self.heritage(c)["total"] for c in self.companies}
        richest = max(heritage.values()) or 1
        control = self.control() if cfg.investment_percent else None
        progress = min(1.0, self.round / cfg.max_rounds)
        result = {}
        for c in self.companies:
            scores = [heritage[c] / richest * (0.5 + 0.5 * progress)]
            if cfg.wealth_target:
                scores.append(self.wealth_progress(heritage[c]) / 100)
            if control is not None:
                scores.append(1.0 if c in self.investment_since
                              else min(1.0, control.lowest_stake(c) / cfg.investment_percent))
            if cfg.magnificent_target:
                scores.append(min(1.0, len(self.magnificent_of(c)) / cfg.magnificent_target))
            if cfg.tech_victory:
                scores.append(technology.victory_progress(c.researched, c.research_progress))
            result[c] = max(scores)
        return result

    def magnificent_of(self, company: Company) -> list:
        """Its finished magnificent buildings."""
        return [b for p in company.plots for b in p.buildings
                if b.building_type.is_magnificent and not b.under_construction]

    def _check_magnificent_victory(self):
        """After every turn: owning magnificent_target finished magnificent
        buildings wins."""
        target = self.game_config.magnificent_target
        if not target or not self.playing:
            return
        target = min(target, len(magnificent.SCHEDULE)) or target  # not more than the game has
        winners = [c for c in self.companies if len(self.magnificent_of(c)) >= target]
        if winners:
            self._end_game("magnificent", winners[0])

    def investment_rounds_left(self, company: Company) -> int | None:
        """Rounds `company` still has to keep its shares to win by
        investment, or None if it doesn't own enough of everyone."""
        since = self.investment_since.get(company)
        if since is None:
            return None
        return max(1, self.game_config.investment_rounds - (self.round - since))

    def wealth_progress(self, heritage: int) -> int:
        """How far a heritage is towards the wealth target (0-100), measured
        logarithmically: 0% with the starting heritage, 100% at the target.
        Doubling the heritage counts the same at the start as at the end (the
        economy grows by multiplying, so a linear % stays near 0 most of the game)."""
        target = self.game_config.wealth_target
        start = max(1, getattr(self, "starting_heritage", 1))
        if not target or heritage <= start:
            return 0
        if heritage >= target or target <= start:
            return 100
        return int(100 * math.log(heritage / start) / math.log(target / start))

    def _check_wealth_victory(self):
        """After every turn: if a company's heritage reached the target, it
        wins (if several did, the richest)."""
        target = self.game_config.wealth_target
        if not target or not self.playing:
            return
        if any(self.heritage(c)["total"] >= target for c in self.companies):
            self._end_game("wealth")

    def _end_game(self, victory: str = "heritage", winner: Company | None = None):
        """The game is over: the company with the highest heritage wins
        (victory by heritage at the end, or by wealth when reaching the
        target), or `winner` (victory by investment). The ranking is by
        heritage, with the winner first."""
        ranking = sorted(((self.heritage(c), c) for c in self.companies),
                         key=lambda hc: (hc[1] is winner, hc[0]["total"]), reverse=True)
        winner = ranking[0][1]
        self.history.append(HistoryEvent(min(self.round, self.game_config.max_rounds),
                                         f"{winner.name} won by {victory}"))
        self.playing = False
        self.game_ui.do_task(ShowVictory(winner, victory, [(c, h) for h, c in ranking]))

    def _add_market_plot(self):
        new_plot = self._new_market_plot()
        self.available_plots.append(new_plot)
        text = f"New plot for sale: {new_plot.name}"
        self.history.append(HistoryEvent(self.round, text))
        self.game_ui.do_task(ShowMessage("New plot", text))

    def _game_loop(self):
        company = self.companies[self.turn]
        # A player's turn: save the game as it is now, before anything of
        # the turn happens (a loaded game starts again from here)
        if company.type == CompanyType.PLAYER:
            from engine import save
            self.snapshot = save.dumps(self)
            save.autosave(self)
        magnificent.GENERATION += 1  # cached magnificent effects are old now
        company.sabotage_cooldown = max(0, company.sabotage_cooldown - 1)

        # Start of the turn: exterior prices change (not on the very first
        # turn, so the game starts at the base prices) and whatever this
        # company listed in its last turn and nobody bought is sold outside
        if self.total_turns > 0 and self.turn == 0:  # once per round
            self.market.update_prices()
        self.market.sell_unsold_to_exterior(company)
        self._continue_construction(company)
        # Buildings finished just now: cached effects and counts are old
        # (they were computed when selling, a moment ago)
        magnificent.GENERATION += 1

        # Buildings that exist before this turn's actions: only these produce
        # at the end of the turn (new ones start producing next turn)
        producing = [(plot, b) for plot in company.plots for b in plot.buildings]

        # The UI returns the actions done during the turn (End turn). Bots
        # decide theirs themselves (unless the debug option says otherwise)
        if company.type == CompanyType.BOT and not self.game_config.debug_control_bots:
            actions = self._bot_turn(company)
        else:
            actions = self.game_ui.do_task(ShowTurn())
        self._apply_actions(company, actions or [])
        magnificent.GENERATION += 1  # buildings may have changed (cached counts are old)
        points = self._produce(company, producing)
        self._research(company, points)
        self._pay_dividends(company)
        self._finance(company)
        self._finish_magnificent(company)
        self._resolve_prepared_sabotages(company)
        self._check_wealth_victory()
        self._check_investment_victory()
        self._check_magnificent_victory()
        self._check_tech_victory()

    # ---------- Technologies (see engine/technology.py) ----------

    def research_points(self, company: Company, from_buildings: float) -> int:
        """Points of this turn: the base, TECH effects, research buildings
        and the ones paid for (FundResearch)."""
        return int(technology.BASE_POINTS + company.effects.tech + from_buildings + company.funded_points)

    def _research(self, company: Company, from_buildings: float):
        """End of the turn: the technology points go to the technology being
        researched. Without one they're lost (only the points left over from
        a finished technology are kept)."""
        tech = company.research
        if tech is None or tech in company.researched:
            company.research = None
            company.funded_points = 0
            return
        points = self.research_points(company, from_buildings) + company.research_bank
        company.research_bank = 0
        company.funded_points = 0
        progress = company.research_progress.get(tech, 0) + points
        if progress < tech.cost:
            company.research_progress[tech] = progress
            return
        company.research_progress.pop(tech, None)
        company.research_bank = progress - tech.cost
        company.researched.add(tech)
        company.research = None
        magnificent.GENERATION += 1
        # History: only the first company to research each one (and the
        # players' own), else it would fill up with them
        first = not any(tech in c.researched for c in self.companies if c is not company)
        if first or company.type == CompanyType.PLAYER:
            self.history.append(HistoryEvent(self.round, f"{company.name} researched {tech.name}"
                                                         + (" (the first one)" if first else "")))
        if company.type == CompanyType.PLAYER:
            new = [b.name for b in tech.buildings] + [g.good.name for g in tech.goods]
            unlocks = f" New: {', '.join(new)}." if new else ""
            self.game_ui.do_task(ShowMessage("Technology", f"You researched {tech.name}.{unlocks} "
                                                           f"Choose the next one!"))
        elif first and tech.era is technology.Era.DIGITAL:
            self.game_ui.do_task(ShowMessage("Technology", f"{company.name} researched {tech.name}"))

    def _check_tech_victory(self):
        if not self.game_config.tech_victory or not self.playing:
            return
        winners = [c for c in self.companies if technology.FINAL in c.researched]
        if winners:
            self._end_game("technology", winners[0])

    # Part of the profit investors get (defined in engine/companies.py)
    DIVIDEND_RATE = DIVIDEND_RATE

    def _bot_turn(self, company: Company) -> list[Action]:
        """A bot plays its turn (see bot.py) and returns its actions."""
        draft = TurnDraft(company, self.available_plots, self.market, self.companies)
        investment_rounds = self.game_config.investment_rounds if self.game_config.investment_percent else 0
        Bot(draft, self.game_config.bot_dificulty, self.rng, self.rounds_left, investment_rounds,
            self.game_config.magnificent_target, self._round_threats(), self.game_config.tech_victory).play()
        # Only important investments are shown to the players (all of them
        # are in the History screen anyway)
        for action in draft.actions:
            if isinstance(action, InvestIn) and self._is_important(action):
                self.game_ui.do_task(ShowMessage(
                    "Investment", f"{company.name} invested {action.percent}% in {action.target.name}"))
        return draft.actions

    # An investment is shown as a notification if it's in a player's company,
    # or if it's big: at least this percent of the company. (A percent, not
    # an amount of money: as the economy grows, amounts would keep growing
    # and more and more notifications would appear)
    BIG_INVESTMENT_PERCENT = 20

    def _is_important(self, action: InvestIn) -> bool:
        return (action.target.type == CompanyType.PLAYER
                or action.percent >= self.BIG_INVESTMENT_PERCENT)

    def _pay_dividends(self, company: Company):
        """End of the turn: pay the investors their part of the profit.
        Profit = money earned (sales, dividends received...) minus money spent
        buying goods and plots, since the last payment, never below 0. So
        producing and selling never makes the company lose money."""
        company.last_profit = company.income - company.spending   # shown in the turn menu
        profit = max(0, company.income - company.spending)
        company.income = 0
        company.spending = 0
        if profit == 0:
            return
        for holder, percent in list(company.shareholders.items()):
            payment = min(company.money, round_half_up(profit * percent / 100 * self.DIVIDEND_RATE))
            company.money -= payment
            holder.money += payment
            # Dividends are earnings of the holder: part of them goes to the
            # holder's own investors when the holder's turn ends
            holder.income += payment

    def _resolve_sabotage(self, saboteur: Company, action: Sabotage):
        """Success: the building is destroyed and the saboteur gets all its
        materials. Failure: nothing happens (the money is already spent).
        The players involved are told; successes go to the history."""
        target, plot, building = action.target, action.plot, action.building
        name = building.building_type.name
        # The building may have been sold or destroyed in the meantime
        if plot not in target.plots or building not in plot.buildings:
            return
        if self.rng.random() < SABOTAGE_CHANCE * (1 - target.effects.defense):
            plot.buildings.remove(building)
            for good, n in sabotage_loot(building):
                saboteur.inventory[good] = saboteur.amount_of(good) + n
            text = f"{saboteur.name} sabotaged {target.name}'s {name} on {plot.name}"
            self.history.append(HistoryEvent(self.round, text))
            if CompanyType.PLAYER in (saboteur.type, target.type):
                self.game_ui.do_task(ShowMessage("Sabotage", text))
        else:
            if saboteur.type == CompanyType.PLAYER:
                self.game_ui.do_task(ShowMessage(
                    "Sabotage", f"Your sabotage of {target.name}'s {name} failed"))
            if target.type == CompanyType.PLAYER:
                self.game_ui.do_task(ShowMessage(
                    "Sabotage", f"{saboteur.name} tried to sabotage your {name}"))

    # ---------- Interest, loans and taxes (see engine/finance.py) ----------

    def _finance(self, company: Company):
        """End of the turn: interest on money, interest on the debt, the
        progressive tax, and the bank seizing plots of who owes too much."""
        if company.money > 0:
            earned = round(company.money * finance.CASH_RATE)
            company.money += earned
            company.income += earned
        if company.debt > 0:
            interest = round(company.debt * finance.LOAN_RATE)
            paid = min(max(0, company.money), interest)
            company.money -= paid
            company.spending += paid
            company.debt += interest - paid  # what it can't pay is added to the debt
        own = {c: max(0, sum(self._heritage_without_shares(c).values())) for c in self.companies}
        total = sum(own.values())
        if total > 0 and own[company] > 0:
            tax = round(own[company] * finance.TAX_RATE * own[company] / total)
            tax = min(max(0, company.money), tax)
            company.money -= tax
            company.spending += tax
        self._seize_if_needed(company)

    def _seize_if_needed(self, company: Company):
        """If the debt is above SEIZE_SHARE of what it owns, the bank sells
        its plots (the cheapest with no magnificent building first) and pays
        the debt with SEIZE_VALUE of what they're worth. It keeps one plot."""
        def owned() -> int:  # what it owns, without the debt
            return sum(self._heritage_without_shares(company).values()) + company.debt
        seized = []
        while company.debt > owned() * finance.SEIZE_SHARE and len(company.plots) > 1:
            plots = [p for p in company.plots if not any(b.building_type.is_magnificent for b in p.buildings)]
            if not plots:
                break
            plot = min(plots, key=lambda p: p.price)
            value = plot.price + sum(b.materials_value(self.market) for b in plot.buildings)
            company.debt -= round(value * finance.SEIZE_VALUE)
            plot.buildings.clear()
            company.plots.remove(plot)
            self.available_plots.append(plot)
            seized.append(plot.name)
        if company.debt < 0:  # the sale paid more than the debt
            company.money -= company.debt
            company.debt = 0
        if seized:
            text = f"The bank seized {company.name}'s plots for its debts: {', '.join(seized)}"
            self.history.append(HistoryEvent(self.round, text))
            if company.type == CompanyType.PLAYER:
                self.game_ui.do_task(ShowMessage("Bank", text))

    # ---------- Magnificent buildings (see engine/magnificent.py) ----------

    def _setup_magnificent(self):
        """Which magnificent buildings this game has and when they appear."""
        names = self.game_config.magnificent_enabled
        enabled = [t for t in magnificent.MAGNIFICENT_TYPES if names is None or t.name in names]
        magnificent.SCHEDULE[:] = magnificent.schedule(enabled, self.game_config.max_rounds)
        magnificent.APPEARED.clear()

    def _unlock_magnificent(self):
        """Start of a round: the magnificent buildings due appear, priced
        for the economy of this moment (see engine/magnificent.py)."""
        for round_, building_type in magnificent.SCHEDULE:
            if round_ > self.round or building_type in magnificent.APPEARED:
                continue
            average = sum(sum(self._heritage_without_shares(c).values()) for c in self.companies) / len(self.companies)
            base_value = sum(self.market.price(g) * n for g, n in building_type.base_materials) \
                * getattr(building_type, "cost_factor", 1.0)
            set_scale(building_type, max(0.05, average * magnificent.cost_share(building_type) / max(1, base_value)))
            magnificent.APPEARED.add(building_type)
            cost = sum(self.market.price(g) * n for g, n in building_type.materials)
            text = (f"New magnificent building: {building_type.name} "
                    f"(materials worth about {format_short_money(cost)})")
            self.history.append(HistoryEvent(self.round, text))
            self.game_ui.do_task(ShowMessage("Magnificent building", text))

    def _finish_magnificent(self, company: Company):
        """End of the turn: if this company finished a magnificent building,
        it's the only one in the game: the other companies building it lose
        it and get part of its materials back."""
        for plot in company.plots:
            for building in plot.buildings:
                btype = building.building_type
                if not btype.is_magnificent or building.under_construction or building.announced:
                    continue
                building.announced = True
                magnificent.GENERATION += 1
                text = f"{company.name} finished the {btype.name}"
                self.history.append(HistoryEvent(self.round, text))
                self.game_ui.do_task(ShowMessage("Magnificent building", text))
                for other in self.companies:
                    if other is company:
                        continue
                    for other_plot in other.plots:
                        for b in list(other_plot.buildings):
                            if b.building_type is btype:
                                other_plot.buildings.remove(b)
                                refund = [(g, int(n * magnificent.REFUND_SHARE)) for g, n in btype.materials]
                                for g, n in refund:
                                    if n > 0:
                                        other.inventory[g] = other.amount_of(g) + n
                                if other.type == CompanyType.PLAYER:
                                    self.game_ui.do_task(ShowMessage(
                                        "Magnificent building",
                                        f"{company.name} finished the {btype.name} first: you got "
                                        f"{int(magnificent.REFUND_SHARE * 100)}% of its materials back"))

    def _resolve_prepared_sabotages(self, saboteur: Company):
        """End of the saboteur's turn: the sabotages it prepared that are due
        this round succeed or fail."""
        for target in self.companies:
            for plot in target.plots:
                for building in list(plot.buildings):
                    for threat in list(building.threats):
                        if threat.saboteur is not saboteur or self.round < threat.finish_round:
                            continue
                        building.threats.remove(threat)
                        name = building.building_type.name
                        chance = magnificent.sabotage_chance(building.protection, target.effects.defense)
                        if self.rng.random() < chance:
                            plot.buildings.remove(building)
                            magnificent.GENERATION += 1
                            for good, n in building.materials_spent():
                                saboteur.inventory[good] = saboteur.amount_of(good) + n
                            text = (f"{saboteur.name} destroyed {target.name}'s {name}: "
                                    f"anyone can build it again")
                            self.history.append(HistoryEvent(self.round, text))
                            self.game_ui.do_task(ShowMessage("Sabotage", text))
                            break
                        text = f"The sabotage of {target.name}'s {name} by {saboteur.name} failed"
                        self.history.append(HistoryEvent(self.round, text))
                        if CompanyType.PLAYER in (saboteur.type, target.type):
                            self.game_ui.do_task(ShowMessage("Sabotage", text))

    def _remove_shares(self, company: Company, holder: Company, percent: int):
        company.shareholders[holder] -= percent
        if company.shareholders[holder] <= 0:
            del company.shareholders[holder]

    def _continue_construction(self, company: Company):
        """Start of the turn: the company's manpower goes first, automatically,
        to its buildings under construction. What's left can be used in the turn."""
        available = company.manpower_per_turn
        for plot in company.plots:
            for building in plot.buildings:
                if building.under_construction and available > 0:
                    used = min(available, building.manpower_remaining)
                    building.manpower_remaining -= used
                    available -= used
                if building.upgrading and available > 0:
                    used = min(available, building.upgrade_remaining)
                    building.upgrade_remaining -= used
                    available -= used
                    if building.upgrade_remaining == 0:
                        building.upgrading = False
                        building.level += 1
        company.manpower = available

    def _produce(self, company: Company, buildings: list[tuple[Plot, Building]]):
        """End of the turn: every active building uses its inputs and produces
        its outputs (both bigger with each level).
        Missing inputs are bought (interior first, it's cheaper, then
        exterior) if there's money; if not, the building doesn't produce.
        With autosell, the outputs go to the interior market.
        Returns the technology points its research buildings made."""
        points = 0
        for plot, building in buildings:
            # Skip buildings on plots the company sold this turn, still
            # under construction, or turned off
            if plot not in company.plots or building not in plot.buildings:
                continue
            if building.under_construction or not building.active:
                continue
            # Maintenance first: without the money, it doesn't produce
            upkeep = finance.maintenance(self.market, building)
            if upkeep > company.money:
                continue
            company.money -= upkeep
            company.spending += upkeep
            # Inputs this turn (more at higher levels). Rates can have
            # decimals: whole units now, the rest carried to the next turn
            carry = dict(building.input_carry)
            inputs = [(good, Building.take_whole(rate, carry, good)) for good, rate in building.real_inputs]
            if not self._get_inputs(company, inputs):
                continue
            building.input_carry = carry
            for good, amount in inputs:
                company.inventory[good] = company.amount_of(good) - amount
                if company.inventory[good] <= 0:
                    del company.inventory[good]
            # With the plot's bonus (features) and the company's (bots)
            boost = plot.boost_for(building.building_type) + company.production_boost(building.building_type)
            if building.building_type.research:
                rate = Building.research_at(building.building_type, building.level, boost)
                points += Building.take_whole(rate, building.output_carry, "research")
            for good, rate in Building.output_at(building.building_type, building.level, boost):
                amount = Building.take_whole(rate, building.output_carry, good)
                if amount <= 0:
                    continue
                if building.autosell:
                    self.market.list_for_sale(company, good, amount)
                else:
                    company.inventory[good] = company.amount_of(good) + amount
        return points

    def _get_inputs(self, company: Company, inputs) -> bool:
        """Make sure the company has these inputs, buying what's missing.
        Returns False (and buys nothing) if it can't pay for them."""
        plan = []  # (good, amount, listing or None for the exterior, cost)
        for good, needed in inputs:
            missing = needed - company.amount_of(good)
            for listing in self.market.listings:
                if missing <= 0:
                    break
                if listing.good is good and listing.seller is not company:
                    taken = min(missing, listing.amount)
                    plan.append((good, taken, listing, company.buy_price(taken * self.market.interior_price(good))))
                    missing -= taken
            if missing > 0:
                plan.append((good, missing, None, company.buy_price(missing * self.market.exterior_buy_price(good))))
        total = sum(cost for *_, cost in plan)
        if total > company.money:
            return False
        for good, amount, listing, cost in plan:
            if listing is not None:
                self.market.buy_from_listing(listing, amount)
            company.money -= cost
            company.spending += cost
            company.inventory[good] = company.amount_of(good) + amount
        return True

    def _apply_actions(self, company: Company, actions: list[Action]):
        """Apply a turn's actions to the real company and the market.
        The UI already checked them on its copy, so they're valid here."""
        for action in actions:
            if isinstance(action, BuyPlot):
                cost = company.buy_price(price_for_owner(action.plot, len(company.plots)))
                company.money -= cost
                company.spending += cost
                company.add_plot(action.plot)
                self.available_plots.remove(action.plot)

            elif isinstance(action, SellPlot):
                earned = company.sell_price(action.plot.price)
                company.money += earned
                company.income += earned
                company.remove_plot(company.plots.index(action.plot))
                self.available_plots.append(action.plot)

            elif isinstance(action, BuildBuilding):
                for good, amount in action.building_type.materials:
                    company.inventory[good] = company.amount_of(good) - amount
                    if company.inventory[good] <= 0:
                        del company.inventory[good]
                # If the manpower wasn't enough, it stays under construction
                action.plot.buildings.append(Building(action.building_type, manpower_remaining=action.remaining))

            elif isinstance(action, BuyGood):
                if action.exterior:
                    cost = company.buy_price(self.market.exterior_buy_price(action.good) * action.amount)
                else:
                    cost = company.buy_price(self.market.buy_from_listing(action.listing, action.amount))
                company.money -= cost
                company.spending += cost
                company.inventory[action.good] = company.amount_of(action.good) + action.amount

            elif isinstance(action, SellGood):
                company.inventory[action.good] = company.amount_of(action.good) - action.amount
                if company.inventory[action.good] <= 0:
                    del company.inventory[action.good]
                # Not paid yet: paid when someone buys it, or when it's sold
                # to the exterior at the start of this company's next turn
                self.market.list_for_sale(company, action.good, action.amount)

            elif isinstance(action, UpgradeBuilding):
                for good, amount in action.materials:
                    company.inventory[good] = company.amount_of(good) - amount
                    if company.inventory[good] <= 0:
                        del company.inventory[good]
                if action.remaining:
                    action.building.upgrading = True
                    action.building.upgrade_remaining = action.remaining
                else:
                    action.building.level += 1

            elif isinstance(action, MineResource):
                action.resource.amount -= action.amount
                if action.resource.amount <= 0:
                    action.plot.resources.remove(action.resource)
                good = action.resource.resource_type.resource.good
                company.inventory[good] = company.amount_of(good) + action.amount

            elif isinstance(action, SetBuildingOptions):
                action.building.active = action.active
                action.building.autosell = action.autosell

            elif isinstance(action, ExpandPlot):
                company.money -= action.cost
                company.spending += action.cost
                action.plot.size += 1
                action.plot.expansions += 1

            elif isinstance(action, PrepareSabotage):
                company.money -= action.cost
                company.spending += action.cost
                finish = self.round + magnificent.SABOTAGE_ROUNDS
                action.building.threats.append(Threat(company, finish))
                name = action.building.building_type.name
                self.history.append(HistoryEvent(
                    self.round, f"{company.name} is preparing a sabotage of {action.target.name}'s {name}"))
                if action.target.type == CompanyType.PLAYER:
                    self.game_ui.do_task(ShowMessage(
                        "Sabotage", f"{company.name} is preparing a sabotage of your {name}: "
                                    f"it happens in round {finish}. Buy protection!"))

            elif isinstance(action, SetResearch):
                company.research = action.technology
                if action.technology is technology.FINAL and self.game_config.tech_victory:
                    # The last step to the victory by technology: everyone is told
                    text = f"{company.name} started researching {technology.FINAL.name}: it wins when it's done"
                    self.history.append(HistoryEvent(self.round, text))
                    self.game_ui.do_task(ShowMessage("Technology", text))

            elif isinstance(action, FundResearch):
                company.money -= action.cost
                company.spending += action.cost
                company.funded_points += action.points

            elif isinstance(action, TakeLoan):
                company.money += action.amount
                company.debt += action.amount

            elif isinstance(action, RepayLoan):
                company.money -= action.amount
                company.debt -= action.amount

            elif isinstance(action, HireWorkers):
                # The workers were used during the turn (builds, mining)
                company.money -= action.cost
                company.spending += action.cost

            elif isinstance(action, ProtectBuilding):
                company.money -= action.cost
                company.spending += action.cost
                action.building.protection += 1

            elif isinstance(action, Sabotage):
                company.sabotage_cooldown = SABOTAGE_COOLDOWN
                company.money -= action.cost
                company.spending += action.cost
                self._resolve_sabotage(company, action)

            elif isinstance(action, InvestIn):
                # The money goes to the company invested in (not an earning)
                company.money -= action.cost
                action.target.money += action.cost
                shares = action.target.shareholders
                shares[company] = shares.get(company, 0) + action.percent
                self.history.append(HistoryEvent(
                    self.round,
                    f"{company.name} invested {action.percent}% in {action.target.name} "
                    f"({action.cost:,} €)".replace(",", " "),
                ))

            elif isinstance(action, SellShares):
                action.target.money -= action.price
                company.money += action.price
                self._remove_shares(action.target, company, action.percent)

            elif isinstance(action, BuyBackShares):
                company.money -= action.price
                action.holder.money += action.price
                self._remove_shares(company, action.holder, action.percent)
