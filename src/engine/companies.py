from engine.plots import Plot
from enum import Enum, auto

class CompanyType(Enum):
    PLAYER = auto()
    BOT = auto()

class Company:
    """Defines a company that plays the game."""

    counter: int = 0

    def __init__(self, name: str = "", type: CompanyType = CompanyType.BOT, money: int = 1000000, plots: list[Plot] | None = None) -> None:

        if not isinstance(money, int):
            raise Exception("Money must be an integer")

        if name == "":
            Company.counter += 1
            self.name: str = f"Company_{Company.counter}"
        else:
            self.name: str = name

        self._money: int = money
        self._plots: list[Plot] = plots if plots is not None else []
        self.type = type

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
