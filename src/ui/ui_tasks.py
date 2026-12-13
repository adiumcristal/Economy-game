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


class ShowVictory(UITask):
    """The game is over: shows the winner and the ranking. The UI returns
    when the player has seen it."""

    def __init__(self, winner, victory: str, ranking):
        self.winner = winner      # the Company that won
        self.victory = victory    # how: "heritage"...
        self.ranking = ranking    # [(company, heritage parts)], best first
