from engine.plots import Plot
from engine.goods import GameGoodType
from enum import Enum, auto

# With 100% of a company you get this part of its profit (45%), so buying
# shares is a way to earn money, not only to take control.
DIVIDEND_RATE = 0.45


class CompanyType(Enum):
    PLAYER = auto()
    BOT = auto()

class Company:
    """Defines a company that plays the game."""

    counter: int = 0

    def __init__(self, name: str = "", type: CompanyType = CompanyType.BOT, money: int = 300000, plots: list[Plot] | None = None,
                 inventory: dict[GameGoodType, int] | None = None) -> None:

        if not isinstance(money, int):
            raise Exception("Money must be an integer")

        if name == "":
            Company.counter += 1
            self.name: str = f"Company_{Company.counter}"
        else:
            self.name: str = name

        self._money: int = money
        self._plots: list[Plot] = plots if plots is not None else []
        self.type:CompanyType = type
        # Manpower available each turn to build. It doesn't carry over:
        # every turn starts with the full amount again
        # (every plot gives some, plus its magnificent buildings: see
        # manpower_per_turn)
        # Manpower available in the current turn: the turn's total minus what
        # buildings under construction took automatically (set by Game)
        self.manpower: int = self.manpower_per_turn

        # Who owns part of this company: {other company: percent (1-100)}.
        # Between all of them, at most 100%
        self.shareholders: dict["Company", int] = {}
        # Money earned and spent since this company last paid its investors
        # (see Game._pay_dividends)
        self.income: int = 0
        self.spending: int = 0

        # Advantages (bots, depending on their level; 0 for players):
        # extra production, cheaper purchases and better sales
        self.production_bonus: float = 0.0  # 0.1 = +10% output
        self.buy_discount: float = 0.0      # 0.05 = pays 5% less when buying
        self.sell_bonus: float = 0.0        # 0.05 = gets 5% more when selling
        # Goods the company owns: {good: amount}. A good that isn't in the
        # dict is the same as having 0 of it.
        self.inventory: dict[GameGoodType, int] = dict(inventory) if inventory else {}
        # Money owed to the bank (see engine/finance.py)
        self.debt: int = 0
        # Bots only: how it plays. "investor" bots try to win by investment
        # (taking control of the other companies, see engine/control.py)
        self.strategy: str = ""
        # Bots only: magnificent building it's saving money for (or None)
        self.magnificent_goal = None

    @property
    def money(self) -> int:
        """The _money property."""
        return self._money
    
    @money.setter
    def money(self, value:int) -> None:
        if not isinstance(value, int):
            raise Exception("Money must be an integer")
        self._money = value


    def add_plot(self, new_plot:Plot) -> None:
        """The function to add a plot for the player"""
        self._plots.append(new_plot)

    def remove_plot(self, plot_index:int) -> Plot:
        return self._plots.pop(plot_index)

    @property
    def plots(self) -> list[Plot]:
        return self._plots

    def copy(self) -> "Company":
        """A copy to work with without changing this company.

        The copy has its own plot list (adding/removing plots doesn't touch
        the original), but the Plot objects inside are the same ones, so they
        can still be compared with `is` against the game's plots."""
        new_company = Company(name=self.name, type=self.type, money=self.money, plots=list(self.plots),
                              inventory=self.inventory)  # Company() makes its own copy of the dict
        new_company.manpower = self.manpower
        new_company.production_bonus = self.production_bonus
        new_company.buy_discount = self.buy_discount
        new_company.sell_bonus = self.sell_bonus
        new_company.strategy = self.strategy
        new_company.debt = self.debt
        new_company.magnificent_goal = self.magnificent_goal
        return new_company

    @property
    def effects(self):
        """Boosts of its finished magnificent buildings (engine/magnificent.py)."""
        from engine.magnificent import effects_of
        return effects_of(self)

    @property
    def manpower_per_turn(self) -> int:
        """Each of its plots gives some manpower (see Plot.manpower; each
        extra plot less, see plots_manpower), and magnificent buildings can
        give more."""
        from engine.plots import plots_manpower
        return plots_manpower(self.plots) + self.effects.manpower

    def production_boost(self, building_type) -> float:
        """Its own production bonus for a type of building: bots' level,
        magnificent buildings and economies of scale (the plot's features
        are added apart)."""
        from engine.finance import scale_bonus
        return (self.production_bonus + self.effects.production_for(building_type.category)
                + scale_bonus(self, building_type))

    def buy_price(self, price: int) -> int:
        """What this company really pays for something that costs `price`."""
        return round(price * (1 - self.buy_discount - self.effects.buy))

    def sell_price(self, price: int) -> int:
        """What this company really gets for something sold at `price`."""
        return round(price * (1 + self.sell_bonus + self.effects.sell))

    def amount_of(self, good: GameGoodType) -> int:
        """How many units of a good the company has (0 if none)."""
        return self.inventory.get(good, 0)

    @property
    def owned_by_others(self) -> int:
        """Percent of this company owned by other companies."""
        return sum(self.shareholders.values())


def own_heritage(company: Company, market, money: int | None = None) -> dict[str, int]:
    """Everything a company owns except its shares of other companies:
    money, plots, buildings (the materials spent on them, upgrades included)
    and goods, at market price. `money` replaces the company's money (e.g.
    counting this turn's share deals)."""
    buildings = 0
    for plot in company.plots:
        for building in plot.buildings:
            buildings += sum(market.price(g) * n for g, n in building.materials_spent())
    return {
        "money": company.money if money is None else money,
        "plots": sum(plot.price for plot in company.plots),
        "buildings": buildings,
        "goods": sum(market.price(g) * n for g, n in company.inventory.items()),
        "debt": -company.debt,
    }
