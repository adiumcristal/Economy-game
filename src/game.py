from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ui.ui_tasks import *

from engine.actions import *

from engine.companies import *

from engine.resources import GameResourceTypes, Resource
from engine.buildings import Building, GameBuildingTypes, round_half_up
from engine.market import Market
from bot import Bot, set_bot_advantages
from ui.turn_draft import TurnDraft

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


@dataclass
class HistoryEvent:
    """Something important that happened (for the History screen)."""

    turn: int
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

        company_names = game_ui.do_task(AskCompanyNames(player_amount))

        if not isinstance(company_names, list):
            raise Exception("Actions must come in the form of a list, even if it is only one.")
        else:
            if not isinstance(company_names[0], CompanyNames):
                raise Exception("Ilegal action. Expected CompanyName")

        self.companies:list[Company] = []

        for name in company_names[0].names:
            starting_plot = Plot(name=f"{name}'s fields", size=10, relief=0, resources= None, rng=game_rng, features=[])
            # Every player starts with a Crops building on their first plot (bots too, below)
            starting_plot.buildings.append(Building(GameBuildingTypes.CROPS.building))
            self.companies.append(Company(name=name, type=CompanyType.PLAYER, money=self.game_config.starting_money, plots=[starting_plot]))
        for bot in range(bot_amount):
            new_company_name = random.choice(self.COMPANY_NAMES)
            new_company_suffix = random.choice(self.COMPANY_SUFFIXES)
            starting_plot = Plot(name=f"{new_company_name} fields", size=10, relief=0, resources= None, rng=game_rng, features=[])
            # Bots also start with a Crops building on their first plot
            starting_plot.buildings.append(Building(GameBuildingTypes.CROPS.building))
            bot = Company(name=f"{new_company_name} {new_company_suffix}", type=CompanyType.BOT, money=self.game_config.starting_money, plots=[starting_plot])
            set_bot_advantages(bot, self.game_config.bot_dificulty)
            self.companies.append(bot)

        random.shuffle(self.companies)

        # Goods markets (exterior and interior), see engine/market.py
        self.market = Market(game_rng)

        self.available_plots:list[Plot] = []

        for i in range(self.game_config.total_plots):
            resources_amount = random.randint(0,3)
            new_plot_resources:list[Resource] = []
            new_resource_types:list[GameResourceTypes] = random.sample(list(GameResourceTypes), resources_amount)
            for i in range(resources_amount):
                new_plot_resources.append(Resource(new_resource_types[i], random.randint(1,5)))
            new_plot = Plot(name="", size=random.randint(4, 50), resources=new_plot_resources, rng=game_rng)
            self.available_plots.append(new_plot)



        # Important events, oldest first (see HistoryEvent)
        self.history: list[HistoryEvent] = []

        self.playing = True
        self.turn = 0
        self.total_turns = 0

        # The game never ends on its own (it stops when the app closes)
        while self.playing:
            self._game_loop()
            self.total_turns += 1
            self.turn = self.total_turns % len(self.companies)

    def _game_loop(self):
        company = self.companies[self.turn]

        # Start of the turn: exterior prices change (not on the very first
        # turn, so the game starts at the base prices) and whatever this
        # company listed in its last turn and nobody bought is sold outside
        if self.total_turns > 0:
            self.market.update_prices()
        self.market.sell_unsold_to_exterior(company)
        self._continue_construction(company)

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
        self._produce(company, producing)
        self._pay_dividends(company)

    # Part of the profit investors get (defined in engine/companies.py)
    DIVIDEND_RATE = DIVIDEND_RATE

    def _bot_turn(self, company: Company) -> list[Action]:
        """A bot plays its turn (see bot.py) and returns its actions."""
        draft = TurnDraft(company, self.available_plots, self.market, self.companies)
        Bot(draft, self.game_config.bot_dificulty, self.rng).play()
        # Investments are shown to the players
        for action in draft.actions:
            if isinstance(action, InvestIn):
                self.game_ui.do_task(ShowMessage(
                    "Investment", f"{company.name} invested {action.percent}% in {action.target.name}"))
        return draft.actions

    def _pay_dividends(self, company: Company):
        """End of the turn: pay the investors their part of the profit.
        Profit = money earned (sales, dividends received...) minus money spent
        buying goods and plots, since the last payment, never below 0. So
        producing and selling never makes the company lose money."""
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
        its outputs (bigger with each level; the inputs don't change).
        Missing inputs are bought (interior first, it's cheaper, then
        exterior) if there's money; if not, the building doesn't produce.
        With autosell, the outputs go to the interior market."""
        for plot, building in buildings:
            # Skip buildings on plots the company sold this turn, still
            # under construction, or turned off
            if plot not in company.plots or building not in plot.buildings:
                continue
            if building.under_construction or not building.active:
                continue
            inputs = building.building_type.inputs
            if not self._get_inputs(company, inputs):
                continue
            for good, amount in inputs:
                company.inventory[good] = company.amount_of(good) - amount
                if company.inventory[good] <= 0:
                    del company.inventory[good]
            # With the plot's bonus (features) and the company's (bots)
            boost = plot.boost_for(building.building_type) + company.production_bonus
            for good, amount in Building.output_at(building.building_type, building.level, boost):
                if building.autosell:
                    self.market.list_for_sale(company, good, amount)
                else:
                    company.inventory[good] = company.amount_of(good) + amount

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
                cost = company.buy_price(action.plot.price)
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
                for good, amount in action.building.building_type.materials:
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

            elif isinstance(action, InvestIn):
                # The money goes to the company invested in (not an earning)
                company.money -= action.cost
                action.target.money += action.cost
                shares = action.target.shareholders
                shares[company] = shares.get(company, 0) + action.percent
                self.history.append(HistoryEvent(
                    self.total_turns + 1,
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
