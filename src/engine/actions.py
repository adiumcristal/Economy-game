class Action:
    """Defines an action the UI tells the Game to execute."""


class CompanyNames(Action):
    """It's used to pass the names of the players to game."""

    def __init__(self, names:list[str]):
        self.names: list[str] = names