class UITask:
    """Defines a task that Game will send to the UI."""

class AskCompanyNames(UITask):
    """Asks the UI to ask the players to choose a name for their company."""

    def __init__(self, player_amount):
        self.player_amount = player_amount

class ShowTurn(UITask):
    """Asks the UI to display the menu of the turn"""

class ShowMessage(UITask):
    """Asks the UI to show a short message (e.g. a bot's investment)."""

    def __init__(self, title: str, text: str):
        self.title = title
        self.text = text
