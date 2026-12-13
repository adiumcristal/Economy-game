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

The level (1-5) makes bots smarter: less randomness in their choices and
less money left idle. Their advantages (production, prices) are set on the
company when the game starts (see set_bot_advantages).
"""

from __future__ import annotations

import random

from engine.buildings import BUILDINGS, Building, BuildingType
from engine.companies import Company, DIVIDEND_RATE
from engine.goods import GameGoodType
from ui.turn_draft import TurnDraft


def set_bot_advantages(company: Company, level: int) -> None:
    """Level 1: no advantages. Level 5: +20% production, buys 12% cheaper
    and sells 12% better."""
    company.production_bonus = 0.05 * (level - 1)
    company.buy_discount = 0.03 * (level - 1)
    company.sell_bonus = 0.03 * (level - 1)


class Bot:
    def __init__(self, draft: TurnDraft, level: int, rng: random.Random):
        self.draft = draft
        self.level = level
        self.rng = rng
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
        inputs = sum(self.market.price(g) * n * 1.2 for g, n in building_type.inputs)
        return outputs - inputs

    def needed_goods(self) -> dict[GameGoodType, int]:
        """Goods it keeps instead of selling: all its tools, and two turns
        of inputs for its buildings."""
        keep: dict[GameGoodType, int] = {}
        for plot in self.company.plots:
            for building in plot.buildings:
                for good, amount in building.building_type.inputs:
                    keep[good] = keep.get(good, 0) + amount * 2
                for tool, _ in building.building_type.tools:
                    keep[tool] = 10**9
        keep[GameGoodType.DRILL] = 10**9
        return keep

    # ---------- The turn ----------

    def play(self) -> None:
        self.turn_on_buildings()
        self.sell_surplus()
        for _ in range(3):  # a few buildings per turn at most
            if not self.build_best():
                break
        self.upgrade_best()
        self.maybe_buy_plot()
        self.mine()
        self.invest()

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
                cost = self.draft.missing_materials_cost(building.building_type)
                if gain > 0 and cost <= self.spare_money:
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
        # First, buy back its own company if someone owns part of it
        for holder, percent in self.draft.shareholders_of(me).items():
            while percent > 0 and self.draft.shares_price(me, percent) > self.spare_money // 2:
                percent -= 1
            if percent > 0:
                self.draft.buy_back_shares(holder, percent)
        # Then, invest in the company that pays the most for what it costs
        options = []
        for company in self.draft.companies:
            if company is me or self.draft.max_invest(company) <= 0:
                continue
            value = self.draft.company_value(company)
            if value <= 0:
                continue
            profit = sum(max(0.0, self.profit_per_turn(plot, b.building_type, b.level))
                         for plot in company.plots for b in plot.buildings if not b.under_construction)
            # Money it'd get each turn per euro invested
            yield_per_euro = profit * DIVIDEND_RATE / value
            if yield_per_euro > 0.02 / self.level:
                options.append((yield_per_euro * self.noise(), company))
        if not options:
            return
        _, company = max(options, key=lambda o: o[0])
        budget = self.spare_money * (0.1 + 0.05 * self.level)
        percent = min(self.draft.max_invest(company),
                      int(budget / max(1, self.draft.company_value(company)) * 100))
        if percent >= 1:
            self.draft.invest(company, percent)
