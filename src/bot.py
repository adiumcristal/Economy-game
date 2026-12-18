"""The brain of the bots.

A bot plays its turn with the same TurnDraft as a human player, so it
follows exactly the same rules (money, space, tools, manpower...). It just
decides the actions itself, with simple but sensible logic:

1. Turns on all its buildings (bots don't use autosell: they sell by hand).
2. Sells the goods it doesn't need (keeps tools and its buildings' inputs).
3. Builds the most profitable building it can (plot features count: a plot
   by a river gets crops and farms), buying the materials if needed.
4. Upgrades its best buildings when it has money to spare.
5. Buys a plot when it has a lot of money or no space left.
6. Mines with the manpower it has left.
7. Invests in companies that earn a lot for what they're worth, or buys
   back its own shares.

Victory by investment (see engine/control.py):
- "investor" bots (some of them, chosen when the game starts) save money
  to take control (50%) of the cheapest company they don't control yet,
  and stop building while they save.
- A controlled bot first tries to buy itself free (paying the takeover
  premium); if it can't, it invests for its controller: it takes control
  of other companies with its money, so control spreads in chains.

The level (1-5) makes bots smarter: less randomness in their choices and
less money left idle. Level 3 has no advantages (like a player); lower
levels have disadvantages and higher ones advantages (production, prices),
set on the company when the game starts (see set_bot_advantages).
"""

from __future__ import annotations

import math
import random

from engine.buildings import BUILDINGS, Building, BuildingType
from engine.companies import Company, DIVIDEND_RATE
from engine.control import CONTROL_PERCENT
from engine.magnificent import MAGNIFICENT_TYPES, MAX_PROTECTION
from engine import magnificent
from engine.plots import plots_manpower
from engine import finance
from engine import technology

# A bot without a goal chooses a magnificent building to save for with this
# chance per turn and level, once its heritage is this many times its cost
MAGNIFICENT_CHANCE_PER_LEVEL = 0.02
MAGNIFICENT_HERITAGE_RATIO = 1.5
# With fewer rounds left than this, it needs to be less rich to start
MAGNIFICENT_PATIENCE_ROUNDS = 150
# ... but never less than this part of the normal heritage
MAGNIFICENT_MIN_PATIENCE = 0.6
# One away from winning by magnificent, it needs this part of that heritage
MAGNIFICENT_CLOSE_RATIO = 1.0
# ... and chooses one to save for with this chance per turn
MAGNIFICENT_CLOSE_CHANCE = 0.06

# Market cycles: rounds ahead it looks at to value things, and it keeps a
# good instead of selling it if in HOLD_ROUNDS it expects it HOLD_GAIN x dearer
FORECAST_ROUNDS = (5, 10, 15)
HOLD_ROUNDS = 5
HOLD_GAIN = 1.10

# Loans: when short of money, a bot borrows with this chance per turn this
# part of its heritage
BORROW_CHANCE = 0.3
BORROW_SHARE = 0.15

# Sabotage: victims are chosen with weight (how close to winning)^FOCUS;
# DESPERATE when someone is this close to winning; a magnificent sabotage
# with less chance than HOPELESS is only tried if desperate or if the loot
# x chance pays the cost and GOOD_SABOTAGE_PROFIT more
SABOTAGE_FOCUS = 3
DESPERATE_THREAT = 0.9
HOPELESS_CHANCE = 0.05
GOOD_SABOTAGE_PROFIT = 0.5

# Hiring workers: only with this much spare money, and with this part of it
HIRE_MIN_SPARE = 2_000_000
HIRE_SHARE = 0.25

# What a point of manpower per turn is worth (about what mining pays)
MANPOWER_VALUE = 2500

# Technologies: what a technology point is worth to a bot (to decide on
# research buildings), x SCIENTIST_POINT_FACTOR for "scientist" bots (they
# play for the victory by technology). Each point is worth less the more it
# already makes: with TECH_POINTS_HALF points per turn, half
TECH_POINT_VALUE = 35_000
SCIENTIST_POINT_FACTOR = 2.0
TECH_POINTS_HALF = 40
# Part of its spare money a bot may spend funding research in a turn
FUND_SHARE = 0.05

# A bot doesn't start new buildings while its buildings under construction
# still need more than this many turns of its manpower
MAX_BACKLOG_TURNS = 2

# Normal buildings (magnificent ones have their own logic, see play)
NORMAL_TYPES = [t for t in BUILDINGS.values() if not t.is_magnificent]
from engine.goods import GameGoodType
from ui.turn_draft import TurnDraft


def set_bot_advantages(company: Company, level: int) -> None:
    """Level 3 is the middle: no advantages, the same as a player.
    Below it, disadvantages; above it, advantages:
      level 1: -10% production, pays 6% more, gets 6% less when selling
      level 5: +10% production, pays 6% less, gets 6% more when selling"""
    company.production_bonus = 0.05 * (level - 3)
    company.buy_discount = 0.03 * (level - 3)
    company.sell_bonus = 0.03 * (level - 3)


# Victory by investment (tuned with tools/simulate.py)
# An investor saves for a takeover when it costs at most this many times its
# own heritage
SAVE_RATIO = 1.0
# Each turn, a controlled bot that can afford it buys itself free with this
# chance per level (level 3: 3%)
ESCAPE_CHANCE_PER_LEVEL = 0.01
# Money a bot always keeps when investing for a takeover
TAKEOVER_KEEP = 50_000


class Bot:
    def __init__(self, draft: TurnDraft, level: int, rng: random.Random, rounds_left: int = 500,
                 investment_rounds: int = 0, magnificent_target: int = 0, threats: dict | None = None,
                 tech_victory: bool = True):
        self.draft = draft
        self.level = level
        self.rng = rng
        self.rounds_left = rounds_left
        # Rounds needed to win by investment (0 = that victory is off)
        self.investment_rounds = investment_rounds
        # Magnificent buildings needed to win (0 = that victory is off)
        self.magnificent_target = magnificent_target
        # How close each company is to winning (0-1), see Game.threats
        self.threats = threats or {}
        self.tech_victory = tech_victory
        # An investor saving for a takeover doesn't build (see play)
        self.saving = False
        # An investment is worth it if it pays itself back well before the
        # end of the game: the longer the game still is, the more patient
        self.max_payback = max(20, rounds_left / 3)
        self.market = draft.goods_market
        # Money it always keeps (smarter bots keep less idle)
        self.reserve = 100_000 + 75_000 * (5 - level)

    # ---------- Helpers ----------

    @property
    def normal_types(self) -> list[BuildingType]:
        """Normal buildings it has unlocked."""
        return [t for t in NORMAL_TYPES if self.company.can_use(t)]

    @property
    def point_value(self) -> float:
        """What a technology point is worth to it (0 with nothing left to research)."""
        if len(self.draft.original.researched) == len(technology.TECHNOLOGIES):
            return 0.0
        cache = self.__dict__
        if "_point_value" not in cache:
            factor = SCIENTIST_POINT_FACTOR if self.draft.original.strategy == "scientist" else 1.0
            points = self.draft.research_points()
            cache["_point_value"] = (TECH_POINT_VALUE * factor * self.market.market_level
                                     * TECH_POINTS_HALF / (TECH_POINTS_HALF + points))
        return cache["_point_value"]

    @property
    def company(self) -> Company:
        return self.draft.company  # the working copy, with this turn's changes

    @property
    def spare_money(self) -> int:
        return self.company.money - self.reserve

    def noise(self) -> float:
        """Randomness in its choices: big at level 1, small at level 5."""
        spread = 0.5 / self.level
        return self.rng.uniform(1 - spread, 1 + spread)

    def future_price(self, good) -> float:
        """What it expects a good to be worth over the next rounds: it reads
        the market cycles (a player could guess them by watching)."""
        cache = self.__dict__.setdefault("_future", {})
        if good not in cache:
            cache[good] = sum(self.market.forecast(good, k) for k in FORECAST_ROUNDS) / len(FORECAST_ROUNDS)
        return cache[good]

    def profit_per_turn(self, plot, building_type: BuildingType, level: int = 1,
                        future: bool = True) -> float:
        """Rough profit of a building on a plot: outputs at market price
        minus inputs (a bit more expensive, they may have to be bought).
        By default at the prices it expects in the next rounds (it builds
        for what will pay); future=False uses today's prices."""
        # Cached for the turn: nothing it depends on changes during it
        cache = self.__dict__.setdefault("_profit_cache", {})
        key = (id(plot), building_type, level, future)
        if key not in cache:
            cache[key] = (plot, self._profit_per_turn(plot, building_type, level, future))
        return cache[key][1]

    def _profit_per_turn(self, plot, building_type: BuildingType, level: int, future: bool) -> float:
        price = self.future_price if future else self.market.price
        boost = self.draft.boost(plot, building_type)
        outputs = sum(price(g) * n for g, n in Building.output_at(building_type, level, boost))
        inputs = sum(price(g) * n * 1.2 for g, n in Building.inputs_at(building_type, level))
        upkeep = sum(self.market.price(g) * n for g, n in building_type.materials) * finance.MAINTENANCE_RATE
        if building_type.research:
            outputs += Building.research_at(building_type, level, boost) * self.point_value
        return outputs - inputs - upkeep

    def needed_goods(self) -> dict[GameGoodType, int]:
        """Goods it keeps instead of selling: all its tools, and two turns
        of inputs for its buildings."""
        keep: dict[GameGoodType, int] = {}
        for plot in self.company.plots:
            for building in plot.buildings:
                for good, amount in building.real_inputs:
                    keep[good] = keep.get(good, 0) + math.ceil(amount * 2)
                for tool, _ in building.building_type.tools:
                    keep[tool] = 10**9
        keep[GameGoodType.DRILL] = 10**9
        return keep

    # ---------- The turn ----------

    def play(self) -> None:
        self.choose_research()
        self.fund_research()
        self.turn_on_buildings()
        self.sell_surplus()
        self.protect_magnificent()
        self.play_control()
        self.plan_magnificent()
        if self.saving:
            # Saving for a takeover: no new buildings, plots or investments
            self.mine()
            return
        self.manage_debt()
        self.maybe_hire()
        for _ in range(3):  # a few buildings per turn at most
            if not self.build_best():
                break
        if self.expand_for_best_building():
            self.build_best()
        self.upgrade_best()
        self.maybe_buy_plot()
        self.mine()
        self.invest()
        self.maybe_sabotage()
        self.maybe_prepare_sabotage()

    def choose_research(self) -> None:
        """Always research something. Scientists (and anyone close to the
        victory by technology) go along the path to the final technology;
        the others prefer what unlocks buildings or helps their strategy."""
        me = self.draft.original
        if self.draft.research is not None:
            return
        options = technology.available(me.researched)
        if not options:
            return
        race = self.tech_victory and (me.strategy == "scientist" or self.threats.get(me, 0) > 0.6)
        def score(tech) -> float:
            value = 1.0 + 1.5 * len(tech.buildings) + 0.5 * len(tech.goods)
            e = tech.effects
            value += 10 * sum(e.production.values()) + e.tech * 0.5 + e.manpower / 30
            if me.strategy == "investor":
                value += 40 * (e.buy + e.sell)
            if race and tech in technology.VICTORY_PATH:
                value *= 3
            if tech.is_final:
                value = 1e9
            return value / tech.cost * self.noise()
        self.draft.set_research(max(options, key=score))

    def fund_research(self) -> None:
        """With money to spare, pay for extra technology points: a small
        part of it (a bigger one for scientists)."""
        if self.spare_money < HIRE_MIN_SPARE or self.draft.research is None:
            return
        share = FUND_SHARE * (SCIENTIST_POINT_FACTOR if self.draft.original.strategy == "scientist" else 1)
        budget = self.spare_money * share
        low, high = 0, self.draft.fund_limit()
        while low < high:   # most points within the budget
            mid = (low + high + 1) // 2
            if self.draft.fund_cost(mid) <= budget:
                low = mid
            else:
                high = mid - 1
        if low > 0:
            self.draft.fund(low)

    def turn_on_buildings(self) -> None:
        for plot in self.company.plots:
            for building in plot.buildings:
                self.draft.set_options(building, active=True, autosell=False)

    def sell_surplus(self) -> None:
        """Sell what it doesn't need, except goods it expects to be worth
        clearly more soon (it keeps them for the top of their cycle), unless
        it's short of money."""
        keep = self.needed_goods()
        short = self.company.money < self.reserve
        for good, amount in list(self.company.inventory.items()):
            surplus = amount - keep.get(good, 0)
            if surplus <= 0:
                continue
            if not short and self.market.forecast(good, HOLD_ROUNDS) > self.market.price(good) * HOLD_GAIN:
                continue
            self.draft.sell_good(good, surplus)

    def manage_debt(self) -> None:
        """Pay back the debt when it has money to spare; borrow to keep
        building when it's short of money (some bots more than others)."""
        debt = self.draft.debt
        if debt > 0 and self.spare_money > 0:
            amount = min(debt, int(self.spare_money * 0.5))
            if amount > 0:
                self.draft.repay(amount)
            return
        if self.company.money < self.reserve * 2 and self.rng.random() < BORROW_CHANCE:
            heritage = self.draft.heritage_of(self.draft.original)
            want = int(heritage * BORROW_SHARE * self.noise())
            amount = min(want, self.draft.loan_limit())
            if amount > 100_000:
                self.draft.borrow(amount)

    def maybe_hire(self) -> None:
        """With money to spare, hire workers to build more this turn (their
        price grows with each one, so only part of the spare money)."""
        if self.spare_money < HIRE_MIN_SPARE or self.too_busy():
            return
        budget = self.spare_money * HIRE_SHARE
        low, high = 0, self.company.manpower_per_turn * 2
        while low < high:  # most workers within the budget
            mid = (low + high + 1) // 2
            if self.draft.hire_cost(mid) <= budget:
                low = mid
            else:
                high = mid - 1
        if low >= 10:
            self.draft.hire(low)

    def construction_backlog(self) -> int:
        """Manpower still needed by its buildings and upgrades under
        construction (and the ones ordered this turn)."""
        built = sum(b.manpower_remaining + b.upgrade_remaining
                    for p in self.company.plots for b in p.buildings)
        ordered = sum(getattr(a, "remaining", 0) or 0 for a in self.draft.actions)
        return built + ordered

    def too_busy(self) -> bool:
        """Its manpower already has work for a few turns: starting more
        buildings would only leave them (and the ones before) unfinished."""
        return self.construction_backlog() > self.company.manpower_per_turn * MAX_BACKLOG_TURNS

    def build_best(self) -> bool:
        """Build the best (most profitable for what it costs) building it can."""
        if self.too_busy():
            return False
        options = []
        for plot in self.company.plots:
            for building_type in self.normal_types:
                problem = self.draft.build_problem(plot, building_type)
                if problem and not problem.startswith("Not enough materials"):
                    continue
                profit = self.profit_per_turn(plot, building_type)
                if profit <= 0:
                    continue
                cost = self.draft.missing_materials_cost(building_type)
                if cost > self.spare_money:
                    continue
                # Profit for what it costs (materials + some value for manpower)
                score = profit / (cost + building_type.manpower * 1000 + 1) * self.noise()
                options.append((score, plot, building_type))
        if not options:
            return False
        _, plot, building_type = max(options, key=lambda o: o[0])
        return self.draft.buy_materials_and_build(plot, building_type) is None

    def expand_for_best_building(self) -> bool:
        """When there's no space for a good building, expand the plot where
        the best one would go (as long as it's affordable)."""
        if self.spare_money < self.reserve:
            return False
        options = []
        for plot in self.company.plots:
            free = self.draft.plot_size(plot) - self.draft.used_space(plot)
            for building_type in self.normal_types:
                if not self.draft.can_build_type(plot, building_type):
                    continue
                need = building_type.size - free
                if need <= 0:
                    continue  # it already fits: build_best handles it
                profit = self.profit_per_turn(plot, building_type)
                if profit <= 0:
                    continue
                expansion = sum(plot.expansion_cost(self.draft.pending_expansions(plot) + i) for i in range(need))
                cost = expansion + self.draft.missing_materials_cost(building_type)
                if cost > self.spare_money * 0.6:
                    continue
                options.append((profit / (cost + building_type.manpower * 1000) * self.noise(), plot, need))
        if not options:
            return False
        _, plot, need = max(options, key=lambda o: o[0])
        for _ in range(need):
            if self.draft.expand(plot):
                return False
        return True

    # ---------- Sabotage: against who's winning ----------

    def threat_of(self, company) -> float:
        """How close a company is to winning (0-1, from the game)."""
        return self.threats.get(company, 0.0)

    def pick_victim(self, rivals: list):
        """A rival, chosen at random but weighted by how close it is to
        winning (x^SABOTAGE_FOCUS): the leader is hit much more than the last."""
        weights = [max(0.001, self.threat_of(c)) ** SABOTAGE_FOCUS for c in rivals]
        return self.rng.choices(rivals, weights=weights)[0]

    def desperate(self) -> bool:
        """Someone else is about to win the game."""
        me = self.draft.original
        return any(self.threat_of(c) >= DESPERATE_THREAT for c in self.draft.companies if c is not me)

    def maybe_sabotage(self) -> None:
        """Sometimes sabotage the most valuable building it can afford of a
        rival, mostly of whoever is winning (more often when someone is about
        to win)."""
        chance = 0.015 * self.level * (3 if self.desperate() else 1)
        if not self.draft.can_sabotage or self.draft.sabotage_wait or self.spare_money < 1_000_000 or self.rng.random() > chance:
            return
        me = self.draft.original
        rivals = [c for c in self.draft.companies if c is not me and any(p.buildings for p in c.plots)]
        if not rivals:
            return
        rival = self.pick_victim(rivals)
        targets = [(self.draft.sabotage_cost(b), plot, b) for plot in rival.plots for b in plot.buildings
                   if not b.building_type.is_magnificent]
        affordable = [t for t in targets if t[0] <= self.spare_money * 0.2]
        if affordable:
            _, plot, building = max(affordable, key=lambda t: t[0])
            self.draft.sabotage(rival, plot, building)

    def upgrade_best(self) -> None:
        if self.spare_money < self.reserve or self.too_busy():
            return
        options = []
        for plot in self.company.plots:
            for building in plot.buildings:
                problem = self.draft.upgrade_problem(building)
                if problem and not problem.startswith("Not enough materials"):
                    continue
                gain = (self.profit_per_turn(plot, building.building_type, building.level + 1)
                        - self.profit_per_turn(plot, building.building_type, building.level))
                utype = self.draft.upgrade_type(building)
                # Full cost of the upgrade (materials it has count too) +
                # some value for the manpower: diminishing upgrades are only
                # chosen when they really pay off (good plots)
                cost = sum(self.market.price(g) * n for g, n in utype.materials) + utype.manpower * 2500
                if gain > 0 and self.draft.missing_materials_cost(utype) <= self.spare_money \
                        and cost / gain < self.max_payback:
                    options.append((gain / (cost + 1) * self.noise(), building))
        if options:
            _, building = max(options, key=lambda o: o[0])
            self.draft.buy_materials_and_upgrade(building)

    def maybe_buy_plot(self) -> None:
        """Buy a plot if it has lots of money, or no space left to build."""
        no_space = all(self.draft.used_space(p) >= p.size - 2 for p in self.company.plots)
        rich = self.spare_money > 2_000_000
        if not (no_space or rich):
            return
        options = []
        for plot in self.draft.for_sale:
            price = self.draft.plot_cost(plot)
            if price > self.spare_money:
                continue
            # The best building it could build there, plus its resources
            best = max((self.profit_per_turn(plot, t) for t in self.normal_types if t.size <= plot.size),
                       default=0)
            resources = sum(self.market.price(r.resource_type.resource.good) * r.amount for r in plot.resources)
            # Its workers count too: manpower to build and mine (valued at
            # what mining pays per manpower point)
            extra = plots_manpower(self.company.plots + [plot]) - plots_manpower(self.company.plots)
            workers = extra * MANPOWER_VALUE
            score = (best * 10 + resources * 0.5 + workers * 10) / price * self.noise()
            options.append((score, plot))
        if options:
            _, plot = max(options, key=lambda o: o[0])
            self.draft.buy(plot)

    def mine(self) -> None:
        """Use the manpower left to mine its most valuable resources."""
        options = []
        for plot in self.company.plots:
            for resource in plot.resources:
                rtype = resource.resource_type.resource
                if not self.company.has_good(rtype.good):
                    continue
                if self.draft.resource_left(resource) > 0 and rtype.manpower > 0:
                    value = self.market.price(rtype.good) / rtype.manpower
                    options.append((value, plot, resource))
        for _, plot, resource in sorted(options, key=lambda o: o[0], reverse=True):
            # As many units as the manpower allows
            amount = self.draft.resource_left(resource)
            while amount > 0 and self.draft.mining_problem(resource, amount, use_tools=True):
                amount -= 1
            if amount > 0:
                self.draft.mine(plot, resource, amount, use_tools=True)

    def invest(self) -> None:
        if self.spare_money < 500_000:
            return
        me = self.draft.original
        control = self.draft.control()
        # First, buy back its own company if someone owns part of it (not
        # from its controller: that's play_control's job)
        for holder, percent in self.draft.shareholders_of(me).items():
            if control.holder_is_controller(me, holder):
                continue
            while percent > 0 and self.draft.buy_back_price(holder, percent) > self.spare_money // 2:
                percent -= 1
            if percent > 0:
                self.draft.buy_back_shares(holder, percent)
        # Then, invest in the company that pays the most for what it costs
        options = []
        for company in self.draft.companies:
            if company is me or self.draft.max_invest(company) <= 0:
                continue
            price = self.draft.invest_price(company, 1)  # 1%
            if price <= 0:
                continue
            # Expected profit at the prices of the next rounds: it invests in
            # the companies that will be profitable
            profit = self.company_profit(company)
            # Money it'd get each turn per euro invested
            yield_per_euro = profit * DIVIDEND_RATE / 100 / price
            if yield_per_euro > 0.02 / self.level:
                options.append((yield_per_euro * self.noise(), company))
        if not options:
            return
        _, company = max(options, key=lambda o: o[0])
        budget = self.spare_money * (0.1 + 0.05 * self.level)
        percent = min(self.draft.max_invest(company), 49 - self.draft.my_share_of(company))
        while percent >= 1 and self.draft.invest_price(company, percent) > budget:
            percent -= 1
        if percent >= 1:
            self.draft.invest(company, percent)

    def company_profit(self, company) -> float:
        """Expected profit per turn of another company (cached for the turn)."""
        cache = self.__dict__.setdefault("_company_profit", {})
        if company not in cache:
            # Same type and level on the same plot give the same: count once
            per_kind: dict = {}
            for plot in company.plots:
                for b in plot.buildings:
                    if not b.under_construction:
                        key = (id(plot), b.building_type, b.level)
                        if key not in per_kind:
                            per_kind[key] = max(0.0, self.profit_per_turn(plot, b.building_type, b.level))
            cache[company] = sum(per_kind.values())
        return cache[company]

    # ---------- Victory by investment ----------

    def play_control(self) -> None:
        """Takeovers: escape from a controller, invest for it, or (investors)
        take control of other companies."""
        self.saving = False
        if not self.investment_rounds:
            return
        me = self.draft.original
        control = self.draft.control()
        boss = control.top_controller(me)
        if boss is not None and boss is not me:
            if not self.try_escape():
                self.take_over_for(boss, save=False)
        elif self.company.strategy == "investor":
            # Only worth it if there's time to keep the control long enough
            if self.rounds_left > self.investment_rounds:
                self.take_over_for(me, save=True)

    def try_escape(self) -> bool:
        """Buy back enough of its shares from its controllers to be free."""
        me = self.draft.original
        control = self.draft.control()
        if self.rng.random() > ESCAPE_CHANCE_PER_LEVEL * self.level:
            return False
        stake = max(control.stake(x, me) for x in control.controllers(me))
        to_free = stake - (CONTROL_PERCENT - 1)
        plan = []
        cost = 0
        for holder, percent in self.draft.shareholders_of(me).items():
            if to_free <= 0:
                break
            if control.holder_is_controller(me, holder):
                n = min(percent, to_free)
                plan.append((holder, n))
                cost += self.draft.buy_back_price(holder, n)
                to_free -= n
        if to_free > 0 or cost > self.company.money - TAKEOVER_KEEP:
            return False
        for holder, n in plan:
            self.draft.buy_back_shares(holder, n)
        return True

    def takeover_options(self, owner: Company) -> list[tuple[int, Company, int, int]]:
        """Companies `owner` could take control of with this bot's money:
        (cost, company, percent to buy, its shares of this bot to buy back
        first: you can't invest in a company that owns part of you)."""
        me = self.draft.original
        control = self.draft.control()
        options = []
        for target in self.draft.companies:
            if target is owner or target is me or target in control.controlled[owner]:
                continue
            need = CONTROL_PERCENT - control.stake(owner, target)
            if need <= 0 or self.draft.max_invest(target) < need:
                continue
            blocking = self.draft.shareholders_of(me).get(target, 0)
            cost = self.draft.invest_price(target, need)
            if blocking:
                if control.holder_is_controller(me, target):
                    continue
                cost += self.draft.buy_back_price(target, blocking)
            options.append((cost, target, need, blocking))
        return sorted(options, key=lambda o: o[0])

    def take_over_for(self, owner: Company, save: bool) -> None:
        """Take control of the cheapest companies it can afford, for `owner`
        (itself, or its controller). With `save`, if the next one is too
        expensive but not too much, save money for it."""
        for _ in range(len(self.draft.companies)):
            options = self.takeover_options(owner)
            if not options:
                return
            cost, target, need, blocking = options[0]
            if cost > self.company.money - TAKEOVER_KEEP:
                if save:
                    own = self.draft.heritage_of(self.draft.original)
                    self.saving = cost <= own * SAVE_RATIO
                elif not blocking:
                    # Investing for its controller: buy what it can of that
                    # company. The shares of the whole group add up, so the
                    # controlled companies take control together
                    self.buy_part(target, need)
                return
            if blocking and self.draft.buy_back_shares(target, blocking):
                return
            if self.draft.invest(target, need):
                return

    def buy_part(self, target: Company, need: int) -> None:
        """Buy as much of `need`% of `target` as its money allows."""
        budget = self.company.money - TAKEOVER_KEEP
        percent = need - 1
        while percent >= 1 and self.draft.invest_price(target, percent) > budget:
            percent = percent * 2 // 3 if percent > 3 else percent - 1
        if percent >= 1:
            self.draft.invest(target, percent)

    # ---------- Magnificent buildings ----------

    def my_magnificent(self):
        return [b for p in self.company.plots for b in p.buildings
                if b.building_type.is_magnificent and not b.under_construction]

    def plan_magnificent(self) -> None:
        """When it's rich enough, choose a magnificent building and save money
        for it (no other buildings meanwhile); build it when it can pay for
        it. The goal is kept on the company between turns."""
        me = self.draft.original
        goal = me.magnificent_goal
        if any(b.building_type.is_magnificent and b.under_construction
               for p in self.company.plots for b in p.buildings):
            # One at a time, and nothing else is built meanwhile: the
            # manpower goes to the buildings under construction in order,
            # and new ones would leave the magnificent one without any
            self.saving = True
            return
        if goal is not None and (self.draft.magnificent_owner(goal) is not None
                                 or goal not in magnificent.APPEARED):
            goal = me.magnificent_goal = None  # someone else finished it
        owned = len(self.my_magnificent())
        # One away from winning by magnificent: it goes for it at once
        close = self.magnificent_target and owned >= self.magnificent_target - 1
        if goal is None:
            chance = MAGNIFICENT_CLOSE_CHANCE if close else MAGNIFICENT_CHANCE_PER_LEVEL * self.level
            if self.saving or self.rng.random() > chance:
                return
            # Richer than this many times its cost to start saving for one.
            # With few rounds left it starts earlier (else short games end
            # before anyone has one), and even earlier when it's close to winning
            hurry = max(MAGNIFICENT_MIN_PATIENCE, min(1.0, self.rounds_left / MAGNIFICENT_PATIENCE_ROUNDS))
            ratio = MAGNIFICENT_HERITAGE_RATIO * hurry
            if close:
                ratio *= MAGNIFICENT_CLOSE_RATIO
            heritage = self.draft.heritage_of(me)
            options = []
            for building_type in MAGNIFICENT_TYPES:
                if (building_type not in magnificent.APPEARED or not self.company.can_use(building_type)
                        or self.draft.magnificent_owner(building_type) is not None):
                    continue
                room = self._room_for(building_type)
                if room is None:
                    continue
                cost = self.draft.missing_materials_cost(building_type) + room[0]
                if cost * ratio > heritage:
                    continue
                value = sum(self.market.price(g) * n for g, n in building_type.outputs)
                options.append((value / max(1, cost) * self.noise(), building_type))
            if not options:
                return
            goal = me.magnificent_goal = max(options, key=lambda o: o[0])[1]
        plot = self._plot_for(goal)
        if plot is None:
            # Make room first: buy a big enough plot or expand one
            room = self._room_for(goal)
            if room is None:
                me.magnificent_goal = None
                return
            cost, how, target = room
            if cost <= self.company.money - TAKEOVER_KEEP:
                if how == "buy":
                    self.draft.buy(target)
                else:
                    for _ in range(how):
                        if self.draft.expand(target):
                            break
                plot = self._plot_for(goal)
            if plot is None:
                self.saving = True
                return
        if self.draft.missing_materials_cost(goal) <= self.company.money - TAKEOVER_KEEP:
            if self.draft.buy_materials_and_build(plot, goal) is None:
                me.magnificent_goal = None
        else:
            self.saving = True

    def _room_for(self, building_type):
        """Cheapest way to have space for a building: (0, "here", plot) if a
        plot already has it, (price, "buy", plot) to buy a market plot or
        (cost, n, plot) to expand one of its plots n times. None if none."""
        if self._plot_for(building_type):
            return (0, 0, self._plot_for(building_type))
        options = []
        for plot in self.draft.for_sale:
            if plot.size >= building_type.size:
                options.append((self.draft.plot_cost(plot), "buy", plot))
        for plot in self.company.plots:
            if not self.draft.can_build_type(plot, building_type):
                continue
            need = building_type.size - (self.draft.plot_size(plot) - self.draft.used_space(plot))
            cost = sum(plot.expansion_cost(self.draft.pending_expansions(plot) + i) for i in range(need))
            options.append((cost, need, plot))
        return min(options, key=lambda o: o[0]) if options else None

    def _plot_for(self, building_type):
        """One of its plots where this building can go now."""
        for plot in self.company.plots:
            problem = self.draft.build_problem(plot, building_type)
            if not problem or problem.startswith("Not enough materials"):
                return plot
        return None

    def protect_magnificent(self) -> None:
        """Buy protection: as much as possible when a sabotage is coming,
        else a level now and then when it has money to spare."""
        for building in self.my_magnificent():
            threatened = bool(building.threats)
            for _ in range(MAX_PROTECTION):
                cost = self.draft.protection_cost(building)
                if cost is None:
                    break
                limit = self.company.money - TAKEOVER_KEEP if threatened else self.spare_money / 5
                if cost > limit or self.draft.protect(building):
                    break
                if not threatened:
                    break

    def maybe_prepare_sabotage(self) -> None:
        """Prepare the sabotage of a rival's magnificent building, mostly of
        whoever is winning. When the chance of success is tiny it only does
        it if it's desperate (someone is about to win) or if what it would
        steal is worth it."""
        me = self.draft.original
        if not self.draft.can_sabotage:
            return
        desperate = self.desperate()
        if self.rng.random() > (0.15 if desperate else 0.02) * self.level:
            return
        options = []
        for rival in self.draft.companies:
            if rival is me:
                continue
            for plot in rival.plots:
                for building in plot.buildings:
                    if (not building.building_type.is_magnificent or building.under_construction
                            or self.draft.preparing(building)):
                        continue
                    cost = self.draft.prepare_sabotage_cost(building)
                    if cost > self.spare_money * (0.6 if desperate else 0.3):
                        continue
                    chance = magnificent.sabotage_chance(building.protection, rival.effects.defense)
                    loot = sum(self.market.price(g) * n for g, n in building.materials_spent())
                    worth_it = loot * chance - cost > cost * GOOD_SABOTAGE_PROFIT
                    if chance < HOPELESS_CHANCE and not (desperate or worth_it):
                        continue
                    options.append((rival, plot, building))
        if options:
            rival = self.pick_victim(list({id(o[0]): o[0] for o in options}.values()))
            mine = [o for o in options if o[0] is rival]
            _, plot, building = min(mine, key=lambda o: o[2].protection)
            self.draft.prepare_sabotage(rival, plot, building)
