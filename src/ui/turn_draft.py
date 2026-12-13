"""Working copy of a company during its turn.

The UI changes this draft while the player buys, sells or cancels. The real
Company in Game is never touched: the draft only records Actions, which are
handed to Game when the turn ends.
"""

from engine.actions import (Action, BuyPlot, SellPlot, BuildBuilding, BuyGood, SellGood, InvestIn,
                            SellShares, BuyBackShares, UpgradeBuilding, SetBuildingOptions)
from engine.buildings import Building
from engine.companies import DIVIDEND_RATE
from engine.buildings import round_half_up
from engine.buildings import BuildingType, GoodsList
from engine.companies import Company
from engine.goods import GameGoodType
from engine.market import Market, Listing
from engine.plots import Plot


def _contains(plots: list[Plot], plot: Plot) -> bool:
    """`plot in plots`, but comparing identity (the very same Plot object)."""
    return any(p is plot for p in plots)


class TurnDraft:
    def __init__(self, company: Company, market: list[Plot], goods_market: Market,
                 companies: list[Company] | None = None) -> None:
        self.companies: list[Company] = companies or []  # every company in the game
        self.original = company          # the real company: read only
        self._market = market            # the game's plots for sale: read only
        self.goods_market = goods_market # exterior/interior goods: read only
        self.actions: list[Action] = []
        self.company: Company = company.copy()
        self._rebuild()

    # ---------- What the turn looks like right now ----------

    @property
    def bought(self) -> list[Plot]:
        """Plots bought this turn (pending)."""
        return [a.plot for a in self.actions if isinstance(a, BuyPlot)]

    @property
    def sold(self) -> list[Plot]:
        """Plots sold this turn (pending)."""
        return [a.plot for a in self.actions if isinstance(a, SellPlot)]

    @property
    def for_sale(self) -> list[Plot]:
        """Market plots that haven't been bought this turn."""
        bought = self.bought
        return [p for p in self._market if not _contains(bought, p)]

    def is_pending_buy(self, plot: Plot) -> bool:
        return _contains(self.bought, plot)

    def is_pending_sale(self, plot: Plot) -> bool:
        return _contains(self.sold, plot)

    # ---------- Changes ----------

    def buy(self, plot: Plot) -> bool:
        """Buy a plot. Returns False if there isn't enough money.
        Buying back a plot sold this turn just undoes that sale."""
        if self.is_pending_sale(plot):
            return self.cancel(plot)
        if self.company.money <= plot.price:
            return False
        self.actions.append(BuyPlot(plot))
        self._rebuild()
        return True

    def sell(self, plot: Plot) -> bool:
        """Sell a plot. Returns False if it's the company's last plot.
        Selling a plot bought this turn just undoes that purchase.
        Buildings ordered this turn on it are cancelled too."""
        if len(self.company.plots) <= 1:
            return False
        without_builds = [a for a in self.actions
                          if not (isinstance(a, BuildBuilding) and a.plot is plot)]
        if self.is_pending_buy(plot):
            return self._try([a for a in without_builds
                              if not (isinstance(a, BuyPlot) and a.plot is plot)])
        return self._try(without_builds + [SellPlot(plot)])

    def cancel(self, plot: Plot) -> bool:
        """Undo the pending purchase or sale of this plot.
        Returns False if that would leave negative money (see _try)."""
        return self._try([
            a for a in self.actions
            if not (isinstance(a, (BuyPlot, SellPlot)) and a.plot is plot)
        ])

    # ---------- Buildings ----------

    def pending_builds(self, plot: Plot) -> list[BuildBuilding]:
        """Buildings ordered this turn on this plot (not built yet)."""
        return [a for a in self.actions if isinstance(a, BuildBuilding) and a.plot is plot]

    def used_space(self, plot: Plot) -> int:
        """Space taken on the plot by its buildings plus the pending ones."""
        built = sum(b.building_type.size for b in plot.buildings)
        pending = sum(a.building_type.size for a in self.pending_builds(plot))
        return built + pending

    def building_types_on(self, plot: Plot) -> list[BuildingType]:
        """Types already on the plot: built or pending."""
        built = [b.building_type for b in plot.buildings]
        pending = [a.building_type for a in self.pending_builds(plot)]
        return built + pending

    def can_build_type(self, plot: Plot, building_type: BuildingType) -> bool:
        """Only one building of each type per plot."""
        return not any(t is building_type for t in self.building_types_on(plot))

    def missing_materials(self, building_type: BuildingType) -> GoodsList:
        """Materials the company lacks to build this: [(good, how many are missing)].
        An empty list means it has everything."""
        missing: GoodsList = []
        for good, needed in building_type.materials:
            have = self.company.amount_of(good)
            if have < needed:
                missing.append((good, needed - have))
        return missing

    # ---------- Manpower ----------

    def manpower_cost(self, building_type: BuildingType) -> int | None:
        """Manpower this building needs with the tools the company has now.
        None if a required tool is missing."""
        return building_type.manpower_needed(self.company.inventory)

    @property
    def manpower_left(self) -> int:
        """Manpower still available this turn: the turn's total minus what
        the pending buildings use."""
        return self.company.manpower - sum(
            a.manpower for a in self.actions if isinstance(a, (BuildBuilding, UpgradeBuilding))
        )

    # ---------- Building ----------

    def build_problem(self, plot: Plot, building_type: BuildingType) -> str | None:
        """Why this building can't be built here, or None if it can."""
        if not self.can_build_type(plot, building_type):
            return f"There's already a {building_type.name} on this plot."
        if self.used_space(plot) + building_type.size > plot.size:
            return "There isn't enough space on this plot."
        missing = self.missing_materials(building_type)
        if missing:
            listed = ", ".join(f"{good.good.name} ×{amount}" for good, amount in missing)
            return f"Not enough materials. Missing: {listed}"
        cost = self.manpower_cost(building_type)
        if cost is None:
            tools = ", ".join(t.good.name for t in building_type.required_tools)
            return f"You need these tools to build it: {tools}"
        # Not enough manpower isn't a problem: it's finished in later turns
        return None

    def materials_purchase_plan(self, building_type: BuildingType) -> list[tuple[GameGoodType, int, Listing | None]]:
        """How to buy the missing materials as cheaply as possible:
        [(good, amount, listing)], listing=None means the exterior market.
        The interior is cheaper (no +40%), so it takes from other companies'
        listings first and only buys the rest in the exterior."""
        plan: list[tuple[GameGoodType, int, Listing | None]] = []
        for good, missing in self.missing_materials(building_type):
            for listing in self.others_listings():
                if missing == 0:
                    break
                if listing.good is not good:
                    continue
                taken = min(missing, self.listing_available(listing))
                if taken > 0:
                    plan.append((good, taken, listing))
                    missing -= taken
            if missing > 0:
                plan.append((good, missing, None))
        return plan

    def plan_cost(self, plan: list[tuple[GameGoodType, int, Listing | None]]) -> int:
        return sum(
            amount * (self.goods_market.interior_price(good) if listing
                      else self.goods_market.exterior_buy_price(good))
            for good, amount, listing in plan
        )

    def missing_materials_cost(self, building_type: BuildingType) -> int:
        """What buying the missing materials costs (interior first, then exterior)."""
        return self.plan_cost(self.materials_purchase_plan(building_type))

    def buy_materials_and_build(self, plot: Plot, building_type: BuildingType) -> str | None:
        """Buy the missing materials (interior first) and build. All or
        nothing: if any step fails, nothing changes. Returns None if it
        worked, or the reason it didn't."""
        return self._buy_materials_then(
            building_type,
            lambda: None if self.build(plot, building_type)
            else (self.build_problem(plot, building_type) or "It can't be built."),
        )

    def buy_materials_and_upgrade(self, building: Building) -> str | None:
        """Same as buy_materials_and_build, but upgrading a building."""
        return self._buy_materials_then(building.building_type, lambda: self.upgrade(building))

    def _buy_materials_then(self, building_type: BuildingType, then) -> str | None:
        cost = self.missing_materials_cost(building_type)
        if cost > self.company.money:
            return f"You need {cost} € and you have {self.company.money} €."
        before = list(self.actions)
        for good, amount, listing in self.materials_purchase_plan(building_type):
            if self.buy_good(good, amount, exterior=listing is None, listing=listing):
                self.actions = before
                self._rebuild()
                return "Couldn't buy the materials."
        error = then()
        if error:
            self.actions = before
            self._rebuild()
        return error

    # ---------- Upgrades and building options ----------

    def pending_upgrade(self, building: Building) -> UpgradeBuilding | None:
        for a in self.actions:
            if isinstance(a, UpgradeBuilding) and a.building is building:
                return a
        return None

    def upgrade_problem(self, building: Building) -> str | None:
        """Why this building can't be upgraded now, or None if it can."""
        if building.under_construction:
            return "It's still under construction."
        if building.upgrading or self.pending_upgrade(building):
            return "It's already being upgraded."
        if not building.can_upgrade:
            return "It's already at the maximum level."
        missing = self.missing_materials(building.building_type)
        if missing:
            listed = ", ".join(f"{good.good.name} ×{amount}" for good, amount in missing)
            return f"Not enough materials. Missing: {listed}"
        if self.manpower_cost(building.building_type) is None:
            tools = ", ".join(t.good.name for t in building.building_type.required_tools)
            return f"You need these tools to upgrade it: {tools}"
        return None

    def upgrade(self, building: Building) -> str | None:
        """Upgrade a building one level: same materials and manpower as
        building it. Returns None if it worked, or the reason it didn't."""
        problem = self.upgrade_problem(building)
        if problem:
            return problem
        cost = self.manpower_cost(building.building_type)
        self.actions.append(UpgradeBuilding(building, manpower=min(cost, self.manpower_left), cost=cost))
        self._rebuild()
        return None

    def cancel_upgrade(self, building: Building) -> None:
        self.actions = [a for a in self.actions
                        if not (isinstance(a, UpgradeBuilding) and a.building is building)]
        self._rebuild()

    def options_of(self, building: Building) -> tuple[bool, bool]:
        """(active, autosell) of a building, counting this turn's changes."""
        for a in reversed(self.actions):
            if isinstance(a, SetBuildingOptions) and a.building is building:
                return a.active, a.autosell
        return building.active, building.autosell

    def set_options(self, building: Building, active: bool, autosell: bool) -> None:
        # Only the last change matters: replace any earlier one
        self.actions = [a for a in self.actions
                        if not (isinstance(a, SetBuildingOptions) and a.building is building)]
        if (active, autosell) != (building.active, building.autosell):
            self.actions.append(SetBuildingOptions(building, active, autosell))

    # ---------- Expected income ----------

    def expected_income(self) -> int:
        """Money expected at the end of the turn: what the active buildings
        with autosell will put on sale (at today's price) plus your part of
        the profit the companies you invested in have made so far."""
        market = self.goods_market
        total = 0
        for plot in self.company.plots:
            for building in plot.buildings:
                active, autosell = self.options_of(building)
                if active and autosell and not building.under_construction:
                    # An upgrade finished this turn already produces at the new level
                    upgrade = self.pending_upgrade(building)
                    level = building.level + (1 if upgrade and not upgrade.remaining else 0)
                    total += sum(market.price(good) * amount
                                 for good, amount in Building.output_at(building.building_type, level))
        for company in self.companies:
            percent = self.my_share_of(company)
            if company is self.original or percent == 0:
                continue
            profit = max(0, company.income - company.spending)
            total += round_half_up(profit * percent / 100 * DIVIDEND_RATE)
        return total

    def build(self, plot: Plot, building_type: BuildingType) -> bool:
        """Order a building on a plot. Returns False if it can't be built
        (see build_problem for the reason)."""
        if self.build_problem(plot, building_type):
            return False
        # The cost is fixed when ordering it, with the tools owned now. This
        # turn it takes all the manpower it can; the rest, in the next turns
        cost = self.manpower_cost(building_type)
        action = BuildBuilding(plot, building_type, manpower=min(cost, self.manpower_left), cost=cost)
        self.actions.append(action)
        self._rebuild()  # spends the materials in the copy
        return True

    def cancel_build(self, action: BuildBuilding) -> None:
        """Undo one pending building (the exact one, even if there are two
        of the same type on the plot)."""
        self.actions = [a for a in self.actions if a is not action]
        self._rebuild()  # gives the materials back

    # ---------- Goods ----------

    def pending_goods(self) -> list[BuyGood | SellGood]:
        """Goods bought or sold this turn (not sent to the game yet)."""
        return [a for a in self.actions if isinstance(a, (BuyGood, SellGood))]

    def pending_sales(self) -> list[SellGood]:
        """Goods put on sale this turn: they can still be bought back."""
        return [a for a in self.actions if isinstance(a, SellGood)]

    def buy_back(self, sale: SellGood, amount: int) -> str | None:
        """"Buy" your own goods put on sale this turn: cancels (part of) that
        sale for free. Returns None if it worked, or the reason it didn't."""
        if amount <= 0:
            return "The amount must be 1 or more."
        if amount > sale.amount:
            return f"You only put {sale.amount} {sale.good.good.name} on sale."
        if amount == sale.amount:
            self.actions = [a for a in self.actions if a is not sale]
        else:
            sale.amount -= amount
        self._rebuild()
        return None

    def good_cost(self, action: BuyGood) -> int:
        """What a goods purchase costs. Prices don't change during a turn."""
        if action.exterior:
            unit = self.goods_market.exterior_buy_price(action.good)
        else:
            unit = self.goods_market.interior_price(action.good)
        return unit * action.amount

    def others_listings(self) -> list[Listing]:
        """Interior listings of other companies, each one separately."""
        return [l for l in self.goods_market.listings if l.seller is not self.original]

    def listing_available(self, listing: Listing) -> int:
        """Units of one listing still available: its amount minus what this
        company already bought from it this turn."""
        already = sum(a.amount for a in self.pending_goods()
                      if isinstance(a, BuyGood) and a.listing is listing)
        return listing.amount - already

    def buy_good(self, good: GameGoodType, amount: int, exterior: bool, listing: Listing | None = None) -> str | None:
        """Buy goods from the exterior, or from one interior listing.
        Returns None if it worked, or the reason it didn't."""
        if amount <= 0:
            return "The amount must be 1 or more."
        if not exterior:
            available = self.listing_available(listing)
            if amount > available:
                return f"{listing.seller.name} only has {available} {good.good.name} left."
        action = BuyGood(good, amount, exterior, listing)
        if self.good_cost(action) > self.company.money:
            return "You don't have enough money."
        self.actions.append(action)
        self._rebuild()
        return None

    def sell_good(self, good: GameGoodType, amount: int) -> str | None:
        """Sell goods (to the interior market). Returns None if it worked,
        or the reason it didn't."""
        if amount <= 0:
            return "The amount must be 1 or more."
        if amount > self.company.amount_of(good):
            return f"You only have {self.company.amount_of(good)} {good.good.name}."
        self.actions.append(SellGood(good, amount))
        self._rebuild()
        return None

    def cancel_action(self, action: Action) -> bool:
        """Undo one pending action. Returns False if that's not possible
        because it would leave negative money or goods (see _try)."""
        return self._try([a for a in self.actions if a is not action])

    # ---------- Other companies: shares ----------

    def shareholders_of(self, company: Company) -> dict[Company, int]:
        """Who owns how much of `company`, counting this turn's actions."""
        shares = dict(company.shareholders)
        me = self.original
        for a in self.actions:
            if isinstance(a, InvestIn) and a.target is company:
                shares[me] = shares.get(me, 0) + a.percent
            elif isinstance(a, SellShares) and a.target is company:
                shares[me] -= a.percent
            elif isinstance(a, BuyBackShares) and company is me:
                shares[a.holder] -= a.percent
        return {holder: p for holder, p in shares.items() if p > 0}

    def my_share_of(self, company: Company) -> int:
        return self.shareholders_of(company).get(self.original, 0)

    def company_value(self, company: Company) -> int:
        """Plots + goods at market price (no money). Yours includes this turn's changes."""
        real = self.company if company is self.original else company
        return real.calculate_value(self.goods_market)

    def shares_price(self, company: Company, percent: int) -> int:
        """What `percent` of a company costs (or pays) at its current value."""
        return round_half_up(self.company_value(company) * percent / 100)

    def max_invest(self, company: Company) -> int:
        """Percent of a company still available to buy (100% between all)."""
        return 100 - sum(self.shareholders_of(company).values())

    def money_of(self, company: Company) -> int:
        """Money of another company, counting this turn's share deals with it."""
        money = company.money
        for a in self.actions:
            if isinstance(a, InvestIn) and a.target is company:
                money += a.cost
            elif isinstance(a, SellShares) and a.target is company:
                money -= a.price
            elif isinstance(a, BuyBackShares) and a.holder is company:
                money += a.price
        return money

    def invest_problem(self, company: Company, percent: int) -> str | None:
        if company is self.original:
            return "You can't invest in your own company."
        if self.shareholders_of(self.original).get(company, 0) > 0:
            return (f"{company.name} owns part of your company: you can't invest in it, "
                    f"but you can buy that part back.")
        if percent <= 0:
            return "The percent must be 1 or more."
        if percent > self.max_invest(company):
            return f"Only {self.max_invest(company)}% of {company.name} is still available."
        if self.company_value(company) <= 0:
            return f"{company.name} has no value yet."
        if self.shares_price(company, percent) > self.company.money:
            return "You don't have enough money."
        return None

    def invest(self, company: Company, percent: int) -> str | None:
        """Buy `percent` of another company. None if it worked, else the reason."""
        problem = self.invest_problem(company, percent)
        if problem:
            return problem
        self.actions.append(InvestIn(company, percent, self.shares_price(company, percent)))
        self._rebuild()
        return None

    def sell_shares(self, company: Company, percent: int) -> str | None:
        """Sell back part of what you own of another company: it pays you."""
        if percent <= 0:
            return "The percent must be 1 or more."
        if percent > self.my_share_of(company):
            return f"You only own {self.my_share_of(company)}% of {company.name}."
        price = self.shares_price(company, percent)
        if price > self.money_of(company):
            return f"{company.name} doesn't have enough money to pay you {price} €."
        self.actions.append(SellShares(company, percent, price))
        self._rebuild()
        return None

    def buy_back(self, holder: Company, percent: int) -> str | None:
        """Buy back part of your company from a company that owns it."""
        if percent <= 0:
            return "The percent must be 1 or more."
        owned = self.shareholders_of(self.original).get(holder, 0)
        if percent > owned:
            return f"{holder.name} only owns {owned}% of your company."
        price = self.shares_price(self.original, percent)
        if price > self.company.money:
            return "You don't have enough money."
        self.actions.append(BuyBackShares(holder, percent, price))
        self._rebuild()
        return None

    # ---------- Internals ----------

    def _try(self, new_actions: list[Action]) -> bool:
        """Switch to new_actions only if the result is still valid: no
        negative money or goods. E.g. cancelling the purchase of some wood
        that a pending building already uses would leave -wood: refused."""
        old_actions = self.actions
        self.actions = new_actions
        self._rebuild()
        if self._valid:
            return True
        self.actions = old_actions
        self._rebuild()
        return False

    def _rebuild(self) -> None:
        """Recalculate the copy's money and plots from the original company
        plus the actions. Calculating it from scratch (instead of adding and
        subtracting on every click) means cancelling always leaves everything
        exactly as it was."""
        bought, sold = self.bought, self.sold

        self.company.money = (
            self.original.money
            - sum(p.price for p in bought)
            + sum(p.price for p in sold)
            # Goods: purchases are paid now; sales are paid later (when
            # someone buys them), so they don't add money here
            - sum(self.good_cost(a) for a in self.actions if isinstance(a, BuyGood))
            # Shares
            - sum(a.cost for a in self.actions if isinstance(a, InvestIn))
            + sum(a.price for a in self.actions if isinstance(a, SellShares))
            - sum(a.price for a in self.actions if isinstance(a, BuyBackShares))
        )
        self.company.plots[:] = (
            [p for p in self.original.plots if not _contains(sold, p)] + bought
        )

        # Inventory: the original one, minus the materials of pending
        # buildings (tools aren't spent, only needed), plus goods bought,
        # minus goods sold
        inventory = dict(self.original.inventory)
        for action in self.actions:
            if isinstance(action, BuildBuilding):
                for good, amount in action.building_type.materials:
                    inventory[good] = inventory.get(good, 0) - amount
            elif isinstance(action, UpgradeBuilding):
                for good, amount in action.building.building_type.materials:
                    inventory[good] = inventory.get(good, 0) - amount
            elif isinstance(action, BuyGood):
                inventory[action.good] = inventory.get(action.good, 0) + action.amount
            elif isinstance(action, SellGood):
                inventory[action.good] = inventory.get(action.good, 0) - action.amount

        self._valid = self.company.money >= 0 and all(n >= 0 for n in inventory.values())
        # Pending buildings must still be possible: e.g. cancelling the
        # purchase of a required tool, or of the tool that lowered the
        # manpower, would break a building already ordered
        manpower_used = sum(a.manpower for a in self.actions if isinstance(a, (BuildBuilding, UpgradeBuilding)))
        if manpower_used > self.company.manpower:
            self._valid = False
        for action in self.actions:
            if isinstance(action, BuildBuilding):
                needed = action.building_type.manpower_needed(inventory)
                if needed is None or needed > action.cost:
                    self._valid = False
        self.company.inventory = {good: n for good, n in inventory.items() if n > 0}
