from concurrent.futures import Future
import threading

from textual import work
from textual.app import App
from textual.screen import Screen
from textual.widgets import Header, Footer, Static, Button, Select, Input
from textual.containers import Vertical, Horizontal, VerticalScroll, Center, Grid

from typing import cast

from enum import Enum, auto
from game import Game, GameConfig

from ui.ui_tasks import UITask, AskCompanyNames, ShowTurn

from ui.ascii_art import GAME_TITLE, PLAY_TITLE
from ui.theme import MARKET_DARK
from engine.actions import CompanyNames
from engine.plots import Plot
from engine.companies import CompanyType
from ui.turn_draft import TurnDraft

class GameAborted(Exception):
    """Raised inside the game thread to stop the game: the app is closing or
    the player went back before the game started."""


class Menu(Enum):
    MAIN = auto()
    SELECT_GAME = auto()
    CREATE_GAME = auto()


class MainMenu(Screen):
    def compose(self):
        yield Header()
        with Vertical(id="main_menu"):
            # Each Center centers its own content horizontally
            with Center():
                yield Static(GAME_TITLE, id="game_title", classes="big_title", markup=False)
            with Center():
                yield Static("Build your empire. Conquer the market.", id="tagline")
            with Center():
                with Horizontal(id="main_menu_buttons"):
                    yield Button("Play", id="play", variant="primary")
                    yield Button("Exit", id="exit")

        yield Footer()

class SelectGameMenu(Screen):
    def compose(self):
        yield Header()
        with Vertical(id="select_game_menu"):
            with Center():
                yield Static(PLAY_TITLE, id="play_title", classes="big_title", markup=False)
            with Center():
                with Vertical(id="select_game_buttons"):
                    yield Button("New Game", id="new_game", variant="primary")
                    yield Button("Back", id="back")

        yield Footer()

class CreateGameMenu(Screen):
    def compose(self):
        yield Header()
        # VerticalScroll so the form can still be reached in a small terminal
        with VerticalScroll(id="create_game_menu", classes="form_screen"):
            with Vertical(id="create_game_form", classes="form_card") as form:
                form.border_title = "New game"

                # Two columns: field name on the left, field on the right
                with Grid(id="create_game_fields", classes="form_fields"):
                    yield Static("Players", classes="field_label")
                    yield Select([(str(n), n) for n in range(1, 11)], prompt="Choose", id="select_number_players")

                    yield Static("Bots", classes="field_label")
                    yield Select([(str(n), n) for n in range(1, 11)], value=5, id="select_number_bots")

                    yield Static("Bot level", classes="field_label")
                    yield Select([(str(n), n) for n in range(1, 6)], value=3, id="select_level_bots")

                    yield Static("Starting money", classes="field_label")
                    yield Input(value="300000", type="integer", id="starting_money")

                    yield Static("Total plots", classes="field_label")
                    yield Input(value="30", type="integer", id="total_plots")

                with Horizontal(id="create_game_buttons", classes="form_buttons"):
                    yield Button("Back", id="back")
                    yield Button("Create Game", id="create_game", variant="primary")

        yield Footer()

class ChoosePlayerNames(Screen[list[str] | None]):
    """Asks for the company names. Dismisses with the list of names,
    or with None if the player goes back to the game configuration."""

    def __init__(self, player_amount: int):
        super().__init__()
        self.player_amount = player_amount

    def compose(self):
        yield Header()
        with VerticalScroll(id="choose_names_menu", classes="form_screen"):
            with Vertical(id="choose_names_form", classes="form_card") as form:
                form.border_title = "Company names"

                yield Static("Choose a name for each player's company.", classes="form_hint")

                with Grid(id="choose_names_fields", classes="form_fields"):
                    for player in range(self.player_amount):
                        yield Static(f"Company {player + 1}", classes="field_label")
                        yield Input(placeholder="Name", classes="company_name")

                with Horizontal(id="choose_names_buttons", classes="form_buttons"):
                    yield Button("Back", id="back_to_config")
                    yield Button("Start Game", id="confirm_names", variant="primary")

        yield Footer()

    def on_button_pressed(self, event: Button.Pressed):
        # Stop the event so it doesn't reach the App's handler: its "back"
        # would pop this screen without telling the waiting game thread.
        event.stop()
        match event.button.id:
            case "confirm_names":
                names = [i.value.strip() for i in self.query(".company_name").results(Input)]
                if all(names):
                    self.dismiss(names)
                else:
                    self.notify("Every company needs a name.", severity="error")
            case "back_to_config":
                self.dismiss(None)  # no names: the game is cancelled


def format_money(amount: int) -> str:
    """300000 -> "300 000 €" """
    return f"{amount:,} €".replace(",", " ")


class TurnScreen(Screen):
    """Main menu of a company's turn. Dismisses when the turn ends."""

    def __init__(self, game:Game):
        super().__init__()
        self.game = game

    @property
    def game_app(self) -> "MarketConqueror":
        """self.app with its real type, so the editor knows about turn_draft etc.
        (self.app itself is read-only: it can't be reassigned)."""
        return cast("MarketConqueror", self.app)

    def compose(self):
        draft = self.game_app.turn_draft
        company = draft.company  # the working copy, with this turn's changes
        yield Header()
        with VerticalScroll(id="turn_menu", classes="form_screen"):
            with Vertical(id="turn_card", classes="form_card") as card:
                card.border_title = f"Turn {self.game.total_turns + 1}"

                yield Static(company.name, id="turn_company")
                kind = "Player" if company.type == CompanyType.PLAYER else "Bot"
                yield Static(f"{kind} company", classes="form_hint")

                # Small boxes with the company's numbers
                # 2x2 grid: every box gets exactly the same size
                with Grid(id="turn_stats"):
                    yield from self._stat("Money:", format_money(company.money))
                    yield from self._stat("Company value:", format_money(company.calculate_value()))
                    yield from self._stat("Plots:", str(len(company.plots)))
                    yield from self._stat("Actions left:", str(draft.actions_left))

                # 2x2 grid of actions
                with Grid(id="turn_actions"):
                    yield Button("Plots/buildings", id="plots")
                    yield Button("Inventory", id="inventory")
                    yield Button("Invest", id="invest")
                    yield Button("End turn", id="end_turn", variant="primary")

        yield Footer()

    def _stat(self, label: str, value: str):
        with Vertical(classes="stat"):
            yield Static(label, classes="stat_label")
            yield Static(value, classes="stat_value")

    def on_screen_resume(self):
        # Runs every time this screen is shown again (e.g. coming back from
        # the plots screen): rebuild it so money, actions... are up to date.
        self.refresh(recompose=True)

    def on_button_pressed(self, event: Button.Pressed):
        match event.button.id:
            case "plots":
                self.app.push_screen(PlotsScreen(self.game))
            case "end_turn":
                event.stop()
                # Hand this turn's actions to the game thread, which continues
                # with the next turn. (Game doesn't apply them yet.)
                self.dismiss(self.game_app.turn_draft.actions)

class PlotButton(Button):
    """A Buy/Sell/Cancel button that remembers its plot and what it does."""

    def __init__(self, label: str, plot: Plot, action: str, **kwargs):
        super().__init__(label, **kwargs)
        self.plot = plot
        self.action_name = action  # "buy", "sell" or "cancel"


class PlotsScreen(Screen):
    def __init__(self, game:Game):
        super().__init__()
        self.game = game

    @property
    def game_app(self) -> "MarketConqueror":
        """self.app with its real type, so the editor knows about turn_draft etc.
        (self.app itself is read-only: it can't be reassigned)."""
        return cast("MarketConqueror", self.app)

    def compose(self):
        draft = self.game_app.turn_draft
        owned = draft.company.plots   # includes pending purchases
        for_sale = draft.for_sale     # without pending purchases
        sold = draft.sold             # pending sales

        yield Header()
        yield Static(f"Money:  [b $accent]{format_money(draft.company.money)}[/]", id="plots_money")

        with Horizontal(id="plots_columns"):
            with VerticalScroll(classes="plots_column") as column:
                column.border_title = f"Your plots ({len(owned)})"
                if not owned:
                    yield Static("You don't own any plots yet.", classes="plots_empty")
                for plot in owned:
                    kind = "pending_buy" if draft.is_pending_buy(plot) else "owned"
                    yield from self._show_plot(plot, kind)

            with VerticalScroll(classes="plots_column") as column:
                column.border_title = f"For sale ({len(for_sale)})"
                # Pending sales first, so they're easy to find and cancel
                for plot in sold:
                    yield from self._show_plot(plot, "pending_sale")
                if not for_sale and not sold:
                    yield Static("There are no plots for sale.", classes="plots_empty")
                for plot in for_sale:
                    yield from self._show_plot(plot, "for_sale")

        with Horizontal(id="plots_bar"):
            yield Static(f"Actions left:  [b $accent]{draft.actions_left}[/]", id="plots_actions_left")
            yield Button("Back", id="back")
        yield Footer()

    def _show_plot(self, plot:Plot, kind:str):
        """kind: "owned", "for_sale", "pending_buy" or "pending_sale".
        It's also a CSS class, so each kind gets its own color."""
        with Vertical(classes=f"plot_card {kind}"):
            with Horizontal(classes="plot_header"):
                yield Static(plot.name, classes="plot_name")
                label = "Value" if kind == "owned" else "Price"
                yield Static(f"{label} {format_money(plot.price)}", classes="plot_price")

            meta = f"Size {plot.size}"
            if kind == "pending_buy":
                meta += "  ·  [b $warning]Pending purchase[/]"
            elif kind == "pending_sale":
                meta += "  ·  [b $warning]Pending sale[/]"
            yield Static(meta, classes="plot_meta")

            if plot.resources:
                resources = "  ·  ".join(
                    f"{r.resource_type.resource.name} ×{r.amount}" for r in plot.resources
                )
            else:
                resources = "No resources"

            # Last row: resources on the left, Buy/Sell/Cancel on the right.
            # A class instead of an id: ids must be unique and there's one
            # button per plot. The button keeps its own plot (PlotButton).
            with Horizontal(classes="plot_footer"):
                yield Static(resources, classes="plot_resources")
                if kind in ("pending_buy", "pending_sale"):
                    yield PlotButton("Cancel", plot, "cancel", classes="plot_action cancel_plot", variant="warning", compact=True)
                elif kind == "owned":
                    yield PlotButton("Sell", plot, "sell", classes="plot_action sell_plot", variant="error", compact=True)
                else:
                    yield PlotButton("Buy", plot, "buy", classes="plot_action buy_plot", variant="success", compact=True)

    async def reload(self):
        """Rebuild the whole screen with the current data, keeping the
        scroll position of both columns."""
        scrolls = [column.scroll_y for column in self.query(".plots_column")]
        await self.recompose()  # runs compose() again
        for column, y in zip(self.query(".plots_column"), scrolls):
            column.scroll_to(y=y, animate=False)

    async def on_button_pressed(self, event: Button.Pressed):
        if not isinstance(event.button, PlotButton):
            return
        event.stop()
        draft = self.game_app.turn_draft
        plot = event.button.plot  # the plot of the button that was pressed

        match event.button.action_name:
            case "buy":
                if not draft.buy(plot):
                    self.notify("You don't have enough money.", severity="error")
                    return
            case "sell":
                draft.sell(plot)
            case "cancel":
                draft.cancel(plot)

        await self.reload()

class MarketConqueror(App):
    # Path relative to this file (src/ui/textual_ui.py)
    CSS_PATH = "../styles/styles.css"

    # Installed screens are created once and kept alive when popped,
    # so the values chosen in them are still there when coming back.
    SCREENS = {"create_game": CreateGameMenu}

    def __init__(self):
        super().__init__()
        # Created here (not in on_mount) so on_unmount can always use them,
        # even if the app fails before mounting (e.g. a CSS error).
        self._shutting_down = threading.Event()
        self._pending: Future | None = None
        # Working copy of the company whose turn it is (see ui/turn_draft.py)
        self.turn_draft: TurnDraft

    def on_mount(self):
        self.register_theme(MARKET_DARK)
        self.theme = "market-dark"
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

        # Select.is_blank() is the way to check "nothing chosen"
        # (comparing with Select.BLANK doesn't work in Textual 8).
        selects = {
            "Players": screen.query_one("#select_number_players", Select),
            "Bots": screen.query_one("#select_number_bots", Select),
            "Bot level": screen.query_one("#select_level_bots", Select),
        }
        inputs = {
            "Starting money": screen.query_one("#starting_money", Input),
            "Total plots": screen.query_one("#total_plots", Input),
        }

        missing = [name for name, select in selects.items() if select.is_blank()]
        missing += [name for name, field in inputs.items() if not field.value.strip()]
        if missing:
            self.notify(f"Please complete: {', '.join(missing)}.", severity="error")
            return

        # An integer Input still lets you type just "-", so check the numbers
        numbers: dict[str, int] = {}
        for name, field in inputs.items():
            try:
                numbers[name] = int(field.value)
            except ValueError:
                numbers[name] = 0
            if numbers[name] <= 0:
                self.notify(f"{name} must be a number greater than 0.", severity="error")
                return

        config = GameConfig(
            cast(int, selects["Bot level"].value),
            numbers["Starting money"],
            numbers["Total plots"],
        )
        self._run_game(cast(int, selects["Players"].value), cast(int, selects["Bots"].value), config)

    @work(thread=True, exclusive=True)
    def _run_game(self, players: int, bots: int, config: GameConfig):
        # Runs in a separate thread, so the Game can block waiting for the UI
        # without freezing Textual's event loop.
        try:
            self.game.start_game(self, players, bots, config)
        except GameAborted:
            pass  # app closing or player went back: just let the thread end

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
        if names is None:
            # The player pressed Back: cancel this game. The thread ends and
            # the configuration screen is shown again.
            raise GameAborted()
        return [CompanyNames(names)]

    def _show_turn(self, task: ShowTurn):
        # A fresh copy every turn: nothing from the previous turn is left over,
        # and the real company in Game isn't changed while the player plays.
        company = self.game.companies[self.game.turn]
        self.turn_draft = TurnDraft(company, self.game.available_plots)
        # Returns the list of actions done this turn (see TurnScreen)
        return self._wait_for_screen(TurnScreen(self.game))