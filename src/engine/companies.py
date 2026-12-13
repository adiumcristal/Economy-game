from engine.plots import Plot
from enum import Enum, auto

class CompanyType(Enum):
    PLAYER = auto()
    BOT = auto()

class Company:
    """Defines a company that plays the game."""

    counter: int = 0

    def __init__(self, name: str = "", type: CompanyType = CompanyType.BOT, money: int = 300000, plots: list[Plot] | None = None) -> None:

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
        self.total_actions:int = 1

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
        new_company = Company(name=self.name, type=self.type, money=self.money, plots=list(self.plots))
        new_company.total_actions = self.total_actions
        return new_company

    def calculate_value(self) -> int:
        total_value = 0
        
        for plot in self.plots:
            total_value += plot.price

        return total_value
