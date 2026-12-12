from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ui.ui_tasks import AskCompanyNames

from engine.actions import *

from engine.companies import *

if TYPE_CHECKING:
    from ui.ui import GameUI


@dataclass
class GameConfig:
    """Defines the configuration for a game"""

    bot_dificulty: int = 3
    starting_money: int = 1000000


class Game:
    """The class that will run the game."""

    def start_game(self, game_ui: GameUI, player_amount: int = 2, bot_amount: int = 5, game_config: GameConfig | None = None):
        if game_config is None:
            game_config = GameConfig()

        company_names = game_ui.do_task(AskCompanyNames(player_amount))

        if not isinstance(company_names, list):
            raise Exception("Actions must come in the form of a list, even if it is only one.")
        else:
            if not isinstance(company_names[0], CompanyNames):
                raise Exception("Ilegal action. Expected CompanyName")

        self.companies:list[Company] = []

        for name in company_names[0].names:
            self.companies.append(Company(name=name, money=1000000, plots=None))

