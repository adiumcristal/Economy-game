from __future__ import annotations

from typing import TYPE_CHECKING

from engine.actions import CompanyNames
from ui.ui_tasks import UITask, AskCompanyNames

if TYPE_CHECKING:
    from game import Game


class GameUI:
    """The class that will show the interface of the game."""

    def __init__(self, game: Game):
        self.game = game

    def run(self):
        self.game.start_game(self)

    def do_task(self, task: UITask):
        if isinstance(task, AskCompanyNames):
            return self._ask_company_names(task)

    def _ask_company_names(self, company_names_task: AskCompanyNames):

        player_amount: int = company_names_task.player_amount
        company_names: list[str] = []

        company_names.append(input("Introduce the name for a company:   "))
        for _ in range(player_amount - 1):
            company_names.append(input("Introduce another name for a company:   "))

        return [CompanyNames(company_names)]
