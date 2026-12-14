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
                 investment_rounds: int = 0):
        self.draft = draft
        self.level = level
        self.rng = rng
        self.rounds_left = rounds_left
        # Rounds needed to win by investment (0 = that victory is off)
        self.investment_rounds = investment_rounds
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
    def company(self) -> Company:
        return self.draft.company  # the working copy, with this turn's changes

    @property
    def spare_money(self) -> int:
        return self.company.money - self.reserve

    def noise(self) -> float:
        """Randomness in its choices: big at level 1, small at level 5."""
        spread = 0.5 / self.level
        return self.rng.uniform(1 - spread, 1 + spread)

    def profit_per_turn(self, plot, building_type: BuildingType, level: int = 1) -> float:
        """Rough profit of a building on a plot: outputs at market price
        minus inputs (a bit more expensive, they may have to be bought)."""
        boost = self.draft.boost(plot, building_type)
        outputs = sum(self.market.price(g) * n for g, n in Building.output_at(building_type, level, boost))
        inputs = sum(self.market.price(g) * n * 1.2 for g, n in Building.inputs_at(building_type, level))
        return outputs - inputs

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
        self.turn_on_buildings()
        self.sell_surplus()
        self.play_control()
        if self.saving:
            # Saving for a takeover: no new buildings, plots or investments
            self.mine()
            return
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

    def turn_on_buildings(self) -> None:
        for plot in self.company.plots:
            for building in plot.buildings:
                self.draft.set_options(building, active=True, autosell=False)

    def sell_surplus(self) -> None:
        keep = self.needed_goods()
        for good, amount in list(self.company.inventory.items()):
            surplus = amount - keep.get(good, 0)
            if surplus > 0:
                self.draft.sell_good(good, surplus)

    def build_best(self) -> bool:
        """Build the best (most profitable for what it costs) building it can."""
        options = []
        for plot in self.company.plots:
            for building_type in BUILDINGS.values():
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
            for building_type in BUILDINGS.values():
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

    def maybe_sabotage(self) -> None:
        """Sometimes, sabotage the most valuable building of the strongest
        rival (higher levels do it more often)."""
        if self.spare_money < 1_000_000 or self.rng.random() > 0.015 * self.level:
            return
        me = self.draft.original

        def strength(company):  # rough size of a company: its plots and buildings
            return sum(plot.price + sum(self.draft.sabotage_cost(b) for b in plot.buildings)
                       for plot in company.plots)
        rivals = [c for c in self.draft.companies if c is not me and any(p.buildings for p in c.plots)]
        if not rivals:
            return
        rival = max(rivals, key=strength)
        targets = [(self.draft.sabotage_cost(b), plot, b) for plot in rival.plots for b in plot.buildings]
        affordable = [t for t in targets if t[0] <= self.spare_money * 0.2]
        if affordable:
            _, plot, building = max(affordable, key=lambda t: t[0])
            self.draft.sabotage(rival, plot, building)

    def upgrade_best(self) -> None:
        if self.spare_money < self.reserve:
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
            price = self.company.buy_price(plot.price)
            if price > self.spare_money:
                continue
            # The best building it could build there, plus its resources
            best = max((self.profit_per_turn(plot, t) for t in BUILDINGS.values() if t.size <= plot.size),
                       default=0)
            resources = sum(self.market.price(r.resource_type.resource.good) * r.amount for r in plot.resources)
            score = (best * 10 + resources * 0.5) / price * self.noise()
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
            profit = sum(max(0.0, self.profit_per_turn(plot, b.building_type, b.level))
                         for plot in company.plots for b in plot.buildings if not b.under_construction)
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

