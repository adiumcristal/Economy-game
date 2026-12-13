from engine.plots import Plot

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