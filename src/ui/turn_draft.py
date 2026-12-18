"""Working copy of a company during its turn.

The UI changes this draft while the player buys, sells or cancels. The real
Company in Game is never touched: the draft only records Actions, which are
handed to Game when the turn ends.
"""

from engine.actions import (Action, BuyPlot, SellPlot, BuildBuilding, BuyGood, SellGood, InvestIn,
                            SellShares, BuyBackShares, UpgradeBuilding, SetBuildingOptions,
                            MineResource, ExpandPlot, Sabotage, PrepareSabotage, ProtectBuilding,
                            HireWorkers, TakeLoan, RepayLoan, SetResearch, FundResearch)
from engine.sabotage import SABOTAGE_CHANCE, SABOTAGE_COOLDOWN, sabotage_cost, sabotage_loot
from engine.buildings import REQUIRED, ToolsList
import math
from engine.buildings import Building, upgrade_type
from engine.companies import DIVIDEND_RATE
from engine.buildings import round_half_up
from engine.buildings import BuildingType, GoodsList
from engine.companies import Company, own_heritage
from engine.control import Control, fair_price, TAKEOVER_PREMIUM
from engine import magnificent
from engine.workers import hiring_cost
from engine import finance
from engine.goods import GameGoodType
from engine.market import Market, Listing
from engine.plots import Plot, price_for_owner
from engine import technology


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
        if self.company.money <= self.plot_cost(plot):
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
        if self.has_magnificent(plot):
            return False
        without_builds = [a for a in self.actions
                          if not (isinstance(a, BuildBuilding) and a.plot is plot)]
        if self.is_pending_buy(plot):
            return self._try([a for a in without_builds
                              if not (isinstance(a, BuyPlot) and a.plot is plot)])
        return self._try(without_builds + [SellPlot(plot)])

    def plot_cost(self, plot: Plot) -> int:
        """What buying this plot costs you now: dearer the more plots you have
        (counting this turn's purchases and sales), see price_for_owner."""
        return self.company.buy_price(price_for_owner(plot, len(self.company.plots)))

    def _plots_cost(self) -> int:
        """Money spent on this turn's plot purchases, in order (each one
        counts the plots you had at that moment, like the game does)."""
        owned, total = len(self.original.plots), 0
        for a in self.actions:
            if isinstance(a, BuyPlot):
                total += self.company.buy_price(price_for_owner(a.plot, owned))
                owned += 1
            elif isinstance(a, SellPlot):
                owned -= 1
        return total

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
        key = ("builds", id(plot), len(self.actions))
        cache = self._cache
        if key not in cache:
            cache[key] = [a for a in self.actions if isinstance(a, BuildBuilding) and a.plot is plot]
        return cache[key]

    def used_space(self, plot: Plot) -> int:
        """Space taken on the plot: its buildings (with their upgrades),
        buildings ordered this turn and upgrades ordered this turn."""
        key = ("space", id(plot), len(self.actions))
        if key in self._cache:
            return self._cache[key]
        built = sum(b.space for b in plot.buildings)
        pending = sum(a.building_type.size for a in self.pending_builds(plot))
        upgrades = sum(math.ceil(a.building.building_type.size / 2) for a in self.actions
                       if isinstance(a, UpgradeBuilding) and any(a.building is b for b in plot.buildings))
        self._cache[key] = built + pending + upgrades
        return self._cache[key]

    # ---------- Plot expansions ----------

    def pending_expansions(self, plot: Plot) -> int:
        return sum(1 for a in self.actions if isinstance(a, ExpandPlot) and a.plot is plot)

    def plot_size(self, plot: Plot) -> int:
        """Size of a plot counting this turn's expansions."""
        return plot.size + self.pending_expansions(plot)

    def expansion_cost(self, plot: Plot) -> int:
        """What the next expansion of this plot costs (after this turn's ones)."""
        discount = self.company.effects.expand
        return round(plot.expansion_cost(self.pending_expansions(plot)) * (1 - discount))

    def expand(self, plot: Plot) -> str | None:
        """+1 space to one of your plots. None if it worked, else the reason."""
        if not any(p is plot for p in self.company.plots):
            return "It's not your plot."
        cost = self.expansion_cost(plot)
        if cost > self.company.money:
            return "You don't have enough money."
        self.actions.append(ExpandPlot(plot, cost))
        self._rebuild()
        return None

    def cancel_expansion(self, plot: Plot) -> bool:
        """Undo the last expansion of this plot done this turn (refused if
        that space is already used)."""
        last = [a for a in self.actions if isinstance(a, ExpandPlot) and a.plot is plot]
        if not last:
            return False
        return self._try([a for a in self.actions if a is not last[-1]])

    # ---------- Sabotage ----------

    def sabotage_cost(self, building: Building) -> int:
        return sabotage_cost(self.goods_market, building)

    def pending_sabotage(self, building: Building) -> Sabotage | None:
        for a in self.actions:
            if isinstance(a, Sabotage) and a.building is building:
                return a
        return None

    def sabotage(self, target: Company, plot: Plot, building: Building) -> str | None:
        """Order a sabotage (resolved at the end of the turn)."""
        if target is self.original:
            return "You can't sabotage yourself."
        if not self.can_sabotage:
            return self.sabotage_locked_reason()
        if building.building_type.is_magnificent:
            return "A magnificent building can't be sabotaged at once: prepare a sabotage."
        if self.pending_sabotage(building):
            return "You're already sabotaging it this turn."
        wait = self.sabotage_wait
        if wait:
            return wait
        cost = self.sabotage_cost(building)
        if cost > self.company.money:
            return "You don't have enough money."
        self.actions.append(Sabotage(target, plot, building, cost))
        self._rebuild()
        return None

    @property
    def can_sabotage(self) -> bool:
        """Sabotage is unlocked by a technology (SABOTAGE effect)."""
        return self.company.effects.sabotage

    @property
    def sabotage_wait(self) -> str | None:
        """Why it can't sabotage now (one sabotage, then a wait), or None."""
        if any(isinstance(a, Sabotage) for a in self.actions):
            return f"One sabotage per turn (then wait {SABOTAGE_COOLDOWN} rounds)."
        left = self.original.sabotage_cooldown
        if left > 0:
            return f"Your saboteurs are lying low: you can sabotage again in {left} rounds."
        return None

    @staticmethod
    def sabotage_locked_reason() -> str:
        techs = [t.name for t in technology.TECHNOLOGIES if t.effects.sabotage]
        return f"Research {' or '.join(techs)} to sabotage."

    # ---------- Technologies (see engine/technology.py) ----------

    @property
    def research(self):
        """Technology being researched, counting this turn's choice."""
        for a in reversed(self.actions):
            if isinstance(a, SetResearch):
                return a.technology
        return self.original.research

    def research_problem(self, tech) -> str | None:
        if tech in self.original.researched:
            return "It's already researched."
        missing = [t.name for t in tech.requires if t not in self.original.researched]
        if missing:
            return f"Research {', '.join(missing)} first."
        return None

    def set_research(self, tech) -> str | None:
        """Research `tech` from now on (None: research nothing)."""
        if tech is not None:
            problem = self.research_problem(tech)
            if problem:
                return problem
        self.actions = [a for a in self.actions if not isinstance(a, SetResearch)]
        if tech is not self.original.research:
            self.actions.append(SetResearch(tech))
        return None

    def research_points(self) -> int:
        """Technology points expected at the end of this turn: the base, the
        technologies' and magnificent buildings' TECH effect and the active
        research buildings (if they get their inputs)."""
        total = technology.BASE_POINTS + self.company.effects.tech
        for plot in self.company.plots:
            for building in plot.buildings:
                if not building.building_type.research or building.under_construction:
                    continue
                if self.options_of(building)[0]:
                    total += Building.research_at(building.building_type, building.level,
                                                  self.boost(plot, building.building_type))
        return int(total)

    @property
    def funded(self) -> int:
        """Technology points paid for this turn."""
        return sum(a.points for a in self.actions if isinstance(a, FundResearch))

    def fund_cost(self, points: int) -> int:
        """What funding `points` more technology points costs now."""
        return technology.fund_cost(len(self.original.researched), self.funded, points)

    def fund_limit(self) -> int:
        """Points that can still be paid for this turn: as many as you make."""
        return max(0, self.research_points() - self.funded)

    def fund(self, points: int) -> str | None:
        """Pay for extra technology points this turn. None if it worked."""
        if self.research is None:
            return "Choose a technology to research first."
        if points <= 0:
            return "The amount must be 1 or more."
        if points > self.fund_limit():
            return f"At most {self.fund_limit()} more points this turn (as many as you make)."
        cost = self.fund_cost(points)
        if cost > self.company.money:
            return "You don't have enough money."
        self.actions.append(FundResearch(points, cost))
        self._rebuild()
        return None

    def tech_progress(self, tech) -> int:
        return self.original.research_progress.get(tech, 0)

    # ---------- Magnificent buildings (see engine/magnificent.py) ----------

    def magnificent_owner(self, building_type: BuildingType) -> Company | None:
        """The company that finished this magnificent building, or None."""
        for company in self.companies or [self.original]:
            for plot in company.plots:
                if any(b.building_type is building_type and not b.under_construction for b in plot.buildings):
                    return company
        return None

    def magnificent_builders(self, building_type: BuildingType) -> list[Company]:
        """Companies building it right now (under construction)."""
        return [c for c in (self.companies or [self.original])
                if any(b.building_type is building_type and b.under_construction
                       for p in c.plots for b in p.buildings)]

    @staticmethod
    def has_magnificent(plot: Plot) -> bool:
        return any(b.building_type.is_magnificent for b in plot.buildings)

    def protection_level(self, building: Building) -> int:
        """Protection of one of your magnificent buildings, with this turn's purchases."""
        return building.protection + sum(1 for a in self.actions
                                         if isinstance(a, ProtectBuilding) and a.building is building)

    def protection_cost(self, building: Building) -> int | None:
        """What the next protection level costs (None at the maximum)."""
        return magnificent.protection_cost(self.goods_market, building.building_type,
                                           self.protection_level(building))

    def protect(self, building: Building) -> str | None:
        """Buy one more protection level. None if it worked, else the reason."""
        if not building.building_type.is_magnificent or self.plot_of(building) is None:
            return "Only your magnificent buildings can be protected."
        cost = self.protection_cost(building)
        if cost is None:
            return "It already has the maximum protection."
        if cost > self.company.money:
            return "You don't have enough money."
        self.actions.append(ProtectBuilding(building, cost))
        self._rebuild()
        return None

    def prepare_sabotage_cost(self, building: Building) -> int:
        return magnificent.sabotage_cost(self.goods_market, building.building_type)

    def pending_prepare(self, building: Building) -> PrepareSabotage | None:
        for a in self.actions:
            if isinstance(a, PrepareSabotage) and a.building is building:
                return a
        return None

    def preparing(self, building: Building) -> bool:
        """You're already preparing a sabotage of it (this or earlier turns)."""
        return self.pending_prepare(building) is not None or any(
            t.saboteur is self.original for t in building.threats)

    def prepare_sabotage(self, target: Company, plot: Plot, building: Building) -> str | None:
        """Start preparing the sabotage of a magnificent building."""
        if target is self.original:
            return "You can't sabotage yourself."
        if not self.can_sabotage:
            return self.sabotage_locked_reason()
        if not building.building_type.is_magnificent:
            return "Only magnificent buildings need a prepared sabotage."
        if building.under_construction:
            return "It isn't finished yet."
        if self.preparing(building):
            return "You're already preparing a sabotage of it."
        cost = self.prepare_sabotage_cost(building)
        if cost > self.company.money:
            return "You don't have enough money."
        self.actions.append(PrepareSabotage(target, plot, building, cost))
        self._rebuild()
        return None

    def plot_of(self, building: Building) -> Plot | None:
        for plot in self.company.plots:
            if any(b is building for b in plot.buildings):
                return plot
        return None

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

    # ---------- Tools ----------
    # Each tool can be used once per turn (to build, upgrade or mine one
    # unit). Used tools are counted from this turn's actions.

    def tools_used(self, tool: GameGoodType) -> int:
        return sum(getattr(a, "tools_used", {}).get(tool, 0) for a in self.actions)

    def free_tools(self, tool: GameGoodType) -> int:
        """Units of a tool not used yet this turn."""
        return self.company.amount_of(tool) - self.tools_used(tool)

    def helpful_tool(self, tools: ToolsList) -> GameGoodType | None:
        """The best free tool (lowest multiplier) among optional ones, or None."""
        options = [(m, t) for t, m in tools if m != REQUIRED and self.free_tools(t) > 0]
        return min(options, key=lambda o: o[0])[1] if options else None

    def missing_required_tools(self, tools: ToolsList, units: int = 1) -> list[GameGoodType]:
        """Required tools without enough free units (one per unit)."""
        return [t for t, m in tools if m == REQUIRED and self.free_tools(t) < units]

    # ---------- Manpower ----------

    def manpower_cost(self, building_type: BuildingType, use_tool: bool = True) -> int | None:
        """Manpower this building needs. With use_tool, the best free
        helpful tool lowers it. None if a required tool isn't free."""
        if self.missing_required_tools(building_type.tools):
            return None
        tool = self.helpful_tool(building_type.tools) if use_tool else None
        return building_type.manpower_with(tool) if tool else building_type.manpower

    def _tools_for(self, building_type: BuildingType, use_tool: bool) -> dict:
        """Tools a build/upgrade uses: the required ones and, if chosen, the best helpful one."""
        used = {t: 1 for t, m in building_type.tools if m == REQUIRED}
        tool = self.helpful_tool(building_type.tools) if use_tool else None
        if tool:
            used[tool] = used.get(tool, 0) + 1
        return used

    @property
    def manpower_left(self) -> int:
        """Manpower still available this turn: the turn's total minus what
        buildings, upgrades and mining use."""
        return self.company.manpower + self.hired - sum(
            a.manpower for a in self.actions if isinstance(a, (BuildBuilding, UpgradeBuilding, MineResource))
        )

    # ---------- Bank loans (see engine/finance.py) ----------

    @property
    def debt(self) -> int:
        """Your debt counting this turn's loans and repayments."""
        return (self.original.debt + sum(a.amount for a in self.actions if isinstance(a, TakeLoan))
                - sum(a.amount for a in self.actions if isinstance(a, RepayLoan)))

    def loan_limit(self) -> int:
        """How much more you can borrow now."""
        own = self.heritage_of(self.original) + self.debt  # what you own, without the debt
        return max(0, int(own * finance.LOAN_SHARE) - self.debt)

    def borrow(self, amount: int) -> str | None:
        if amount <= 0:
            return "The amount must be 1 or more."
        if amount > self.loan_limit():
            return f"The bank lends you at most {self.loan_limit():,} € more.".replace(",", " ")
        self.actions.append(TakeLoan(amount))
        self._rebuild()
        return None

    def repay(self, amount: int) -> str | None:
        if amount <= 0:
            return "The amount must be 1 or more."
        if amount > self.debt:
            return "That's more than you owe."
        if amount > self.company.money:
            return "You don't have enough money."
        self.actions.append(RepayLoan(amount))
        self._rebuild()
        return None

    # ---------- Hiring workers (see engine/workers.py) ----------

    @property
    def hired(self) -> int:
        """Workers hired this turn."""
        return sum(a.amount for a in self.actions if isinstance(a, HireWorkers))

    def hire_cost(self, amount: int) -> int:
        """What hiring `amount` more workers costs now."""
        return hiring_cost(self.hired, amount, self.company.manpower_per_turn)

    def hire(self, amount: int) -> str | None:
        """Hire workers for this turn. None if it worked, else the reason."""
        if amount <= 0:
            return "The amount must be 1 or more."
        cost = self.hire_cost(amount)
        if cost > self.company.money:
            return "You don't have enough money."
        self.actions.append(HireWorkers(amount, cost))
        self._rebuild()
        return None

    # ---------- Mining ----------

    def resource_left(self, resource) -> int:
        """Units of a plot resource left, counting what was mined this turn."""
        mined = sum(a.amount for a in self.actions if isinstance(a, MineResource) and a.resource is resource)
        return resource.amount - mined

    def mining_cost(self, resource, amount: int, use_tools: bool) -> tuple[int, dict] | None:
        """(manpower, tools used) to mine `amount` units. Each free helpful
        tool helps one unit (best tools first). None if there aren't enough
        free required tools (one per unit)."""
        rtype = resource.resource_type.resource
        if self.missing_required_tools(rtype.tools, amount):
            return None
        used = {t: amount for t, m in rtype.tools if m == REQUIRED}
        total = 0.0
        helped = 0
        if use_tools:
            for multiplier, tool in sorted((m, t) for t, m in rtype.tools if m != REQUIRED):
                n = min(amount - helped, self.free_tools(tool) - used.get(tool, 0))
                if n > 0:
                    used[tool] = used.get(tool, 0) + n
                    total += n * rtype.manpower * multiplier
                    helped += n
        total += (amount - helped) * rtype.manpower
        return round_half_up(total), used

    def locked_good_reason(self, good: GameGoodType) -> str | None:
        """Why a good can't be bought or mined yet (None if it can)."""
        if self.company.has_good(good):
            return None
        tech = technology.GOOD_TECH.get(good)
        return f"Research {tech.name} to get {good.good.name}." if tech else f"{good.good.name} is locked."

    def mining_problem(self, resource, amount: int, use_tools: bool) -> str | None:
        locked = self.locked_good_reason(resource.resource_type.resource.good)
        if locked:
            return locked
        if amount <= 0:
            return "The amount must be 1 or more."
        if amount > self.resource_left(resource):
            return f"There are only {self.resource_left(resource)} left."
        cost = self.mining_cost(resource, amount, use_tools)
        if cost is None:
            tools = ", ".join(t.good.name for t, m in resource.resource_type.resource.tools if m == REQUIRED)
            return f"You need a free {tools} for each unit."
        if cost[0] > self.manpower_left:
            return f"Not enough manpower: it needs {cost[0]}, you have {self.manpower_left} left."
        return None

    def mine(self, plot: Plot, resource, amount: int, use_tools: bool) -> str | None:
        problem = self.mining_problem(resource, amount, use_tools)
        if problem:
            return problem
        manpower, tools = self.mining_cost(resource, amount, use_tools)
        self.actions.append(MineResource(plot, resource, amount, manpower, tools))
        self._rebuild()
        return None

    # ---------- Building ----------

    def build_problem(self, plot: Plot, building_type: BuildingType) -> str | None:
        """Why this building can't be built here, or None if it can."""
        if not self.company.can_use(building_type):
            tech = technology.BUILDING_TECH.get(building_type)
            return f"Research {tech.name if tech else '?'} first."
        if not self.can_build_type(plot, building_type):
            return f"There's already a {building_type.name} on this plot."
        if building_type.is_magnificent:
            if building_type not in magnificent.APPEARED:
                when = magnificent.appears_in(building_type)
                return (f"It appears in round {when}." if when is not None
                        else "It isn't in this game.")
            owner = self.magnificent_owner(building_type)
            if owner is not None:
                return f"{owner.name} already built it: there's only one in the game."
            if self.original in self.magnificent_builders(building_type) or any(
                    a.building_type is building_type for a in self.actions if isinstance(a, BuildBuilding)):
                return "You're already building it."
        if self.used_space(plot) + building_type.size > self.plot_size(plot):
            return "There isn't enough space on this plot."
        missing = self.missing_materials(building_type)
        if missing:
            listed = ", ".join(f"{good.good.name} ×{amount}" for good, amount in missing)
            return f"Not enough materials. Missing: {listed}"
        if self.missing_required_tools(building_type.tools):
            tools = ", ".join(t.good.name for t in self.missing_required_tools(building_type.tools))
            return f"Needs a free {tools} (1 use per turn)"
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
            self.company.buy_price(amount * (self.goods_market.interior_price(good) if listing
                                             else self.goods_market.exterior_buy_price(good)))
            for good, amount, listing in plan
        )

    def missing_materials_cost(self, building_type: BuildingType) -> int:
        """What buying the missing materials costs (interior first, then exterior)."""
        return self.plan_cost(self.materials_purchase_plan(building_type))

    def buy_materials_and_build(self, plot: Plot, building_type: BuildingType, use_tool: bool = True) -> str | None:
        """Buy the missing materials (interior first) and build. All or
        nothing: if any step fails, nothing changes. Returns None if it
        worked, or the reason it didn't."""
        return self._buy_materials_then(
            building_type,
            lambda: None if self.build(plot, building_type, use_tool)
            else (self.build_problem(plot, building_type) or "It can't be built."),
        )

    def upgrade_type(self, building: Building) -> BuildingType:
        """What the next upgrade of a building costs (materials, manpower),
        as a BuildingType (see engine.buildings.upgrade_type)."""
        return upgrade_type(building.building_type, building.level + 1)

    def buy_materials_and_upgrade(self, building: Building, use_tool: bool = True) -> str | None:
        """Same as buy_materials_and_build, but upgrading a building."""
        return self._buy_materials_then(self.upgrade_type(building), lambda: self.upgrade(building, use_tool))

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
        if building.building_type.is_magnificent:
            return "Magnificent buildings can't be upgraded."
        if not building.can_upgrade:
            return "It's already at the maximum level."
        missing = self.missing_materials(self.upgrade_type(building))
        if missing:
            listed = ", ".join(f"{good.good.name} ×{amount}" for good, amount in missing)
            return f"Not enough materials. Missing: {listed}"
        plot = self.plot_of(building)
        extra = math.ceil(building.building_type.size / 2)
        if plot and self.used_space(plot) + extra > self.plot_size(plot):
            return f"There isn't enough space on this plot: the upgrade needs {extra} more."
        if self.missing_required_tools(building.building_type.tools):
            tools = ", ".join(t.good.name for t in self.missing_required_tools(building.building_type.tools))
            return f"Needs a free {tools} (1 use per turn)"
        return None

    def upgrade(self, building: Building, use_tool: bool = True) -> str | None:
        """Upgrade a building one level: same materials and manpower as
        building it. Returns None if it worked, or the reason it didn't."""
        problem = self.upgrade_problem(building)
        if problem:
            return problem
        utype = self.upgrade_type(building)
        cost = self.manpower_cost(utype, use_tool)
        action = UpgradeBuilding(building, manpower=min(cost, self.manpower_left), cost=cost)
        action.materials = list(utype.materials)
        action.tools_used = self._tools_for(utype, use_tool)
        self.actions.append(action)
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

    def boost(self, plot: Plot, building_type: BuildingType) -> float:
        """Production bonus of a building type on a plot: the plot's features
        plus the company's own bonus (bots)."""
        return plot.boost_for(building_type) + self.company.production_boost(building_type)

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
                    boost = self.boost(plot, building.building_type)
                    total += sum(market.price(good) * amount
                                 for good, amount in Building.output_at(building.building_type, level, boost))
        for company in self.companies:
            percent = self.my_share_of(company)
            if company is self.original or percent == 0:
                continue
            profit = max(0, company.income - company.spending)
            total += round_half_up(profit * percent / 100 * DIVIDEND_RATE)
        # Production rates can have decimals: whole euros
        return round_half_up(total)

    def build(self, plot: Plot, building_type: BuildingType, use_tool: bool = True) -> bool:
        """Order a building on a plot. Returns False if it can't be built
        (see build_problem for the reason)."""
        if self.build_problem(plot, building_type):
            return False
        # The cost is fixed when ordering it, with the free tools chosen now.
        # This turn it takes all the manpower it can; the rest, later turns
        cost = self.manpower_cost(building_type, use_tool)
        action = BuildBuilding(plot, building_type, manpower=min(cost, self.manpower_left), cost=cost)
        action.tools_used = self._tools_for(building_type, use_tool)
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

    def buy_back_sale(self, sale: SellGood, amount: int) -> str | None:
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
        return self.company.buy_price(unit * action.amount)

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
        locked = self.locked_good_reason(good)
        if locked:
            return locked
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
        if not self._try(self.actions + [SellGood(good, amount)]):
            return f"You've already used some of those {good.good.name} this turn."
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

    def heritage_of(self, company: Company) -> int:
        """Heritage without shares (what share prices are based on). Yours and
        other companies' money include this turn's changes."""
        # Cached until the next action (it's slow: every building's materials)
        key = (id(company), len(self.actions))
        cache = self.__dict__.setdefault("_heritage_cache", {})
        if key not in cache:
            cache[key] = self._heritage_of(company)
        return cache[key]

    def _heritage_of(self, company: Company) -> int:
        if company is self.original:
            return sum(own_heritage(self.company, self.goods_market).values())
        return sum(own_heritage(company, self.goods_market, self.money_of(company)).values())

    def control(self) -> Control:
        """Who controls whom, counting this turn's share deals."""
        return Control(self.companies, self.shareholders_of)

    def invest_price(self, company: Company, percent: int) -> int:
        """What buying `percent` more of a company costs (fair price)."""
        mine = self.my_share_of(company)
        return fair_price(self.heritage_of(company), mine, mine + percent)

    def sell_price(self, company: Company, percent: int) -> int:
        """What the company pays you for `percent` of it (fair price)."""
        mine = self.my_share_of(company)
        return fair_price(self.heritage_of(company), mine, mine - percent)

    def buy_back_price(self, holder: Company, percent: int) -> int:
        """What buying back `percent` of your company from `holder` costs:
        the fair price, plus the takeover premium if `holder` is part of
        the group that controls you."""
        owned = self.shareholders_of(self.original).get(holder, 0)
        price = fair_price(self.heritage_of(self.original), owned, owned - percent)
        if self.control().holder_is_controller(self.original, holder):
            price = round(price * (1 + TAKEOVER_PREMIUM))
        return price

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
        if self.heritage_of(company) <= 0:
            return f"{company.name} has nothing yet."
        if self.invest_price(company, percent) > self.company.money:
            return "You don't have enough money."
        return None

    def invest(self, company: Company, percent: int) -> str | None:
        """Buy `percent` of another company. None if it worked, else the reason."""
        problem = self.invest_problem(company, percent)
        if problem:
            return problem
        self.actions.append(InvestIn(company, percent, self.invest_price(company, percent)))
        self._rebuild()
        return None

    def sell_shares(self, company: Company, percent: int) -> str | None:
        """Sell back part of what you own of another company: it pays you."""
        if percent <= 0:
            return "The percent must be 1 or more."
        if percent > self.my_share_of(company):
            return f"You only own {self.my_share_of(company)}% of {company.name}."
        controllers = self.control().controllers(self.original)
        if controllers:
            return f"{controllers[0].name} controls your company: it doesn't let you sell your shares."
        price = self.sell_price(company, percent)
        if price > self.money_of(company):
            return f"{company.name} doesn't have enough money to pay you {price} €."
        self.actions.append(SellShares(company, percent, price))
        self._rebuild()
        return None

    def buy_back_shares(self, holder: Company, percent: int) -> str | None:
        """Buy back part of your company from a company that owns it."""
        if percent <= 0:
            return "The percent must be 1 or more."
        owned = self.shareholders_of(self.original).get(holder, 0)
        if percent > owned:
            return f"{holder.name} only owns {owned}% of your company."
        price = self.buy_back_price(holder, percent)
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
        # Cached answers (used space...) are only valid until the next change
        self._cache: dict = {}
        bought, sold = self.bought, self.sold

        self.company.money = (
            self.original.money
            - self._plots_cost()
            + sum(self.company.sell_price(p.price) for p in sold)
            # Goods: purchases are paid now; sales are paid later (when
            # someone buys them), so they don't add money here
            - sum(self.good_cost(a) for a in self.actions if isinstance(a, BuyGood))
            # Shares
            - sum(a.cost for a in self.actions if isinstance(a, InvestIn))
            + sum(a.price for a in self.actions if isinstance(a, SellShares))
            - sum(a.price for a in self.actions if isinstance(a, BuyBackShares))
            # Expansions and sabotages are paid now
            - sum(a.cost for a in self.actions
                  if isinstance(a, (ExpandPlot, Sabotage, PrepareSabotage, ProtectBuilding, HireWorkers,
                                    FundResearch)))
            # Loans
            + sum(a.amount for a in self.actions if isinstance(a, TakeLoan))
            - sum(a.amount for a in self.actions if isinstance(a, RepayLoan))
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
                for good, amount in action.materials:
                    inventory[good] = inventory.get(good, 0) - amount
            elif isinstance(action, BuyGood):
                inventory[action.good] = inventory.get(action.good, 0) + action.amount
            elif isinstance(action, SellGood):
                inventory[action.good] = inventory.get(action.good, 0) - action.amount
            elif isinstance(action, MineResource):
                good = action.resource.resource_type.resource.good
                inventory[good] = inventory.get(good, 0) + action.amount

        self._valid = self.company.money >= 0 and all(n >= 0 for n in inventory.values())
        # Cancelling an expansion can't leave buildings without space
        for plot in self.company.plots:
            if self.used_space(plot) > self.plot_size(plot):
                self._valid = False
        # Pending buildings must still be possible: e.g. cancelling the
        # purchase of a required tool, or of the tool that lowered the
        # manpower, would break a building already ordered
        manpower_used = sum(a.manpower for a in self.actions
                            if isinstance(a, (BuildBuilding, UpgradeBuilding, MineResource)))
        if manpower_used > self.company.manpower + self.hired:
            self._valid = False
        # Tools used this turn must still be owned (e.g. selling or cancelling
        # the purchase of a drill that was already used is refused)
        used: dict = {}
        for action in self.actions:
            for tool, n in getattr(action, "tools_used", {}).items():
                used[tool] = used.get(tool, 0) + n
        if any(inventory.get(tool, 0) < n for tool, n in used.items()):
            self._valid = False
        self.company.inventory = {good: n for good, n in inventory.items() if n > 0}
