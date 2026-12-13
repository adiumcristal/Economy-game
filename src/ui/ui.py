from __future__ import annotations

from typing import TYPE_CHECKING

from engine.actions import CompanyNames
from ui.ui_tasks import UITask, AskCompanyNames, ShowTurn, ShowMessage, ShowVictory

from engine.companies import CompanyType, Company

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
        if isinstance(task, ShowTurn):
            return self._show_turn()
        if isinstance(task, ShowMessage):
            print(f"{task.title}: {task.text}")
        if isinstance(task, ShowVictory):
            print(f"{task.winner.name} won by {task.victory}!")

    def _ask_company_names(self, company_names_task: AskCompanyNames):

        player_amount: int = company_names_task.player_amount
        company_names: list[str] = []

        company_names.append(input("Introduce the name for a company:   "))
        for _ in range(player_amount - 1):
            company_names.append(input("Introduce another name for a company:   "))

        return [CompanyNames(company_names)]

    def _show_turn(self):
        if self.game.companies[self.game.turn].type == CompanyType.BOT:
            self._bot_turn()
        else:
            self._player_turn()

    def _player_turn(self):
        self.turn_running = True
        self._main_turn_menu()
        

    def _main_turn_menu(self):
        while self.turn_running:
            print(f"Round: {self.game.round}")
            print(f"Turn: {self.game.companies[self.game.turn].name}")
            print(f"Money: {self.game.companies[self.game.turn].money}")
            print("Choose an option. 1-Plots, 2-Market, 3-Invest, 4-Pass turn")
            choice = input("Choice:   ")
            match choice:
                case "1":
                    self._plots()
                case "2":
                    self._market()
                case "3":
                    self._invest()
                case "4":
                    self.turn_running = False


    def _plots(self):
        return

    def _buildings(self):
        return

    def _market(self):
        return

    def _invest(self):
        return
                

    def _bot_turn(self):
        self._player_turn()

    def _print_plots(self):
        for i, plot in enumerate(self.game.available_plots):
            print(f"{i}: {plot.name}:")
            print(f"   Size: {plot.size}")
            print(f"   Price: {plot.price:,}€".replace(",", " "))
            print(f"   Resources: ", end="")
            if len(plot.resources) == 0:
                print("none")
            else:
                print()
            for resource in plot.resources:
                print(f"      {resource.resource_type.resource.name}, amount: {resource.amount}")
            print("\n\n", end="") 