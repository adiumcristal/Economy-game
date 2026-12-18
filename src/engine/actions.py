from engine.plots import Plot
from engine.buildings import BuildingType
from engine.goods import GameGoodType

class Action:
    """Defines an action the UI tells the Game to execute."""


class CompanyNames(Action):
    """It's used to pass the names of the players to game."""

    def __init__(self, names:list[str]):
        self.names: list[str] = names

class BuyPlot(Action):
    """It is used when a player buys a plot."""

    def __init__(self, plot:Plot):
        self.plot = plot

class SellPlot(Action):
    """It is used when a player sells a plot."""

    def __init__(self, plot:Plot):
        self.plot = plot

class BuildBuilding(Action):
    """It is used when a player builds a building on one of their plots."""

    def __init__(self, plot:Plot, building_type:BuildingType, manpower:int = 0, cost:int = 0):
        self.plot = plot
        self.building_type = building_type
        self.cost = cost          # total manpower it needs (with the tools owned when ordered)
        self.manpower = manpower  # manpower spent this turn
        self.tools_used: dict = {}  # {tool: 1} tools used this turn for it

    @property
    def remaining(self) -> int:
        """Manpower still missing after this turn: built over the next turns."""
        return self.cost - self.manpower

class BuyGood(Action):
    """It is used when a company buys goods, from the exterior or the interior market."""

    def __init__(self, good:GameGoodType, amount:int, exterior:bool, listing=None):
        self.good = good
        self.amount = amount
        self.exterior = exterior  # True: exterior market (+40%), False: interior
        # Interior only: the sale (engine.market.Listing) it's bought from
        self.listing = listing

class SellGood(Action):
    """It is used when a company sells goods. They go to the interior market."""

    def __init__(self, good:GameGoodType, amount:int):
        self.good = good
        self.amount = amount

class InvestIn(Action):
    """Buy `percent` of another company. The money goes to that company."""

    def __init__(self, target, percent:int, cost:int):
        self.target = target    # the company invested in
        self.percent = percent
        self.cost = cost

class SellShares(Action):
    """Sell back `percent` of a company you own part of. That company pays
    you its current value for it."""

    def __init__(self, target, percent:int, price:int):
        self.target = target
        self.percent = percent
        self.price = price

class BuyBackShares(Action):
    """Buy back `percent` of your own company from a company that owns it."""

    def __init__(self, holder, percent:int, price:int):
        self.holder = holder    # the company that owned part of yours
        self.percent = percent
        self.price = price

class UpgradeBuilding(Action):
    """Upgrade a building one level. Costs the same as building it:
    its materials and its manpower (the rest is finished in later turns)."""

    def __init__(self, building, manpower:int = 0, cost:int = 0):
        self.building = building
        # Materials it spends (a part of the building's, see UPGRADE_COST_FACTORS)
        self.materials = list(building.building_type.materials)
        self.cost = cost          # total manpower
        self.manpower = manpower  # manpower spent this turn
        self.tools_used: dict = {}  # {tool: 1} tools used this turn for it

    @property
    def remaining(self) -> int:
        return self.cost - self.manpower

class SetBuildingOptions(Action):
    """Turn a building on/off, or its autosell on/off."""

    def __init__(self, building, active:bool, autosell:bool):
        self.building = building
        self.active = active
        self.autosell = autosell

class MineResource(Action):
    """Mine `amount` units of a resource of one of your plots. The plot's
    resource goes down and you get the good it gives."""

    def __init__(self, plot:Plot, resource, amount:int, manpower:int, tools_used:dict):
        self.plot = plot
        self.resource = resource      # engine.resources.Resource of the plot
        self.amount = amount
        self.manpower = manpower
        self.tools_used = tools_used  # {tool: how many used this turn}

class ExpandPlot(Action):
    """Pay to add +1 space to one of your plots."""

    def __init__(self, plot:Plot, cost:int):
        self.plot = plot
        self.cost = cost

class Sabotage(Action):
    """Try to sabotage a building of another company. Paid now; at the end of
    the turn it may succeed (the building is destroyed and the saboteur gets
    all its materials, upgrades included) or fail (the money is lost)."""

    def __init__(self, target, plot:Plot, building, cost:int):
        self.target = target      # the company that owns the building
        self.plot = plot
        self.building = building
        self.cost = cost



class PrepareSabotage(Action):
    """Start preparing the sabotage of a magnificent building of another
    company. Paid now; it's resolved after some rounds (see
    engine/magnificent.py), and the owner knows it's coming."""

    def __init__(self, target, plot: Plot, building, cost: int):
        self.target = target
        self.plot = plot
        self.building = building
        self.cost = cost


class ProtectBuilding(Action):
    """Buy one more protection level for one of your magnificent buildings."""

    def __init__(self, building, cost: int):
        self.building = building
        self.cost = cost


class HireWorkers(Action):
    """Pay for extra manpower this turn (see engine/workers.py)."""

    def __init__(self, amount: int, cost: int):
        self.amount = amount
        self.cost = cost


class TakeLoan(Action):
    """Borrow money from the bank (see engine/finance.py)."""

    def __init__(self, amount: int):
        self.amount = amount


class RepayLoan(Action):
    """Pay back part of your debt."""

    def __init__(self, amount: int):
        self.amount = amount


class SetResearch(Action):
    """Choose the technology to research (see engine/technology.py). The
    turn's technology points go to it at the end of the turn."""

    def __init__(self, technology):
        self.technology = technology


class FundResearch(Action):
    """Pay for extra technology points this turn (see TurnDraft.fund_cost)."""

    def __init__(self, points: int, cost: int):
        self.points = points
        self.cost = cost
