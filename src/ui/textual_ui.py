from textual.app import App
from textual.screen import Screen
from textual.widgets import Header, Footer, Static, Button, Select, Input
from textual.containers import Vertical, Horizontal

from typing import cast

from enum import Enum, auto
from game import Game, GameConfig

class Menu(Enum):
    MAIN = auto()
    SELECT_GAME = auto()
    CREATE_GAME = auto()


class MainMenu(Screen):
    DEFAULT_CSS = """
    MainMenu Horizontal > Static {
        width: auto;
    }
    """

    def compose(self):
        yield Header()
        with Vertical():
            yield Static("Main menu")
            with Horizontal():
                yield Button("Play", id="play")
                yield Button("Exit", id="exit")

        yield Footer()

class SelectGameMenu(Screen):
    DEFAULT_CSS = """
        MainMenu Horizontal > Static {
            width: auto;
        }
        """

    def compose(self):
        yield Header()
        with Vertical():
            yield Button("New Game", id="new_game")
            yield Button("Back", id="back")

        yield Footer()

class CreateGameMenu(Screen):
    DEFAULT_CSS = """
    MainMenu Horizontal > Static {
        width: auto;
    }
    """

    def compose(self):
        yield Header()
        with Vertical():
            yield Static("New game configuration")

            yield Static("Number of players:")
            yield Select([("1", 1), ("2", 2), ("3", 3), ("4", 4), ("5", 5), ("6", 6), ("7", 7), ("8", 8), ("9", 9), ("10", 10)], prompt="Choose the number of players", id="select_number_players")

            yield Static("Number of bots:")
            yield Select([("1", 1), ("2", 2), ("3", 3), ("4", 4), ("5", 5), ("6", 6), ("7", 7), ("8", 8), ("9", 9), ("10", 10)], value=5, id="select_number_bots")

            yield Static("Level of bots:")
            yield Select([("1", 1), ("2", 2), ("3", 3), ("4", 4), ("5", 5)], value=3, id="select_level_bots")

            yield Static("Starting money:")
            yield Input(value="1000000", type="integer", id="starting_money")

            yield Static("Total plots:")
            yield Input(value="30", type="integer", id="total_plots")
            
            yield Button("Create Game", id="create_game")
            yield Button("Back", id="back")

        yield Footer()

class ChoosePlayerNames(Screen):
    def compose(self):
        yield Header()

        for 

        yield Footer()

class MarketConqueror(App):
    # Installed screens are created once and kept alive when popped,
    # so the values chosen in them are still there when coming back.
    SCREENS = {"create_game": CreateGameMenu}

    def on_mount(self):
        self.player_amount: int | None = None
        self.bot_amount: int | None = None
        self.push_screen(MainMenu())

    def on_button_pressed(self, event: Button.Pressed):
        match event.button.id:
            case "exit":
                self.exit()

            case "play":
                self.push_screen(SelectGameMenu())

            case "new_game":
                self.push_screen("create_game")

            case "create_game":
                self._save_game_settings()

            case "back":
                self.pop_screen()

    def _save_game_settings(self):
        self.game = Game()
        players = self.query_one("#select_number_players", Select).value
        bots = self.query_one("#select_number_bots", Select).value
        bot_level = self.query_one("#select_level_bots", Select).value
        starting_money = self.query_one("#starting_money", Select).value
        total_plots = self.query_one("#total_plots", Select).value


        if players is not Select.BLANK and bots is not Select.BLANK and bot_level is not Select.BLANK and starting_money is not Select.BLANK and total_plots is not Select.BLANK:
            self.game.start_game(self, cast(int, players), cast(int, bots), GameConfig(cast(int, bot_level), cast(int, starting_money), cast(int, total_plots)))
        