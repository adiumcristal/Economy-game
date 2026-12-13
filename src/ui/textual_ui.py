from concurrent.futures import Future
import threading

from textual import work
from textual.app import App
from textual.screen import Screen
from textual.widgets import Header, Footer, Static, Button, Select, Input
from textual.containers import Vertical, Horizontal

from typing import cast

from enum import Enum, auto
from game import Game, GameConfig

from ui.ui_tasks import UITask, AskCompanyNames, ShowTurn
from engine.actions import CompanyNames

class GameAborted(Exception):
    """Raised inside the game thread when the app is closing."""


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

class ChoosePlayerNames(Screen[list[str]]):
    def __init__(self, player_amount: int):
        super().__init__()
        self.player_amount = player_amount

    def compose(self):
        yield Header()

        yield Static("Introduce the name for the companies")

        for player in range(self.player_amount):
            yield Input(placeholder=f"Company {player + 1} name", classes="company_name")

        yield Button("Confirm", id="confirm_names")
        yield Footer()

    def on_button_pressed(self, event: Button.Pressed):
        if event.button.id == "confirm_names":
            event.stop()  # don't let it bubble up to the App's handler
            names = [i.value.strip() for i in self.query(".company_name").results(Input)]
            if all(names):
                self.dismiss(names)


class TurnScreen(Screen):
    def compose(self):
        yield Static("Showing turn")

class MarketConqueror(App):
    # Installed screens are created once and kept alive when popped,
    # so the values chosen in them are still there when coming back.
    SCREENS = {"create_game": CreateGameMenu}

    def on_mount(self):
        self._shutting_down = threading.Event()
        self._pending: Future | None = None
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
        # App.query_one only searches the default screen; the widgets live
        # in the screen currently shown (CreateGameMenu), so query that one.
        screen = self.screen
        players = screen.query_one("#select_number_players", Select).value
        bots = screen.query_one("#select_number_bots", Select).value
        bot_level = screen.query_one("#select_level_bots", Select).value
        starting_money = screen.query_one("#starting_money", Input).value
        total_plots = screen.query_one("#total_plots", Input).value

        if players is not Select.BLANK and bots is not Select.BLANK and bot_level is not Select.BLANK and starting_money and total_plots:
            config = GameConfig(cast(int, bot_level), int(starting_money), int(total_plots))
            self._run_game(cast(int, players), cast(int, bots), config)

    @work(thread=True, exclusive=True)
    def _run_game(self, players: int, bots: int, config: GameConfig):
        # Runs in a separate thread, so the Game can block waiting for the UI
        # without freezing Textual's event loop.
        try:
            self.game.start_game(self, players, bots, config)
        except GameAborted:
            pass  # the app is closing: just let the thread end

    def on_unmount(self):
        # The game thread may be blocked waiting for a screen that will never
        # be dismissed. Wake it up so it can end, otherwise Python waits for it
        # forever and the process never exits.
        self._shutting_down.set()
        if self._pending is not None and not self._pending.done():
            self._pending.set_exception(GameAborted())

    def _wait_for_screen(self, screen: Screen):
        """Show a screen from the game thread and wait until it calls dismiss()."""
        if self._shutting_down.is_set():
            raise GameAborted()

        future: Future = Future()

        def on_dismiss(result):
            if not future.done():
                future.set_result(result)

        self._pending = future
        try:
            self.call_from_thread(self.push_screen, screen, on_dismiss)
        except RuntimeError:  # the app stopped running in the meantime
            raise GameAborted()
        if self._shutting_down.is_set() and not future.done():
            raise GameAborted()  # on_unmount ran before _pending was set
        try:
            return future.result()  # blocks the game thread, not the UI
        finally:
            self._pending = None

    def do_task(self, task: UITask):
        if self._shutting_down.is_set():
            raise GameAborted()
        if isinstance(task, AskCompanyNames):
            return self._ask_company_names(task)
        if isinstance(task, ShowTurn):
            return self._show_turn(task)
        raise ValueError(f"Unknown UI task: {task!r}")

    def _ask_company_names(self, task: AskCompanyNames):
        names = self._wait_for_screen(ChoosePlayerNames(task.player_amount))
        return [CompanyNames(names)]

    def _show_turn(self, task: ShowTurn):
        return self._wait_for_screen(TurnScreen())