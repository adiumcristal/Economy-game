from concurrent.futures import Future
import threading

from textual import work
from textual.app import App, ComposeResult
from textual.screen import Screen, ModalScreen
from textual.message import Message
from textual.widget import Widget
from textual.reactive import reactive
from textual import events
from textual.widgets import Header, Footer, Static, Button, Select, Input, TabbedContent, TabPane, Checkbox, ProgressBar
from textual.containers import Vertical, Horizontal, VerticalScroll, HorizontalScroll, Center, Grid

from typing import cast

from enum import Enum, auto
from game import Game, GameConfig, PRESETS, DEFAULT_PRESET, CHEAP_FACTORS

from ui.ui_tasks import UITask, AskCompanyNames, ShowTurn, ShowMessage, ShowVictory

from ui.ascii_art import GAME_TITLE, PLAY_TITLE
from ui.theme import MARKET_DARK
from engine.actions import CompanyNames
from engine.plots import Plot, plots_manpower
from engine.companies import CompanyType
from engine.buildings import Building, BuildingType, BuildingCategory, BUILDINGS, MAX_LEVEL, GoodsList, ToolsList, REQUIRED
from engine import magnificent, technology
from engine.actions import BuildBuilding, BuyGood, SellGood
from engine.companies import Company
from engine.control import TAKEOVER_PREMIUM
from engine.goods import GameGoodType, GoodType
from ui.turn_draft import TurnDraft
from ui.tech_tree import TechTree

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
                    yield Button("Load Game", id="load_game")
                    yield Button("Back", id="back")

        yield Footer()

class SaveButton(Button):
    """Load or Delete button of a saved game."""

    def __init__(self, label: str, path, kind: str, **kwargs):
        super().__init__(label, **kwargs)
        self.path = path
        # "load" or "delete" (not "action": Button already uses that name)
        self.kind = kind


class LoadGameMenu(Screen):
    """Saved games (newest first): load one or delete it."""

    def compose(self):
        yield Header()
        with Horizontal(id="history_columns"):
            with VerticalScroll(classes="plots_column") as column:
                column.border_title = "Saved games"
                yield LiveSection(self._saves)
        with Horizontal(id="plots_bar"):
            yield Static("Games are saved by themselves at the start of each of your turns (autosave).",
                         id="bar_status")
            yield Button("Back", id="back")
        yield Footer()

    def _saves(self):
        from engine import save
        saves = save.list_saves()
        if not saves:
            yield Static("No saved games yet.", classes="plots_empty")
        for path, info in saves:
            name = "Autosave" if path.stem == save.AUTOSAVE else path.stem
            with Vertical(classes="plot_card owned"):
                with Horizontal(classes="plot_header"):
                    yield Static(name, classes="plot_name")
                    yield Static(info["date"], classes="plot_price")
                with Horizontal(classes="plot_footer"):
                    yield Static(f"Round {info['round']} / {info['max_rounds']}  ·  "
                                 f"{', '.join(info['players']) or 'no players'}  ·  "
                                 f"{info['companies']} companies", classes="plot_resources")
                    yield SaveButton("Load", path, "load", variant="primary", compact=True,
                                     classes="plot_action build_plot")
                    yield SaveButton("Delete", path, "delete", variant="error", compact=True,
                                     classes="plot_action sell_plot")

    async def on_button_pressed(self, event: Button.Pressed):
        if not isinstance(event.button, SaveButton):
            return
        event.stop()
        from engine import save
        if event.button.kind == "delete":
            save.delete(event.button.path)
            await reload_sections(self)
        else:
            cast("MarketConqueror", self.app).load_game(event.button.path)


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

                    # Length preset: fills the rounds and the victory
                    # conditions below (they can still be changed by hand)
                    preset = PRESETS[DEFAULT_PRESET]
                    yield Static("Game length", classes="field_label")
                    yield Select([(f"{n} rounds", n) for n in sorted(PRESETS)], value=DEFAULT_PRESET,
                                 allow_blank=False, id="select_preset")

                    yield Static("Rounds", classes="field_label")
                    yield Input(value=str(DEFAULT_PRESET), type="integer", id="max_rounds")

                    yield Static("Wealth to win", classes="field_label")
                    yield Input(value=str(preset["wealth_target"]), type="integer", id="wealth_target",
                                tooltip="Heritage that wins the game. 0 = no victory by wealth")

                    yield Static("Invest % to win", classes="field_label")
                    yield Input(value=str(GameConfig.investment_percent), type="integer", id="investment_percent",
                                tooltip="Percent of every company to own to win. 0 = no victory by investment")

                    yield Static("Rounds keeping it", classes="field_label")
                    yield Input(value=str(preset["investment_rounds"]), type="integer", id="investment_rounds",
                                tooltip="Rounds in a row you must keep that percent of everyone to win")

                    yield Static("Magnificent to win", classes="field_label")
                    yield Input(value=str(preset["magnificent_target"]), type="integer", id="magnificent_target",
                                tooltip="Finished magnificent buildings needed to win. 0 = no victory by magnificent")

                    yield Static("Technology victory", classes="field_label")
                    yield Checkbox(f"Researching {technology.FINAL_TECH} wins the game", value=True,
                                   id="tech_victory")

                    yield Static("Technology cost", classes="field_label")
                    yield Input(value=str(preset["tech_cost_factor"]), type="number", id="tech_cost_factor",
                                tooltip="What technologies cost: 1 = normal, 0.5 = half (for shorter games)")

                    yield Static("Cheaper buildings", classes="field_label")
                    yield Checkbox(f"Buildings cost {round(CHEAP_FACTORS['normal'] * 100)}%, magnificent "
                                   f"{round(CHEAP_FACTORS['magnificent'] * 100)}% (for short games)",
                                   value=preset["cheaper_buildings"], id="cheaper_buildings")

                # Magnificent buildings in the game: all of them by default
                yield Static("Magnificent buildings", classes="detail_title")
                yield Static("They appear one by one during the game, the cheapest first.", classes="form_hint")
                with Grid(id="magnificent_choice"):
                    for building_type in magnificent.MAGNIFICENT_TYPES:
                        effects = "; ".join(magnificent.EFFECTS[building_type].describe())
                        yield Checkbox(building_type.name, value=True, classes="magnificent_choice",
                                       tooltip=effects)

                # Options to test the game. Off by default
                yield Static("Debugging", classes="detail_title")
                yield Checkbox("Control bots manually (you play their turns)", id="debug_control_bots")
                yield Checkbox("See other companies' inventories", id="debug_show_inventories")
                with Grid(id="debug_fields", classes="form_fields"):
                    yield Static("Player money", classes="field_label")
                    yield Input(placeholder="Same as starting money", type="integer", id="debug_player_money",
                                tooltip="Starting money of the players only (bots keep the normal one). "
                                        "Empty or 0 = the normal starting money")

                with Horizontal(id="create_game_buttons", classes="form_buttons"):
                    yield Button("Back", id="back")
                    yield Button("Create Game", id="create_game", variant="primary")

        yield Footer()

    def on_select_changed(self, event: Select.Changed):
        """A length preset fills the rounds and its victory conditions."""
        if event.select.id != "select_preset" or event.select.is_blank():
            return
        rounds = cast(int, event.value)
        self.query_one("#max_rounds", Input).value = str(rounds)
        for field, value in PRESETS[rounds].items():
            widget = self.query_one(f"#{field}")
            if isinstance(widget, Checkbox):
                widget.value = bool(value)
            else:
                cast(Input, widget).value = str(value)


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


def format_features(plot) -> str:
    """"River · Forest" (empty if the plot has no features)."""
    return "  ·  ".join(f.name for f in plot.features)


def format_feature_boosts(plot) -> list[str]:
    """One line per feature: "River: Crops +50%, Farm +50%"."""
    lines = []
    for feature in plot.features:
        boosts = ", ".join(f"{member.building.name} +{round(bonus * 100)}%"
                           for member, bonus in feature.boosts.items())
        lines.append(f"[b]{feature.name}[/]: {boosts}")
    return lines


def format_boost(plot, building_type) -> str:
    """" (+75% here)" in green if the plot boosts this building, else ""."""
    boost = plot.boost_for(building_type)
    return f"  [$success](+{round(boost * 100)}% here)[/]" if boost else ""


def money_line(draft) -> str:
    """Top line of the game screens: money and, in yellow, the income
    expected at the end of the turn (autosell buildings + dividends)."""
    return (f"Money:  [b $accent]{format_money(draft.company.money)}[/]"
            f"      Expected income:  [b $warning]+{format_money(draft.expected_income())}[/]")


def format_money(amount: int) -> str:
    """300000 -> "300 000 €" """
    return f"{amount:,} €".replace(",", " ")


class LiveSection(Vertical):
    """A block whose content can be rebuilt on its own (recompose) without
    touching what's around it. Screens put their changing parts (lists,
    money...) in these and reload only them: the scrolling columns that
    hold them stay the same widgets, so they keep their scroll position
    (rebuilding the whole screen made them jump to the top for a moment)."""

    DEFAULT_CSS = "LiveSection { height: auto; }"

    def __init__(self, builder, **kwargs):
        super().__init__(**kwargs)
        self.builder = builder  # a function that yields the widgets

    def compose(self):
        yield from self.builder()


async def reload_sections(screen: Screen) -> None:
    """Rebuild every LiveSection of a screen."""
    for section in list(screen.query(LiveSection)):
        await section.recompose()


class GameBackground(Screen):
    """Empty screen under all the game's screens (names, turns...). Between
    two turns, the old turn screen closes before the game thread opens the
    next one; without this, the screen below (the game configuration) would
    flash for a moment. With it, only this empty background shows."""

    def compose(self):
        yield Header()
        yield Footer()


def research_summary(draft) -> str:
    """"Metallurgy 12/120 · +6/turn" or, in red, that nothing is researched."""
    points = draft.research_points()
    tech = draft.research
    if tech is None:
        if not technology.available(draft.original.researched):
            return "Everything researched"
        return f"[$error]Nothing! {points} points lost[/]"
    progress = draft.tech_progress(tech) + draft.original.research_bank
    return f"{tech.name} {min(progress, tech.cost)}/{tech.cost}  [$text-muted]+{points}/turn[/]"


def loan_step(total: int) -> int:
    """Loans are chosen in steps: about 1/100 of the total, rounded."""
    return int(max(10_000, round(total / 100, -4)))   # whole euros (round(x, -4) gives a float)


class TurnScreen(Screen):
    """Main menu of a company's turn. Dismisses when the turn ends."""

    def __init__(self, game:Game):
        super().__init__()
        self.game = game
        # End turn was pressed once without researching anything (warned)
        self._warned_research = False

    def _wasting_research(self) -> bool:
        """Nothing is being researched, though something could be."""
        draft = self.game_app.turn_draft
        return draft.research is None and bool(technology.available(draft.original.researched))

    def on_mount(self):
        if self._wasting_research():
            self.notify(f"You aren't researching anything: this turn's "
                        f"{self.game_app.turn_draft.research_points()} technology points will be lost. "
                        f"Choose one in Technologies.", title="Technologies", severity="warning", timeout=8)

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
                card.border_title = f"Round {self.game.round}"

                # How much of the game is left
                max_rounds = self.game.game_config.max_rounds
                with Horizontal(id="rounds_bar"):
                    yield Static(f"Round [b]{self.game.round}[/] / {max_rounds}", id="rounds_text")
                    bar = ProgressBar(total=max_rounds, show_eta=False, show_percentage=False, id="rounds_progress")
                    bar.progress = self.game.round - 1
                    yield bar
                    left = self.game.rounds_left
                    yield Static(f"[b $accent]{left}[/] rounds left" if left else "[b $warning]Last round![/]",
                                 id="rounds_left")

                yield Static(company.name, id="turn_company")
                kind = "Player" if company.type == CompanyType.PLAYER else "Bot"
                yield Static(f"{kind} company", classes="form_hint")

                # Small boxes with the company's numbers
                # 2x2 grid: every box gets exactly the same size
                with Grid(id="turn_stats"):
                    yield from self._stat("Money:", format_money(company.money))
                    yield from self._stat("Expected income:", f"[$warning]+{format_money(draft.expected_income())}[/]")
                    yield from self._stat("Plots:", str(len(company.plots)))
                    yield from self._stat("Manpower left:", f"{draft.manpower_left} / {company.manpower_per_turn}")
                    # Total heritage at the start of the turn (victory by heritage)
                    heritage = self.game.heritage(draft.original)["total"]
                    target = self.game.game_config.wealth_target
                    if target:
                        # Progress towards the victory by wealth
                        percent = self.game.wealth_progress(heritage)
                        yield from self._stat("Heritage (wealth victory):",
                                              f"{format_money(heritage)}  [$text-muted]{percent}% of {format_money(target)}[/]")
                    else:
                        yield from self._stat("Heritage:", format_money(heritage))
                    yield from self._stat("Technology:", research_summary(draft))
                    # Income - spending of the last turn (sales, dividends, upkeep,
                    # purchases...): how the company is doing at a glance
                    profit = draft.original.last_profit
                    if profit is not None:
                        color = "$success" if profit >= 0 else "$error"
                        yield from self._stat("Profit in your last turn:",
                                              f"[{color}]{'+' if profit >= 0 else ''}{format_money(profit)}[/]")

                # Hire workers: extra manpower for this turn only
                with Vertical(id="hire_box"):
                    hired = f"  ·  [b $accent]{draft.hired}[/] hired this turn" if draft.hired else ""
                    yield Static(f"Hire workers (this turn only, each one dearer){hired}", classes="stat_label")
                    yield TradeRow(None, "hire", 0, maximum=max(1, company.manpower_per_turn * 2),
                                   total_fn=lambda n: draft.hire_cost(n), label="Hire")

                # Bank: borrow and pay back (see engine/finance.py)
                with Vertical(id="bank_box"):
                    from engine import finance
                    debt = draft.debt
                    yield Static(f"Bank: debt [b $warning]{format_money(debt)}[/] at "
                                 f"{finance.LOAN_RATE * 100:.1f}% per round  ·  your money earns "
                                 f"{finance.CASH_RATE * 100:.1f}%", classes="stat_label")
                    limit = draft.loan_limit()
                    if limit > 0:
                        step = loan_step(limit)
                        yield TradeRow(None, "borrow", 0, maximum=max(1, limit // step),
                                       total_fn=lambda n, s=step: n * s, label="Borrow")
                    if debt > 0:
                        step = loan_step(debt)
                        yield TradeRow(None, "repay", 0, maximum=max(1, debt // step),
                                       total_fn=lambda n, s=step: n * s, label="Repay")

                # Grid of actions (2 columns); End turn takes a whole row
                with Grid(id="turn_actions"):
                    yield Button("Plots/buildings", id="plots")
                    yield Button("Inventory", id="inventory")
                    yield Button("Other companies", id="companies")
                    yield Button("History", id="history")
                    yield Button("Victories", id="victories")
                    # Red while nothing is being researched (points are lost);
                    # else it says what's being researched
                    research = draft.research
                    if research:
                        left = max(0, research.cost - draft.tech_progress(research) - draft.original.research_bank)
                        turns = max(1, -(-left // max(1, draft.research_points())))
                        label = (f"Researching: {research.name}  ·  {left} points left "
                                 f"({turns} turn{'s' if turns != 1 else ''})")
                    else:
                        label = "Technologies"
                    yield Button(label,
                                 id="technologies",
                                 variant="error" if self._wasting_research() else "default")
                    yield Button("Save game", id="save_game")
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

    def on_trade_row_requested(self, message: "TradeRow.Requested"):
        """Hire workers, borrow or pay back."""
        draft = self.game_app.turn_draft
        row = message.row
        if row.mode == "hire":
            error, title = draft.hire(row.amount), "Can't hire"
        else:
            step = loan_step(draft.loan_limit() if row.mode == "borrow" else draft.debt)
            if row.mode == "borrow":
                error, title = draft.borrow(row.amount * step), "Can't borrow"
            else:
                error, title = draft.repay(min(draft.debt, row.amount * step)), "Can't pay back"
        if error:
            self.notify(error, title=title, severity="error")
            return
        self.refresh(recompose=True)

    def on_button_pressed(self, event: Button.Pressed):
        match event.button.id:
            case "plots":
                self.app.push_screen(PlotsScreen(self.game))
            case "inventory":
                self.app.push_screen(InventoryScreen(self.game))
            case "companies":
                self.app.push_screen(CompaniesScreen(self.game))
            case "history":
                self.app.push_screen(HistoryScreen(self.game))
            case "victories":
                self.app.push_screen(VictoriesScreen(self.game))
            case "technologies":
                self.app.push_screen(TechnologiesScreen(self.game))
            case "save_game":
                # The game as it was at the start of this turn (this turn's
                # actions aren't saved: loading starts the turn again)
                from engine import save
                name = f"{self.game_app.turn_draft.original.name} - round {self.game.round}"
                name = "".join(ch for ch in name if ch.isalnum() or ch in " -_")
                try:
                    save.write(self.game, name, self.game.snapshot)
                    self.notify(f"Saved as \"{name}\" (the start of this turn)", title="Game saved")
                except OSError as error:
                    self.notify(str(error), title="Couldn't save", severity="error")
            case "end_turn":
                event.stop()
                if self._wasting_research() and not self._warned_research:
                    self._warned_research = True
                    self.notify(f"You aren't researching anything: "
                                f"{self.game_app.turn_draft.research_points()} technology points will be lost. "
                                f"Press End turn again to end it anyway.",
                                title="Technologies", severity="warning", timeout=8)
                    return
                # Remove the notifications of this turn, so they don't pile
                # up. The ones of the next turns (e.g. bots' investments)
                # appear after this, on a clean screen
                self.app.clear_notifications()
                # Hand this turn's actions to the game thread, which applies
                # them and continues with the next turn
                self.dismiss(self.game_app.turn_draft.actions)

class PlotButton(Button):
    """A Buy/Sell/Cancel/Build button that remembers its plot and what it does."""

    def __init__(self, label: str, plot: Plot, action: str, **kwargs):
        super().__init__(label, **kwargs)
        self.plot = plot
        self.action_name = action  # "buy", "sell", "cancel" or "build"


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
        yield Header()
        yield LiveSection(lambda: [Static(money_line(self.game_app.turn_draft), id="plots_money")])

        with Horizontal(id="plots_columns"):
            with VerticalScroll(classes="plots_column") as left:
                yield LiveSection(lambda: self._owned_list(left))
            with VerticalScroll(classes="plots_column") as right:
                yield LiveSection(lambda: self._for_sale_list(right))

        with Horizontal(id="plots_bar"):
            yield LiveSection(lambda: [Static(
                f"Manpower left:  [b $accent]{self.game_app.turn_draft.manpower_left}[/]", id="bar_status")],
                classes="bar_section")
            yield Button("Back", id="back")
        yield Footer()

    # Shown as if everything done this turn were already done: plots
    # bought are yours, plots sold are back on sale

    def _owned_list(self, column):
        owned = self.game_app.turn_draft.company.plots
        column.border_title = f"Your plots ({len(owned)})"
        if not owned:
            yield Static("You don't own any plots yet.", classes="plots_empty")
        for plot in owned:
            yield from self._show_plot(plot, "owned")

    def _for_sale_list(self, column):
        draft = self.game_app.turn_draft
        for_sale = draft.sold + draft.for_sale
        column.border_title = f"For sale ({len(for_sale)})"
        if not for_sale:
            yield Static("There are no plots for sale.", classes="plots_empty")
        for plot in for_sale:
            yield from self._show_plot(plot, "for_sale")

    def _show_plot(self, plot:Plot, kind:str):
        """kind: "owned" or "for_sale".
        It's also a CSS class, so each kind gets its own color."""
        with Vertical(classes=f"plot_card {kind}"):
            with Horizontal(classes="plot_header"):
                yield Static(plot.name, classes="plot_name")
                if kind == "owned":
                    yield Static(f"Value {format_money(plot.price)}", classes="plot_price")
                else:
                    # Dearer the more plots you have
                    yield Static(f"Price {format_money(self.game_app.turn_draft.plot_cost(plot))}",
                                 classes="plot_price")

            draft = self.game_app.turn_draft
            if kind == "owned":
                yield Static(f"Space {draft.used_space(plot)} / {draft.plot_size(plot)} used  ·  "
                             f"Workers: {plot.manpower} manpower", classes="plot_meta")
            else:
                # What it would really add (each extra plot adds less)
                mine = [p for p in draft.company.plots if p is not plot]
                extra = plots_manpower(mine + [plot]) - plots_manpower(mine)
                yield Static(f"Size {plot.size}  ·  Manpower [b]+{extra}[/] per turn for you "
                             f"({plot.manpower} on its own)", classes="plot_meta")
            if plot.features:
                yield Static(f"[$success]{format_features(plot)}[/]", classes="plot_features")

            def left(r):  # units left, counting what you mined this turn
                return draft.resource_left(r) if kind == "owned" else r.amount
            with_left = [r for r in plot.resources if left(r) > 0]
            if with_left:
                # Goods not unlocked yet can't be mined (technologies)
                resources = "  ·  ".join(
                    f"{r.resource_type.resource.name} ×{left(r)}"
                    + ("" if draft.company.has_good(r.resource_type.resource.good) else " [$text-muted](locked)[/]")
                    for r in with_left)
            else:
                resources = "No resources"

            # Last row: resources on the left, Buy/Sell/Cancel on the right.
            # A class instead of an id: ids must be unique and there's one
            # button per plot. The button keeps its own plot (PlotButton).
            with Horizontal(classes="plot_footer"):
                yield Static(resources, classes="plot_resources")
                yield PlotButton("Info", plot, "info", classes="plot_action info_plot", compact=True)
                if kind == "owned":
                    yield PlotButton("Build", plot, "build", classes="plot_action build_plot", variant="primary", compact=True)
                    yield PlotButton("Sell", plot, "sell", classes="plot_action sell_plot", variant="error", compact=True)
                else:
                    yield PlotButton("Buy", plot, "buy", classes="plot_action buy_plot", variant="success", compact=True)

            # Your plots: expand them (+1 space, more expensive each time)
            if kind == "owned":
                with Horizontal(classes="plot_footer expand_row"):
                    added = draft.pending_expansions(plot)
                    note = f"  [$success](+{added} this turn)[/]" if added else ""
                    yield Static(f"Expand: +1 space for [b $accent]{format_money(draft.expansion_cost(plot))}[/]{note}",
                                 classes="plot_resources")
                    if added:
                        yield PlotButton("Undo", plot, "unexpand", classes="plot_action cancel_plot", compact=True)
                    yield PlotButton("Expand", plot, "expand", classes="plot_action build_plot", compact=True)

            # Your plots: mine their resources (slider + manpower it costs)
            if kind == "owned":
                for resource in with_left:
                    yield from self._mining_row(plot, resource)

    def _mining_row(self, plot: Plot, resource):
        draft = self.game_app.turn_draft
        rtype = resource.resource_type.resource
        tools = format_tools(rtype.tools) if rtype.tools else "no tools"
        yield Static(f"Mine {rtype.name} → {rtype.good.good.name}: {rtype.manpower} manpower/unit ({tools})",
                     classes="building_line mining_title")
        locked = draft.locked_good_reason(rtype.good)
        if locked:
            yield Static(f"[$warning]{locked}[/]", classes="building_line")
            return

        def total(amount):
            cost = draft.mining_cost(resource, amount, use_tools=True)
            return "= no free tool" if cost is None else f"= {cost[0]} manpower"
        yield TradeRow(None, "mine", 0, maximum=draft.resource_left(resource), order=(plot, resource),
                       total_fn=total, label="Mine")

    async def on_trade_row_requested(self, message: "TradeRow.Requested"):
        """Mine button: asks about free helpful tools first."""
        draft = self.game_app.turn_draft
        row = message.row
        plot, resource = row.order
        amount = row.amount
        rtype = resource.resource_type.resource
        tool = draft.helpful_tool(rtype.tools)
        with_tools = draft.mining_cost(resource, amount, use_tools=True)
        without = draft.mining_cost(resource, amount, use_tools=False)

        async def do_mine(use_tools: bool):
            error = draft.mine(plot, resource, amount, use_tools)
            if error:
                self.notify(error, title=f"Can't mine {rtype.name}", severity="error")
                return
            await self.reload()

        if tool and with_tools and without and with_tools[0] < without[0]:
            free = draft.free_tools(tool)
            note = "" if free >= amount else f"Only {free} of the {amount} units will use one."
            dialog = UseToolDialog(f"Mine {rtype.name} ×{amount}", tool.good.name, free,
                                   with_tools[0], without[0], note)

            def answered(choice):
                if choice is not None:
                    self.call_later(do_mine, choice == "use")

            self.app.push_screen(dialog, answered)
            return
        await do_mine(True)

    async def on_screen_resume(self):
        # Coming back from the buildings screen: show up-to-date data
        await self.reload()

    async def reload(self):
        """Show the current data (the columns keep their scroll)."""
        await reload_sections(self)

    async def on_button_pressed(self, event: Button.Pressed):
        if not isinstance(event.button, PlotButton):
            return
        event.stop()
        draft = self.game_app.turn_draft
        plot = event.button.plot  # the plot of the button that was pressed

        match event.button.action_name:
            case "info":
                self.app.push_screen(PlotInfoDialog(plot))
                return
            case "buy":
                if not draft.buy(plot):
                    self.notify("You don't have enough money.", severity="error")
                    return
            case "sell":
                if draft.has_magnificent(plot):
                    self.notify("A plot with a magnificent building can't be sold.", severity="error")
                    return
                if not draft.sell(plot):
                    self.notify("You must keep at least one plot.", severity="error")
                    return
            case "cancel":
                if not draft.cancel(plot):
                    self.notify("You can't cancel that: you've already spent that money.", severity="error")
                    return
            case "build":
                self.app.push_screen(BuildingsScreen(self.game, plot))
                return
            case "expand":
                error = draft.expand(plot)
                if error:
                    self.notify(error, severity="error")
                    return
            case "unexpand":
                if not draft.cancel_expansion(plot):
                    self.notify("You can't undo it: that space is already used.", severity="error")
                    return

        await self.reload()

def format_goods(goods: GoodsList) -> str:
    """[(WOOD, 4), (ROCK, 2)] -> "Wood ×4 · Rock ×2" ("—" if empty)."""
    if not goods:
        return "—"
    # :g shows 4 as "4" and 4.75 as "4.75" (per-turn rates can have decimals)
    return "  ·  ".join(f"{good.good.name} ×{amount:g}" for good, amount in goods)


def format_tools(tools: ToolsList) -> str:
    """[(DRILL, 0.5)] -> "Drill (manpower ×0.5)"; REQUIRED -> "Drill (required)"."""
    if not tools:
        return "—"
    parts = []
    for tool, multiplier in tools:
        effect = "required" if multiplier == REQUIRED else f"manpower ×{multiplier:g}"
        parts.append(f"{tool.good.name} ({effect})")
    return "  ·  ".join(parts)


def format_manpower(building_type: BuildingType) -> str:
    """Manpower needed, and with each tool: "100  ·  50 with Drill".
    Required tools don't change the manpower, so they aren't listed here."""
    text = f"[b]{building_type.manpower}[/]"
    for tool, multiplier in building_type.tools:
        if multiplier != REQUIRED:
            text += f"  ·  {building_type.manpower_with(tool)} with {tool.good.name}"
    return text


def format_materials(materials: GoodsList, company) -> str:
    """Materials with what the company has, green if enough, red if not:
    "Wood ×4 (have 6) · Rock ×4 (have 1)"."""
    if not materials:
        return "—"
    parts = []
    for good, needed in materials:
        have = company.amount_of(good)
        color = "$success" if have >= needed else "$error"
        parts.append(f"{good.good.name} ×{needed} [{color}](have {have})[/]")
    return "  ·  ".join(parts)


class BuildingButton(Button):
    """Build/Cancel button of the buildings screen. Remembers what to build
    (building_type) or which pending build to cancel (pending)."""

    def __init__(self, label: str, *, building_type: BuildingType | None = None,
                 pending: BuildBuilding | None = None, **kwargs):
        super().__init__(label, **kwargs)
        self.building_type = building_type
        self.pending = pending


class PlotInfoDialog(ModalScreen[None]):
    """Everything about a plot: what each feature does to each building,
    and its resources (what they give and what mining them takes)."""

    def __init__(self, plot: Plot):
        super().__init__()
        self.plot = plot

    def compose(self):
        plot = self.plot
        with VerticalScroll(id="plot_info", classes="dialog_box") as box:
            box.border_title = plot.name
            yield Static(f"Size [b]{plot.size}[/]  ·  Price [b $accent]{format_money(plot.price)}[/]",
                         classes="form_hint")

            yield Static("Features", classes="detail_title")
            if not plot.features:
                yield Static("This plot has no special features.", classes="plots_empty")
            for feature in plot.features:
                yield Static(f"[b $success]{feature.name}[/]  [$text-muted](adds {format_money(feature.value)} "
                             f"to the price)[/]")
                for member, bonus in feature.boosts.items():
                    building = member.building
                    base = format_goods(building.outputs)
                    boosted = format_goods(Building.output_at(building, 1, bonus))
                    yield Static(f"   {building.name}: [$success]+{round(bonus * 100)}%[/] production  "
                                 f"[$text-muted](level 1: {base} → {boosted})[/]", classes="building_line")

            # Total per building, when several features add up
            boosted_types = {m.building for f in plot.features for m in f.boosts}
            if len(plot.features) > 1 and boosted_types:
                yield Static("Total bonus on this plot", classes="detail_title")
                for building in sorted(boosted_types, key=lambda b: b.name):
                    yield Static(f"   {building.name}: [$success]+{round(plot.boost_for(building) * 100)}%[/]",
                                 classes="building_line")

            yield Static("Resources", classes="detail_title")
            if not plot.resources:
                yield Static("No resources to mine.", classes="plots_empty")
            for resource in plot.resources:
                rtype = resource.resource_type.resource
                yield Static(f"[b]{rtype.name}[/] ×{resource.amount} → gives {rtype.good.good.name} "
                             f"({format_money(rtype.good.good.base_price)} base price)")
                tools = format_tools(rtype.tools) if rtype.tools else "no tools needed"
                yield Static(f"   Mining: {rtype.manpower} manpower per unit  ·  {tools}", classes="building_line")

            with Horizontal(classes="form_buttons"):
                yield Button("Close", id="info_close", variant="primary")

    def on_button_pressed(self, event: Button.Pressed):
        event.stop()
        self.dismiss(None)

    def on_key(self, event):
        if event.key == "escape":
            self.dismiss(None)


class UseToolDialog(ModalScreen[str | None]):
    """Asks whether to use free tools for something (each tool can only be
    used once per turn). Dismisses with "use", "no" or None (cancel)."""

    def __init__(self, title: str, tool_name: str, free: int, with_tool: int, without: int,
                 note: str = ""):
        super().__init__()
        self.title_text = title
        self.tool_name = tool_name
        self.free = free
        self.with_tool = with_tool
        self.without = without
        self.note = note

    def compose(self):
        with Vertical(id="tool_dialog", classes="dialog_box") as box:
            box.border_title = self.title_text
            yield Static(f"Use {self.tool_name}? You have [b]{self.free}[/] free this turn "
                         f"(each one can be used once per turn).", classes="form_hint")
            yield Static(f"Manpower with it:     [b $success]{self.with_tool}[/]")
            yield Static(f"Manpower without it:  [b]{self.without}[/]")
            if self.note:
                yield Static(self.note, classes="dialog_note")
            with Horizontal(classes="form_buttons"):
                yield Button("Cancel", id="tool_cancel")
                yield Button("Without", id="tool_no")
                yield Button(f"Use {self.tool_name}", id="tool_use", variant="primary")

    def on_button_pressed(self, event: Button.Pressed):
        event.stop()
        self.dismiss({"tool_use": "use", "tool_no": "no"}.get(event.button.id))


class BuyMaterialsDialog(ModalScreen[bool]):
    """Asks whether to buy the missing materials to build something.
    Dismisses with True (buy and build) or False (cancel)."""

    def __init__(self, building_name: str, missing: str, cost: int, money: int,
                 plan_lines: list[str] | None = None, verb: str = "Build"):
        super().__init__()
        self.verb = verb  # "Build" or "Upgrade"
        self.plan_lines = plan_lines or []
        self.building_name = building_name
        self.missing = missing
        self.cost = cost
        self.money = money

    def compose(self):
        affordable = self.cost <= self.money
        with Vertical(id="materials_dialog", classes="dialog_box") as box:
            box.border_title = f"{self.verb} {self.building_name}"
            yield Static("You don't have all the materials.", classes="form_hint")
            yield Static(f"Missing:  [b]{self.missing}[/]")
            yield Static(f"Buying them costs  [b $accent]{format_money(self.cost)}[/]")
            # Where each part comes from (interior first: it's cheaper)
            for line in self.plan_lines:
                yield Static(f"  {line}", classes="dialog_plan")
            if affordable:
                yield Static(f"You have {format_money(self.money)}.", classes="dialog_note")
            else:
                yield Static(
                    f"[$error]You don't have enough money: you have {format_money(self.money)}, "
                    f"{format_money(self.cost - self.money)} short.[/]",
                    classes="dialog_note",
                )
            with Horizontal(classes="form_buttons"):
                yield Button("Cancel", id="dialog_cancel")
                yield Button(f"Buy and {self.verb.lower()}", id="dialog_buy", variant="primary", disabled=not affordable)

    def on_button_pressed(self, event: Button.Pressed):
        event.stop()
        self.dismiss(event.button.id == "dialog_buy")


class BuildingOptionButton(Button):
    """Buttons of a built building: active, autosell, upgrade, cancel upgrade."""

    def __init__(self, building: Building, option: str, label: str, on: bool):
        style = "option_on" if on else "option_off"
        super().__init__(label, classes=f"plot_action building_option {style}", compact=True)
        self.building = building
        self.option = option


CATEGORY_HINTS = {
    BuildingCategory.PRIMARY: "Use no inputs: they get goods from the land.",
    BuildingCategory.SECONDARY: "Use inputs and make capital goods (materials for other buildings).",
    BuildingCategory.TERTIARY: "Use inputs and make consumer goods.",
    BuildingCategory.RESEARCH: "Use inputs and make technology points (see Technologies).",
    BuildingCategory.MAGNIFICENT: ("Only one of each in the whole game. Extremely expensive: they produce a lot "
                                   "and give you boosts. They can't be upgraded and their plot can't be sold."),
}


class BuildingsScreen(Screen):
    """Buildings of one plot (left) and the buildings that can be built (right)."""

    def __init__(self, game:Game, plot:Plot):
        super().__init__()
        self.game = game
        self.plot = plot

    @property
    def game_app(self) -> "MarketConqueror":
        return cast("MarketConqueror", self.app)

    def compose(self):
        yield Header()
        # Same widget and id as in the plots screen, so the money stays in
        # exactly the same place when switching between the two screens
        yield LiveSection(lambda: [Static(money_line(self.game_app.turn_draft), id="plots_money")])

        with Horizontal(id="buildings_columns"):
            with VerticalScroll(classes="plots_column") as left:
                yield LiveSection(lambda: self._built_list(left))
            with VerticalScroll(classes="plots_column") as right:
                yield LiveSection(lambda: self._catalog_list(right))

        with Horizontal(id="plots_bar"):
            # Bottom left, where the plots screen shows the manpower left
            yield LiveSection(self._bar, classes="bar_section")
            yield Button("Back", id="back")
        yield Footer()

    def _built_list(self, column):
        draft = self.game_app.turn_draft
        plot = self.plot
        pending = draft.pending_builds(plot)
        column.border_title = f"Buildings on this plot ({len(plot.buildings) + len(pending)})"
        if plot.features:
            with Vertical(classes="plot_card features_card"):
                yield Static("Plot features", classes="plot_name")
                for line in format_feature_boosts(plot):
                    yield Static(line, classes="building_line")
        if not plot.buildings and not pending:
            yield Static("Nothing built here yet.", classes="plots_empty")
        for building in plot.buildings:
            yield from self._show_built(building)
        for action in pending:
            yield from self._show_pending(action)

    def _catalog_list(self, column):
        draft = self.game_app.turn_draft
        plot = self.plot
        # Only one building of each type per plot: hide the types
        # that are already here (built or pending)
        # Magnificent buildings that aren't in this game aren't shown
        # Buildings not unlocked yet (technologies) aren't shown
        in_game = [t for t in BUILDINGS.values() if not t.is_magnificent or magnificent.appears_in(t) is not None]
        locked = [t for t in in_game if not draft.company.can_use(t)]
        available = [t for t in in_game if draft.can_build_type(plot, t) and draft.company.can_use(t)]
        column.border_title = f"Available to build ({len(available)})"
        if not available:
            yield Static("Every type of building you know is already on this plot.", classes="plots_empty")
        free = draft.plot_size(plot) - draft.used_space(plot)
        # Grouped by category, magnificent last
        for category in BuildingCategory:
            types = [t for t in available if t.category is category]
            if not types:
                continue
            yield Static(f"{category.label} buildings", classes="detail_title category_title")
            yield Static(CATEGORY_HINTS[category], classes="form_hint")
            for building_type in types:
                yield from self._show_catalog(building_type, fits=building_type.size <= free)
        if locked:
            yield Static(f"{len(locked)} more buildings are unlocked with technologies "
                         f"(Technologies, in the turn menu).", classes="form_hint category_title")

    def _bar(self):
        draft = self.game_app.turn_draft
        plot = self.plot
        yield Static(
            f"[b $accent]{plot.name}[/]  ·  Space used:  [b $accent]{draft.used_space(plot)} / {draft.plot_size(plot)}[/]"
            f"  ·  Manpower left:  [b $accent]{draft.manpower_left}[/]",
            id="bar_status",
        )

    # ---------- Cards (they reuse the plot card styles) ----------

    def _card_header(self, title: str, right: str):
        with Horizontal(classes="plot_header"):
            yield Static(title, classes="plot_name")
            yield Static(right, classes="plot_price")

    def _show_built(self, building: Building):
        draft = self.game_app.turn_draft
        active, autosell = draft.options_of(building)
        upgrade = draft.pending_upgrade(building)
        # An upgrade done this turn with enough manpower shows the new level
        level = building.level + (1 if upgrade and not upgrade.remaining else 0)
        upgrading_left = upgrade.remaining if upgrade else building.upgrade_remaining

        if building.under_construction or upgrading_left:
            kind = "under_construction"
        elif not active:
            kind = "inactive"
        else:
            kind = "owned"
        is_magnificent = building.building_type.is_magnificent
        if is_magnificent and kind == "owned":
            kind = "magnificent"
        with Vertical(classes=f"plot_card {kind}"):
            right = building.building_type.category.label if is_magnificent else f"Level {level} / {MAX_LEVEL}"
            yield from self._card_header(building.building_type.name, right)
            meta = f"Space {Building.space_at(building.building_type, level + (1 if upgrading_left else 0))}"
            if building.under_construction:
                meta += (f"  ·  [b $warning]Under construction: {building.manpower_remaining} manpower left[/]"
                         f" (taken automatically each turn)")
            elif upgrading_left:
                meta += f"  ·  [b $warning]Upgrading to level {level + 1}: {upgrading_left} manpower left[/]"
            elif not active:
                meta += "  ·  [b $text-muted]Inactive[/]"
            yield Static(meta, classes="plot_meta")
            yield Static(f"Inputs:   {format_goods(Building.inputs_at(building.building_type, level))}", classes="building_line")
            boost = self.game_app.turn_draft.boost(self.plot, building.building_type)
            if building.building_type.research:
                yield Static(f"Research: [b $accent]+{Building.research_at(building.building_type, level, boost):g}[/] "
                             f"technology points per turn", classes="building_line")
            else:
                yield Static(f"Outputs:  {format_goods(Building.output_at(building.building_type, level, boost))}"
                             f"{format_boost(self.plot, building.building_type)}"
                             f"{'  (autosell)' if autosell else ''}", classes="building_line")
            if is_magnificent:
                for line in magnificent.EFFECTS[building.building_type].describe():
                    yield Static(f"[b $accent]★ {line}[/]{'' if not building.under_construction else ' (when finished)'}",
                                 classes="building_line")
            if building.under_construction:
                if is_magnificent:
                    others = [c.name for c in draft.magnificent_builders(building.building_type)
                              if c is not draft.original]
                    if others:
                        yield Static(f"[$warning]Also being built by: {', '.join(others)}[/]", classes="building_line")
                return
            if is_magnificent:
                yield from self._protection_lines(building)
            # What the next upgrade gives and costs, to decide if it's worth it
            if building.can_upgrade and not upgrade:
                utype = draft.upgrade_type(building)
                nxt = Building.output_at(building.building_type, level + 1, boost)
                cost = format_goods(utype.materials)
                yield Static(
                    f"Next level: {format_goods(nxt)} (uses {format_goods(Building.inputs_at(building.building_type, level + 1))})"
                    f"  ·  costs {cost} + {utype.manpower} manpower",
                    classes="building_line next_level")
            with Horizontal(classes="building_options"):
                yield BuildingOptionButton(building, "active", "Active" if active else "Inactive", on=active)
                yield BuildingOptionButton(building, "autosell", f"Autosell {'on' if autosell else 'off'}", on=autosell)
                if upgrade:
                    yield BuildingOptionButton(building, "cancel_upgrade", "Cancel upgrade", on=False)
                elif building.can_upgrade:
                    yield BuildingOptionButton(building, "upgrade", "Upgrade", on=True)
                if is_magnificent:
                    cost = draft.protection_cost(building)
                    if cost is not None:
                        yield BuildingOptionButton(building, "protect", f"Protect ({format_money(cost)})", on=True)

    def _protection_lines(self, building: Building):
        draft = self.game_app.turn_draft
        level = draft.protection_level(building)
        chance = magnificent.sabotage_chance(level, draft.company.effects.defense)
        yield Static(f"Protection: level [b]{level} / {magnificent.MAX_PROTECTION}[/]  ·  "
                     f"a sabotage succeeds {chance * 100:.1f}% of the times", classes="building_line")
        for threat in building.threats:
            yield Static(f"[b $error]⚠ {threat.saboteur.name} is preparing a sabotage: it happens in round "
                         f"{threat.finish_round}[/]", classes="building_line")

    def _show_pending(self, action: BuildBuilding):
        building_type = action.building_type
        # Built this turn: shown like any other building (it can still be
        # cancelled, to undo a mistake)
        kind = "under_construction" if action.remaining else "owned"
        with Vertical(classes=f"plot_card {kind}"):
            right = building_type.category.label if building_type.is_magnificent else "Level 1"
            yield from self._card_header(building_type.name, right)
            meta = f"Size {building_type.size}"
            if action.remaining:
                meta += (f"  ·  [b $warning]Under construction: {action.remaining} manpower left[/]"
                         f" (taken automatically each turn)")
            yield Static(meta, classes="plot_meta")
            yield Static(f"Manpower: [b]{action.manpower}[/] of {action.cost} this turn", classes="building_line")
            yield Static(f"Inputs:   {format_goods(building_type.inputs)}", classes="building_line")
            yield Static(f"Outputs:  {format_goods(Building.output_at(building_type, 1, self.game_app.turn_draft.boost(self.plot, building_type)))}"
                         f"{format_boost(self.plot, building_type)}", classes="building_line")
            with Horizontal(classes="plot_footer"):
                yield Static("", classes="plot_resources")
                yield BuildingButton("Cancel", pending=action, classes="plot_action cancel_plot", compact=True)

    def _show_catalog(self, building_type: BuildingType, fits: bool):
        draft = self.game_app.turn_draft
        kind = "magnificent" if building_type.is_magnificent else "for_sale"
        with Vertical(classes=f"plot_card {kind}"):
            yield from self._card_header(building_type.name, f"Size {building_type.size}")
            if building_type.is_magnificent:
                yield from self._magnificent_lines(building_type)
            yield Static(f"Manpower:   {format_manpower(building_type)}", classes="building_line")
            cost = self.game_app.turn_draft.manpower_cost(building_type)
            if cost is None:
                yours = "[$error]missing a required tool[/]"
            else:
                left = self.game_app.turn_draft.manpower_left
                if cost <= left:
                    yours = f"[$success]{cost} with your tools[/] (you have {left} left)"
                else:
                    # Not a problem: the rest is built over the next turns
                    yours = f"[$warning]{cost} with your tools[/] ({left} left: several turns)"
            yield Static(f"            {yours}", classes="building_line")
            yield Static(f"Materials:  {format_materials(building_type.materials, self.game_app.turn_draft.company)}", classes="building_line")
            yield Static(f"Tools:      {format_tools(building_type.tools)}", classes="building_line")
            yield Static(f"Inputs:     {format_goods(building_type.inputs)}", classes="building_line")
            boost = self.game_app.turn_draft.boost(self.plot, building_type)
            if building_type.research:
                yield Static(f"Research:   [b $accent]+{Building.research_at(building_type, 1, boost):g}[/] "
                             f"technology points per turn", classes="building_line")
            else:
                yield Static(f"Outputs:    {format_goods(Building.output_at(building_type, 1, boost))}"
                             f"{format_boost(self.plot, building_type)}", classes="building_line")
            with Horizontal(classes="plot_footer"):
                problem = self.game_app.turn_draft.build_problem(self.plot, building_type)
                hint = f"[$error]{problem}[/]" if problem else ""
                yield Static(hint, classes="plot_resources")
                taken = building_type.is_magnificent and (draft.magnificent_owner(building_type) is not None
                                                          or building_type not in magnificent.APPEARED)
                yield BuildingButton("Build", building_type=building_type, disabled=not fits or taken,
                                     classes="plot_action build_plot", compact=True)

    def _magnificent_lines(self, building_type: BuildingType):
        """Effects and who has it / is building it."""
        draft = self.game_app.turn_draft
        for line in magnificent.EFFECTS[building_type].describe():
            yield Static(f"[b $accent]★ {line}[/]", classes="building_line")
        owner = draft.magnificent_owner(building_type)
        builders = [c.name for c in draft.magnificent_builders(building_type)]
        if building_type not in magnificent.APPEARED:
            yield Static(f"[$text-muted]Appears in round {magnificent.appears_in(building_type)}[/]",
                         classes="building_line")
        elif owner is not None:
            yield Static(f"[$error]Built by {owner.name}: only one in the game[/]", classes="building_line")
        elif builders:
            yield Static(f"[$warning]Being built by: {', '.join(builders)}[/] (the first to finish keeps it; "
                         f"the others get {int(magnificent.REFUND_SHARE * 100)}% of the materials back)",
                         classes="building_line")
        else:
            yield Static("[$success]Nobody has it yet[/]", classes="building_line")

    # ---------- Actions ----------

    async def reload(self):
        """Show the current data (the columns keep their scroll)."""
        await reload_sections(self)

    def _ask_tool_then(self, building_type: BuildingType, then, verb: str = "Build"):
        """If a free tool would lower the manpower, ask whether to use it;
        then call then(use_tool)."""
        draft = self.game_app.turn_draft
        tool = draft.helpful_tool(building_type.tools)
        if tool is None:
            then(True)
            return
        dialog = UseToolDialog(f"{verb} {building_type.name}", tool.good.name, draft.free_tools(tool),
                               draft.manpower_cost(building_type, True), draft.manpower_cost(building_type, False))

        def answered(choice):
            if choice is not None:
                then(choice == "use")

        self.app.push_screen(dialog, answered)

    def _finish_build(self, building_type: BuildingType, use_tool: bool):
        draft = self.game_app.turn_draft
        missing = draft.missing_materials(building_type)
        if missing:
            self._ask_to_buy_materials(building_type, missing, use_tool=use_tool)
            return
        if not draft.build(self.plot, building_type, use_tool):
            self.notify(draft.build_problem(self.plot, building_type) or "It can't be built.",
                        title=f"Can't build {building_type.name}", severity="error")
        self.call_later(self.reload)

    def _finish_upgrade(self, building: Building, use_tool: bool):
        draft = self.game_app.turn_draft
        # The upgrade's own materials (a part of the building's)
        utype = draft.upgrade_type(building)
        missing = draft.missing_materials(utype)
        if missing:
            self._ask_to_buy_materials(utype, missing, upgrade=building, use_tool=use_tool)
            return
        error = draft.upgrade(building, use_tool)
        if error:
            self.notify(error, title=f"Can't upgrade {building.building_type.name}", severity="error")
        self.call_later(self.reload)

    def _ask_to_buy_materials(self, building_type: BuildingType, missing: GoodsList,
                              upgrade: Building | None = None, use_tool: bool = True):
        draft = self.game_app.turn_draft
        market = draft.goods_market
        plan_lines = []
        for good, amount, listing in draft.materials_purchase_plan(building_type):
            if listing:
                unit = market.interior_price(good)
                plan_lines.append(f"{good.good.name} ×{amount} from {listing.seller.name} "
                                  f"(interior)  {format_money(unit * amount)}")
            else:
                unit = market.exterior_buy_price(good)
                plan_lines.append(f"{good.good.name} ×{amount} from the exterior (+40%)  "
                                  f"{format_money(unit * amount)}")
        verb = "Upgrade" if upgrade else "Build"
        dialog = BuyMaterialsDialog(
            building_type.name, format_goods(missing),
            draft.missing_materials_cost(building_type), draft.company.money, plan_lines, verb,
        )

        def answered(buy: bool | None):
            if not buy:
                return
            if upgrade:
                error = draft.buy_materials_and_upgrade(upgrade, use_tool)
            else:
                error = draft.buy_materials_and_build(self.plot, building_type, use_tool)
            if error:
                self.notify(error, title=f"Can't {verb.lower()} {building_type.name}", severity="error")
            # Rebuild after the dialog is gone (later, not inside this callback)
            self.call_later(self.reload)

        self.app.push_screen(dialog, answered)

    async def _building_option(self, button: "BuildingOptionButton"):
        draft = self.game_app.turn_draft
        building = button.building
        active, autosell = draft.options_of(building)
        if button.option == "active":
            draft.set_options(building, not active, autosell)
        elif button.option == "autosell":
            draft.set_options(building, active, not autosell)
        elif button.option == "cancel_upgrade":
            draft.cancel_upgrade(building)
        elif button.option == "protect":
            error = draft.protect(building)
            if error:
                self.notify(error, title="Can't protect it", severity="error")
        elif button.option == "upgrade":
            problem = draft.upgrade_problem(building)
            if problem and not problem.startswith("Not enough materials"):
                self.notify(problem, title=f"Can't upgrade {building.building_type.name}", severity="error")
                return
            self._ask_tool_then(draft.upgrade_type(building),
                                lambda use_tool: self._finish_upgrade(building, use_tool), verb="Upgrade")
            return
        await self.reload()

    async def on_button_pressed(self, event: Button.Pressed):
        if isinstance(event.button, BuildingOptionButton):
            event.stop()
            await self._building_option(event.button)
            return
        if not isinstance(event.button, BuildingButton):
            return
        event.stop()
        draft = self.game_app.turn_draft
        if event.button.pending is not None:
            draft.cancel_build(event.button.pending)
        elif event.button.building_type is not None:
            building_type = event.button.building_type
            problem = draft.build_problem(self.plot, building_type)
            if problem and not problem.startswith("Not enough materials"):
                self.notify(problem, title=f"Can't build {building_type.name}", severity="error")
                return
            # Missing materials are offered for sale later (after the tool question)
            self._ask_tool_then(building_type, lambda use_tool: self._finish_build(building_type, use_tool))
            return
        await self.reload()


# Separator for the detail lines of the inventory cards
SEP = "  ·  "


def format_trend(change: float) -> str:
    """Last price change with an arrow: green ▲ up, red ▼ down."""
    if change > 0:
        return f"[$success]▲ {change:.1f}%[/]"
    if change < 0:
        return f"[$error]▼ {abs(change):.1f}%[/]"
    return "[$text-muted]– 0.0%[/]"


class AmountSlider(Widget, can_focus=True):
    """A slider to choose an amount between 1 and `maximum` (Textual has no
    slider widget, so this is a small one). Mouse: click or drag.
    Keyboard: ← → move by 1, Home / End go to the ends, Enter confirms."""

    BINDINGS = [
        ("left", "move(-1)", "Less"),
        ("right", "move(1)", "More"),
        ("home", "to_min", "Min"),
        ("end", "to_max", "Max"),
        ("enter", "confirm", "Confirm"),
    ]

    # No text selection: otherwise dragging the slider also highlights it
    # as if you were selecting text to copy
    ALLOW_SELECT = False

    value: reactive[int] = reactive(1)

    class Changed(Message):
        def __init__(self, slider: "AmountSlider"):
            super().__init__()
            self.slider = slider

    class Confirmed(Message):
        pass

    def __init__(self, maximum: int, **kwargs):
        super().__init__(**kwargs)
        self.maximum = max(1, maximum)

    def render(self) -> str:
        # "  3 ━━━━━━●──────────"  (the number, then the track)
        number = f"{self.value:>4} "
        track = max(3, self.size.width - len(number))
        # Filled in proportion to value / maximum: with only 1 available,
        # 1 of 1 is a full bar (not an empty one)
        filled = round(self.value / self.maximum * (track - 1))
        return f"[b]{number}[/][$accent]{'━' * filled}●[/][$text-muted]{'─' * (track - 1 - filled)}[/]"

    def watch_value(self) -> None:
        self.post_message(self.Changed(self))

    def _set_from_x(self, x: int) -> None:
        track_start = 5
        track = max(3, self.size.width - track_start)
        position = min(max(x - track_start, 0), track - 1)
        # Same scale as the drawing: the far right is the maximum, and
        # never below 1
        self.value = max(1, round(position / max(1, track - 1) * self.maximum))

    def on_mouse_down(self, event: events.MouseDown) -> None:
        self.focus()
        self.capture_mouse()
        self._set_from_x(event.x)

    def on_mouse_move(self, event: events.MouseMove) -> None:
        if self.app.mouse_captured is self:
            self._set_from_x(event.x)

    def on_mouse_up(self, event: events.MouseUp) -> None:
        self.release_mouse()

    def action_move(self, step: int) -> None:
        self.value = min(self.maximum, max(1, self.value + step))

    def action_to_min(self) -> None:
        self.value = 1

    def action_to_max(self) -> None:
        self.value = self.maximum

    def action_confirm(self) -> None:
        self.post_message(self.Confirmed())


class TradeRow(Horizontal):
    """Amount slider + live total + Buy/Sell button, for one good.
    mode: "sell", "buy_exterior", "buy_interior" or "buy_back" (your own
    sale of this turn: free, it cancels the sale)."

    It doesn't do the trade itself: it sends a Requested message to the
    screen. The screen rebuilds itself after a trade, which removes this
    row; if the row were the one waiting for that rebuild, it would wait
    for its own removal forever (the app would freeze)."""

    class Requested(Message):
        def __init__(self, row: "TradeRow"):
            super().__init__()
            self.row = row

    def __init__(self, good: GameGoodType | None, mode: str, unit_price: int, maximum: int,
                 listing=None, order=None, total_fn=None, label: str | None = None):
        super().__init__(classes="trade_row")
        # Optional: exact total for an amount (instead of amount × unit_price)
        self.total_fn = total_fn
        self.label = label
        self.maximum = maximum  # the slider goes from 1 to this
        self.good = good
        self.mode = mode
        self.unit_price = unit_price
        self.listing = listing  # buy_interior: the listing it buys from
        self.order = order      # buy_back: your own sale of this turn

    def compose(self):
        yield AmountSlider(self.maximum, classes="trade_amount")
        yield Static(self._total_text(), classes="trade_total")
        selling = self.mode in ("sell", "sell_shares")
        label = self.label or ("Sell" if selling else "Buy")
        # Green to buy, red to sell, blue for other actions (Mine)
        style = "sell_plot" if selling else ("build_plot" if self.mode == "mine" else "buy_plot")
        yield Button(label, classes=f"plot_action {style}", compact=True)

    @property
    def amount(self) -> int:
        """Chosen amount (1 by default, so you can just press the button)."""
        try:
            return self.query_one(AmountSlider).value
        except Exception:
            return 1

    def _total_text(self) -> str:
        if self.total_fn is not None:
            total = self.total_fn(self.amount)
            # total_fn may return a ready-made text (e.g. "= 40 manpower")
            return total if isinstance(total, str) else f"= {format_money(total)}"
        return f"= {format_money(self.amount * self.unit_price)}"

    def on_amount_slider_changed(self, event: AmountSlider.Changed):
        # Show the total before confirming
        event.stop()
        self.query_one(".trade_total", Static).update(self._total_text())

    def on_amount_slider_confirmed(self, event: AmountSlider.Confirmed):
        # Enter on the slider = pressing the button
        event.stop()
        self.post_message(self.Requested(self))

    def on_button_pressed(self, event: Button.Pressed):
        event.stop()
        self.post_message(self.Requested(self))


class InventoryScreen(Screen):
    """Left: your goods (capital / consumer tabs). Right: buy goods
    (interior / exterior market tabs)."""

    def __init__(self, game: Game):
        super().__init__()
        self.game = game
        # Tabs to show when the screen is rebuilt (so they don't jump back)
        self._own_tab = "tab_capital"
        self._buy_tab = "tab_interior"

    @property
    def game_app(self) -> "MarketConqueror":
        return cast("MarketConqueror", self.app)

    def compose(self):
        yield Header()
        yield LiveSection(lambda: [Static(money_line(self.game_app.turn_draft), id="plots_money")])

        with Horizontal(id="inventory_columns"):
            with Vertical(classes="plots_column") as column:
                column.border_title = "Your goods"
                with TabbedContent(id="own_tabs", initial=self._own_tab):
                    with TabPane("Capital goods", id="tab_capital"):
                        with VerticalScroll(classes="tab_scroll"):
                            yield LiveSection(lambda: self._own_goods(GoodType.CAPITAL))
                    with TabPane("Consumer goods", id="tab_consumer"):
                        with VerticalScroll(classes="tab_scroll"):
                            yield LiveSection(lambda: self._own_goods(GoodType.CONSUMER))

            with Vertical(classes="plots_column") as column:
                column.border_title = "Buy"
                with TabbedContent(id="buy_tabs", initial=self._buy_tab):
                    with TabPane("Interior", id="tab_interior"):
                        with VerticalScroll(classes="tab_scroll"):
                            yield LiveSection(self._interior_market)
                    with TabPane("Exterior  (+40%)", id="tab_exterior"):
                        with VerticalScroll(classes="tab_scroll"):
                            yield LiveSection(self._exterior_market)

        with Horizontal(id="plots_bar"):
            yield LiveSection(lambda: [Static(
                f"Manpower left:  [b $accent]{self.game_app.turn_draft.manpower_left}[/]", id="bar_status")],
                classes="bar_section")
            yield Button("Goods guide", id="goods_guide")
            yield Button("Back", id="back")
        yield Footer()

    # ---------- Left: your goods ----------

    def _own_goods(self, good_type: GoodType):
        draft = self.game_app.turn_draft
        market = draft.goods_market

        owned = [(g, n) for g, n in draft.company.inventory.items() if g.good.good_type is good_type]
        if not owned:
            yield Static("You don't have any of these goods.", classes="plots_empty")
        for good, amount in owned:
            with Vertical(classes="plot_card owned"):
                with Horizontal(classes="plot_header"):
                    yield Static(f"{good.good.name}  [b]×{amount}[/]", classes="plot_name")
                    yield Static(f"{format_money(market.price(good))} / unit", classes="plot_price")
                yield Static(f"Trend {format_trend(market.last_change[good])}{SEP}Sold in the interior market", classes="plot_meta")
                yield TradeRow(good, "sell", market.price(good), maximum=amount)

    # ---------- Right: markets ----------

    def _interior_market(self):
        draft = self.game_app.turn_draft
        market = draft.goods_market

        # What you put on sale this turn, like any other sale. Buying it
        # back cancels (that part of) the sale for free
        for sale in draft.pending_sales():
            with Vertical(classes="plot_card for_sale"):
                with Horizontal(classes="plot_header"):
                    yield Static(f"{sale.good.good.name}  [b]×{sale.amount}[/]", classes="plot_name")
                    yield Static(f"{format_money(market.price(sale.good))} / unit", classes="plot_price")
                yield Static(f"Sold by [b]you[/]{SEP}buying it back is free", classes="plot_meta")
                yield TradeRow(sale.good, "buy_back", 0, maximum=sale.amount, order=sale)

        # Every sale separately, with who sells it
        # Goods not unlocked yet (technologies) don't appear
        listings = [l for l in draft.others_listings()
                    if draft.listing_available(l) > 0 and draft.company.has_good(l.good)]
        if not listings:
            yield Static("Nothing on sale. Goods appear here when a company sells them.", classes="plots_empty")
        for listing in listings:
            good = listing.good
            with Vertical(classes="plot_card for_sale"):
                with Horizontal(classes="plot_header"):
                    yield Static(f"{good.good.name}  [b]×{draft.listing_available(listing)}[/]", classes="plot_name")
                    yield Static(f"{format_money(market.interior_price(good))} / unit", classes="plot_price")
                yield Static(
                    f"Sold by [b]{listing.seller.name}[/]{SEP}Trend {format_trend(market.last_change[good])}"
                    f"{SEP}You have {draft.company.amount_of(good)}",
                    classes="plot_meta",
                )
                yield TradeRow(good, "buy_interior", market.interior_price(good),
                               maximum=draft.listing_available(listing), listing=listing)

    def _exterior_market(self):
        draft = self.game_app.turn_draft
        market = draft.goods_market
        locked = [g for g in GameGoodType if not draft.company.has_good(g)]
        for good in GameGoodType:
            if good in locked:  # not unlocked yet (technologies)
                continue
            with Vertical(classes="plot_card for_sale"):
                with Horizontal(classes="plot_header"):
                    yield Static(good.good.name, classes="plot_name")
                    yield Static(f"{format_money(market.exterior_buy_price(good))} / unit", classes="plot_price")
                yield Static(
                    f"Trend {format_trend(market.last_change[good])}{SEP}"
                    f"{format_money(market.price(good))} + 40%{SEP}You have {draft.company.amount_of(good)}",
                    classes="plot_meta",
                )
                # Max: as many as your money can pay
                yield TradeRow(good, "buy_exterior", market.exterior_buy_price(good),
                               maximum=draft.company.money // market.exterior_buy_price(good))
        if locked:
            yield Static(f"{len(locked)} more goods are unlocked with technologies.", classes="plots_empty")

    # ---------- Actions ----------

    async def reload(self):
        """Show the current data. Tabs and scrolls stay as they are: only
        the contents (LiveSection) are rebuilt."""
        await reload_sections(self)

    async def on_trade_row_requested(self, message: TradeRow.Requested):
        await self.trade(message.row)

    def on_button_pressed(self, event: Button.Pressed):
        if event.button.id == "goods_guide":
            event.stop()
            self.app.push_screen(GoodsGuideScreen(self.game))

    async def trade(self, row: TradeRow):
        draft = self.game_app.turn_draft
        if row.mode == "sell":
            error = draft.sell_good(row.good, row.amount)
        elif row.mode == "buy_back":
            error = draft.buy_back_sale(row.order, row.amount)
        else:
            error = draft.buy_good(row.good, row.amount, exterior=row.mode == "buy_exterior", listing=row.listing)
        if error:
            self.notify(error, severity="error")
            return
        await self.reload()


class GoodsGuideScreen(Screen):
    """Every good: its price, which buildings make it and which use it, and
    the technology that unlocks it (production chains at a glance)."""

    def __init__(self, game: Game):
        super().__init__()
        self.game = game

    @property
    def game_app(self) -> "MarketConqueror":
        return cast("MarketConqueror", self.app)

    def compose(self):
        draft = self.game_app.turn_draft
        market = draft.goods_market
        company = draft.company
        yield Header()
        with Horizontal(id="history_columns"):
            for good_type, title in ((GoodType.CAPITAL, "Capital goods (materials, inputs, tools)"),
                                     (GoodType.CONSUMER, "Consumer goods (only to sell)")):
                with VerticalScroll(classes="plots_column") as column:
                    column.border_title = title
                    goods = [g for g in GameGoodType if g.good.good_type is good_type]
                    # Unlocked first, then by price
                    goods.sort(key=lambda g: (not company.has_good(g), g.good.base_price))
                    for good in goods:
                        yield from self._card(good, company, market)
        with Horizontal(id="plots_bar"):
            yield Static("[b $success]Green[/]: you can build it  ·  grey: still locked", id="bar_status")
            yield Button("Back", id="back")
        yield Footer()

    @staticmethod
    def _buildings(buildings, company) -> str:
        if not buildings:
            return "—"
        return ", ".join(f"[$success]{b.name}[/]" if company.can_use(b) else f"[$text-muted]{b.name}[/]"
                         for b in buildings)

    def _card(self, good, company, market):
        normal = [b for b in BUILDINGS.values()]
        makes = [b for b in normal if any(g is good for g, _ in b.outputs)]
        uses = [b for b in normal if any(g is good for g, _ in b.inputs)]
        builds = [b for b in normal if any(g is good for g, _ in b.materials)]
        tools = [b for b in normal if any(g is good for g, _ in b.tools)]
        unlocked = company.has_good(good)
        # One Static for all the lines (many small widgets made it slow)
        lines = []
        if not unlocked:
            tech = technology.GOOD_TECH.get(good)
            lines.append(f"[$warning]Locked: research {tech.name if tech else '?'}[/]")
        lines.append(f"Made by:     {self._buildings(makes, company)}")
        from engine.resources import GameResourceTypes
        mined = [r.resource.name for r in GameResourceTypes if r.resource.good is good]
        if mined:
            lines.append(f"Mined from:  {', '.join(mined)} (plot resources)")
        for label, buildings in (("Used by:", uses), ("To build:", builds), ("Tool for:", tools)):
            if buildings:
                lines.append(f"{label:<13}{self._buildings(buildings, company)}")
        with Vertical(classes=f"plot_card {'owned' if unlocked else 'inactive'}"):
            with Horizontal(classes="plot_header"):
                yield Static(good.good.name, classes="plot_name")
                yield Static(f"{format_money(market.price(good))} / unit", classes="plot_price")
            yield Static("\n".join(lines), classes="building_line")


class ViewCompanyButton(Button):
    """"View" button of a company in the list."""

    def __init__(self, company: Company):
        super().__init__("View", classes="plot_action build_plot", compact=True)
        self.company = company


class SabotageButton(Button):
    """Sabotage (or cancel the sabotage of) another company's building."""

    def __init__(self, target: Company, plot: Plot, building: Building, cancel: bool = False,
                 prepare: bool = False):
        label = "Cancel" if cancel else ("Prepare sabotage" if prepare else "Sabotage")
        style = "cancel_plot" if cancel else "sell_plot"
        super().__init__(label, classes=f"plot_action {style}", compact=True)
        self.target = target
        self.plot = plot
        self.building = building
        self.cancel = cancel
        self.prepare = prepare   # magnificent building: sabotage over several rounds


class SabotageDialog(ModalScreen[bool]):
    """Confirms a sabotage: cost, chance and what you'd steal."""

    def __init__(self, target_name: str, building: Building, cost: int, money: int):
        super().__init__()
        self.target_name = target_name
        self.building = building
        self.cost = cost
        self.money = money

    def compose(self):
        from engine.sabotage import SABOTAGE_CHANCE, sabotage_loot
        affordable = self.cost <= self.money
        with Vertical(id="sabotage_dialog", classes="dialog_box") as box:
            box.border_title = f"Sabotage {self.building.building_type.name}"
            yield Static(f"Of {self.target_name}, level {self.building.level}.", classes="form_hint")
            yield Static(f"Cost:      [b $accent]{format_money(self.cost)}[/] (paid now, even if it fails)")
            yield Static(f"Chance:    [b]{round(SABOTAGE_CHANCE * 100)}%[/] (decided at the end of your turn)")
            yield Static(f"If it works, the building is destroyed and you get its materials:")
            yield Static(f"   {format_goods(sabotage_loot(self.building))}", classes="dialog_plan")
            if not affordable:
                yield Static(f"[$error]You don't have enough money ({format_money(self.money)}).[/]",
                             classes="dialog_note")
            with Horizontal(classes="form_buttons"):
                yield Button("Cancel", id="sabotage_no")
                yield Button("Sabotage", id="sabotage_yes", variant="error", disabled=not affordable)

    def on_button_pressed(self, event: Button.Pressed):
        event.stop()
        self.dismiss(event.button.id == "sabotage_yes")


class PrepareSabotageDialog(ModalScreen[bool]):
    """Confirms the sabotage of a magnificent building: it takes several
    rounds and the owner is told who and when."""

    def __init__(self, target_name: str, building: Building, cost: int, money: int,
                 chance: float, finish_round: int):
        super().__init__()
        self.target_name = target_name
        self.building = building
        self.cost = cost
        self.money = money
        self.chance = chance
        self.finish_round = finish_round

    def compose(self):
        affordable = self.cost <= self.money
        with Vertical(id="sabotage_dialog", classes="dialog_box") as box:
            box.border_title = f"Prepare sabotage of {self.building.building_type.name}"
            yield Static(f"Magnificent building of {self.target_name}.", classes="form_hint")
            yield Static(f"Cost:      [b $accent]{format_money(self.cost)}[/] (paid now, even if it fails)")
            yield Static(f"Happens:   in round [b]{self.finish_round}[/] "
                         f"({magnificent.SABOTAGE_ROUNDS} rounds to prepare it)")
            yield Static(f"Chance:    [b]{self.chance * 100:.1f}%[/] with its protection now "
                         f"(level {self.building.protection}/{magnificent.MAX_PROTECTION})")
            yield Static(f"[$warning]{self.target_name} will know it's you and when, "
                         f"and can buy more protection meanwhile.[/]", classes="dialog_note")
            yield Static("If it works, it's destroyed, you get its materials and anyone can build it again:")
            yield Static(f"   {format_goods(self.building.materials_spent())}", classes="dialog_plan")
            if not affordable:
                yield Static(f"[$error]You don't have enough money ({format_money(self.money)}).[/]",
                             classes="dialog_note")
            with Horizontal(classes="form_buttons"):
                yield Button("Cancel", id="sabotage_no")
                yield Button("Prepare", id="sabotage_yes", variant="error", disabled=not affordable)

    def on_button_pressed(self, event: Button.Pressed):
        event.stop()
        self.dismiss(event.button.id == "sabotage_yes")


class CompaniesScreen(Screen):
    """Left: your company (who owns part of it) and the list of the other
    companies. Right: the selected company: its shares (invest / sell) and
    its plots. Other companies' inventories aren't shown."""

    def __init__(self, game: Game):
        super().__init__()
        self.game = game
        self.selected: Company | None = None

    @property
    def game_app(self) -> "MarketConqueror":
        return cast("MarketConqueror", self.app)

    def compose(self):
        yield Header()
        yield LiveSection(lambda: [Static(money_line(self.game_app.turn_draft), id="plots_money")])

        with Horizontal(id="companies_columns"):
            with VerticalScroll(classes="plots_column") as left:
                left.border_title = "Companies"
                yield LiveSection(self._companies_list)
            with VerticalScroll(classes="plots_column", id="company_detail") as right:
                yield LiveSection(lambda: self._detail_section(right))

        with Horizontal(id="plots_bar"):
            yield Static(
                f"Investors get {int(self.game.DIVIDEND_RATE * 100)}% of the profit for each 100% they own",
                id="bar_status",
            )
            yield Button("Back", id="back")
        yield Footer()

    def _companies_list(self):
        yield from self._your_company()
        for company in self.game.companies:
            if company is not self.game_app.turn_draft.original:
                yield from self._company_row(company)

    def _detail_section(self, column):
        if self.selected is None:
            column.border_title = "Company"
            yield Static("Press View on a company to see it.", classes="plots_empty")
        else:
            column.border_title = self.selected.name
            yield from self._detail(self.selected)

    # ---------- Left ----------

    def _your_company(self):
        draft = self.game_app.turn_draft
        me = draft.original
        holders = draft.shareholders_of(me)
        with Vertical(classes="plot_card owned"):
            with Horizontal(classes="plot_header"):
                yield Static(f"{me.name} (you)", classes="plot_name")
                yield Static(f"Heritage {format_money(draft.heritage_of(me))}", classes="plot_price")
            controllers = draft.control().controllers(me)
            if controllers:
                yield Static(f"[b $warning]Controlled by {controllers[0].name}[/]: you can't sell shares, "
                             f"and buying yourself free costs {int(TAKEOVER_PREMIUM * 100)}% more",
                             classes="plot_meta")
            if not holders:
                yield Static("Nobody owns part of your company.", classes="plot_meta")
            for holder, percent in holders.items():
                yield Static(f"[b]{holder.name}[/] owns [b]{percent}%[/] of it", classes="plot_meta")
                # Buy it back, by percent (fair price; more from your controller)
                yield TradeRow(None, "buy_back_shares", 0, maximum=percent, order=holder,
                               total_fn=lambda p, h=holder: draft.buy_back_price(h, p), label="Buy back")

    def _company_row(self, company: Company):
        draft = self.game_app.turn_draft
        kind = "Player" if company.type == CompanyType.PLAYER else "Bot"
        selected = " selected_company" if company is self.selected else ""
        with Vertical(classes=f"plot_card for_sale{selected}"):
            with Horizontal(classes="plot_header"):
                yield Static(company.name, classes="plot_name")
                yield Static(f"Heritage {format_money(draft.heritage_of(company))}", classes="plot_price")
            with Horizontal(classes="plot_footer"):
                mine = draft.my_share_of(company)
                yours = f"You own [b $accent]{mine}%[/]" if mine else "You don't own any of it"
                yield Static(f"{kind}  ·  {len(company.plots)} plots  ·  {yours}", classes="plot_resources")
                yield ViewCompanyButton(company)

    # ---------- Right ----------

    def _detail(self, company: Company):
        draft = self.game_app.turn_draft
        me = draft.original
        holders = draft.shareholders_of(company)
        mine = holders.get(me, 0)

        # Shares
        with Vertical(classes="plot_card for_sale"):
            with Horizontal(classes="plot_header"):
                yield Static("Shares", classes="plot_name")
                yield Static(f"Heritage {format_money(draft.heritage_of(company))}", classes="plot_price")
            owners = ", ".join(f"{h.name} {p}%" for h, p in holders.items()) or "nobody"
            yield Static(f"Owned by: {owners}  ·  free: {draft.max_invest(company)}%", classes="plot_meta")

            if draft.shareholders_of(me).get(company, 0) > 0:
                yield Static(
                    f"[$warning]{company.name} owns part of your company: you can't invest in it. "
                    f"Buy that part back on the left.[/]",
                    classes="building_line",
                )
            elif draft.max_invest(company) > 0:
                yield Static("Invest (you get a part of its profit):", classes="building_line")
                yield TradeRow(None, "invest", 0, maximum=draft.max_invest(company), order=company,
                               total_fn=lambda p: draft.invest_price(company, p), label="Invest")
            if mine:
                yield Static(f"You own [b $accent]{mine}%[/]. Sell it back to {company.name}:", classes="building_line")
                yield TradeRow(None, "sell_shares", 0, maximum=mine, order=company,
                               total_fn=lambda p: draft.sell_price(company, p), label="Sell")

        # Inventory: only with the debug option
        if self.game.game_config.debug_show_inventories:
            with Vertical(classes="plot_card debug_card"):
                with Horizontal(classes="plot_header"):
                    yield Static("Inventory  [$warning](debug)[/]", classes="plot_name")
                    yield Static(f"Money {format_money(company.money)}", classes="plot_price")
                goods = "  ·  ".join(f"{g.good.name} ×{n}" for g, n in company.inventory.items()) or "—"
                yield Static(goods, classes="building_line")

        # Plots (with their buildings)
        yield Static(f"Plots ({len(company.plots)})", classes="detail_title")
        if not draft.can_sabotage:
            yield Static(draft.sabotage_locked_reason(), classes="form_hint")
        elif draft.sabotage_wait:
            yield Static(draft.sabotage_wait, classes="form_hint")
        for plot in company.plots:
            with Vertical(classes="plot_card owned"):
                with Horizontal(classes="plot_header"):
                    yield Static(plot.name, classes="plot_name")
                    yield Static(f"Value {format_money(plot.price)}", classes="plot_price")
                yield Static(f"Size {plot.size}  ·  Workers: {plot.manpower} manpower", classes="plot_meta")
                if plot.features:
                    yield Static(f"Features:   [$success]{format_features(plot)}[/]", classes="building_line")
                if plot.resources:
                    resources = "  ·  ".join(f"{r.resource_type.resource.name} ×{r.amount}" for r in plot.resources)
                else:
                    resources = "No resources"
                yield Static(f"Resources:  {resources}", classes="building_line")
                if not plot.buildings:
                    yield Static("Buildings:  —", classes="building_line")
                for b in plot.buildings:
                    text = f"{b.building_type.name} (level {b.level})"
                    if b.under_construction:
                        text += " [$warning]under construction[/]"
                    with Horizontal(classes="plot_footer"):
                        if b.building_type.is_magnificent:
                            yield from self._magnificent_row(company, plot, b, text)
                            continue
                        ordered = draft.pending_sabotage(b)
                        if ordered:
                            yield Static(f"{text}  [b $warning]Sabotage ordered[/] (result at the end of your turn)",
                                         classes="plot_resources")
                            yield SabotageButton(company, plot, b, cancel=True)
                        else:
                            yield Static(text, classes="plot_resources")
                            if draft.can_sabotage and not draft.sabotage_wait:
                                yield SabotageButton(company, plot, b)

    def _magnificent_row(self, company: Company, plot: Plot, building: Building, text: str):
        draft = self.game_app.turn_draft
        text = f"[b $accent]★[/] {text}"
        if building.under_construction:
            yield Static(text, classes="plot_resources")
            return
        text += f"  ·  protection {building.protection}/{magnificent.MAX_PROTECTION}"
        mine = [t for t in building.threats if t.saboteur is draft.original]
        if draft.pending_prepare(building):
            yield Static(f"{text}  [b $warning]Sabotage being prepared[/] "
                         f"(round {self.game.round + magnificent.SABOTAGE_ROUNDS})", classes="plot_resources")
            yield SabotageButton(company, plot, building, cancel=True)
        elif mine:
            yield Static(f"{text}  [b $warning]Your sabotage happens in round {mine[0].finish_round}[/]",
                         classes="plot_resources")
        else:
            yield Static(text, classes="plot_resources")
            if draft.can_sabotage:
                yield SabotageButton(company, plot, building, prepare=True)

    # ---------- Actions ----------

    async def reload(self):
        """Show the current data (the columns keep their scroll)."""
        await reload_sections(self)

    def _ask_prepare_sabotage(self, button: "SabotageButton"):
        draft = self.game_app.turn_draft
        building = button.building
        chance = magnificent.sabotage_chance(building.protection, button.target.effects.defense)
        dialog = PrepareSabotageDialog(button.target.name, building, draft.prepare_sabotage_cost(building),
                                       draft.company.money, chance, self.game.round + magnificent.SABOTAGE_ROUNDS)

        def answered(go: bool | None):
            if go:
                error = draft.prepare_sabotage(button.target, button.plot, building)
                if error:
                    self.notify(error, severity="error")
                self.call_later(self.reload)

        self.app.push_screen(dialog, answered)

    def _ask_sabotage(self, button: "SabotageButton"):
        draft = self.game_app.turn_draft
        building = button.building
        dialog = SabotageDialog(button.target.name, building, draft.sabotage_cost(building),
                                draft.company.money)

        def answered(go: bool | None):
            if go:
                error = draft.sabotage(button.target, button.plot, building)
                if error:
                    self.notify(error, severity="error")
                self.call_later(self.reload)

        self.app.push_screen(dialog, answered)

    async def on_button_pressed(self, event: Button.Pressed):
        if isinstance(event.button, SabotageButton):
            event.stop()
            draft = self.game_app.turn_draft
            if event.button.cancel:
                pending = draft.pending_sabotage(event.button.building) or draft.pending_prepare(event.button.building)
                draft.cancel_action(pending)
                await self.reload()
            elif event.button.prepare:
                self._ask_prepare_sabotage(event.button)
            else:
                self._ask_sabotage(event.button)
            return
        if isinstance(event.button, ViewCompanyButton):
            event.stop()
            self.selected = event.button.company
            await self.reload()

    async def on_trade_row_requested(self, message: TradeRow.Requested):
        draft = self.game_app.turn_draft
        row = message.row
        if row.mode == "invest":
            error = draft.invest(row.order, row.amount)
        elif row.mode == "sell_shares":
            error = draft.sell_shares(row.order, row.amount)
        else:
            error = draft.buy_back_shares(row.order, row.amount)
        if error:
            self.notify(error, severity="error")
            return
        await self.reload()


class HistoryScreen(Screen):
    """The latest important events (for now, investments), newest first."""

    MAX_EVENTS = 100

    def __init__(self, game: Game):
        super().__init__()
        self.game = game

    def compose(self):
        events = list(reversed(self.game.history))[:self.MAX_EVENTS]
        yield Header()
        with Horizontal(id="history_columns"):
            with VerticalScroll(classes="plots_column") as column:
                column.border_title = f"History ({len(self.game.history)} events)"
                if not events:
                    yield Static("Nothing important has happened yet.", classes="plots_empty")
                for event in events:
                    with Vertical(classes="plot_card history_event"):
                        with Horizontal(classes="plot_header"):
                            yield Static(event.text, classes="plot_name")
                            yield Static(f"Round {event.round}", classes="plot_price")
        with Horizontal(id="plots_bar"):
            yield Static(f"Now: round [b $accent]{self.game.round}[/]", id="bar_status",
                         classes="bar_section")
            yield Button("Back", id="back")
        yield Footer()


class TechnologiesScreen(Screen):
    """The technology tree, drawn like a normal tech tree (see
    ui/tech_tree.py): each technology joined by lines to the ones it
    unlocks, on its right. Below, the selected one (what it needs and
    gives) and the button to research it."""

    def __init__(self, game: Game):
        super().__init__()
        self.game = game
        self.selected = None

    @property
    def game_app(self) -> "MarketConqueror":
        return cast("MarketConqueror", self.app)

    def compose(self):
        draft = self.game_app.turn_draft
        researched = draft.original.researched
        # Start with what's being researched, else the cheapest available
        options = technology.available(researched)
        self.selected = draft.research or min(options, key=lambda t: t.cost, default=technology.FINAL)
        yield Header()
        yield LiveSection(lambda: [Static(self._top_line(), id="plots_money")])
        with Vertical(id="fund_box"):
            yield LiveSection(self._fund_row)
        tree = TechTree(self._plain_state, self.selected, id="tech_tree_scroll")
        tree.border_title = "Technology tree"
        yield tree
        with Vertical(id="tech_detail"):
            yield LiveSection(self._detail)
        with Horizontal(id="plots_bar"):
            yield Static("Click a technology or use the arrows (Enter researches it).  "
                         "[b $success]Green[/]: researched  ·  [b $accent]gold[/]: researching  ·  "
                         "[b $primary]blue[/]: available  ·  grey: needs others first", id="bar_status")
            yield Button("Back", id="back")
        yield Footer()

    def _top_line(self) -> str:
        draft = self.game_app.turn_draft
        bank = draft.original.research_bank
        saved = f"  ·  [b $success]{bank}[/] points saved for the next one" if bank else ""
        return (f"Technology points:  [b $accent]+{draft.research_points()}[/] per turn  ·  "
                f"Researching:  {research_summary(draft)}{saved}")

    def _state(self, tech) -> tuple[str, str]:
        """(CSS class, status text) of a technology for this company."""
        draft = self.game_app.turn_draft
        researched = draft.original.researched
        if tech in researched:
            return "researched", "[$success]✓ done[/]"
        progress = draft.tech_progress(tech)
        if tech is draft.research:
            progress += draft.original.research_bank
            return "researching", f"[b $accent]▶ {min(progress, tech.cost)}/{tech.cost}[/]"
        done = f"{progress}/" if progress else ""
        if all(r in researched for r in tech.requires):
            return "available", f"{done}{tech.cost} pts"
        return "locked", f"[$text-muted]{done}{tech.cost} pts[/]"

    def _fund_row(self):
        """Pay money for extra points this turn (at most as many as you make)."""
        draft = self.game_app.turn_draft
        funded = f"  ·  [b $accent]+{draft.funded}[/] paid for this turn" if draft.funded else ""
        yield Static(f"Fund research: extra points this turn, each one dearer (at most as many as you make)"
                     f"{funded}", classes="stat_label")
        if draft.research is None:
            yield Static("Choose a technology to research first.", classes="form_hint")
        elif draft.fund_limit() > 0:
            yield TradeRow(None, "fund", 0, maximum=draft.fund_limit(),
                           total_fn=lambda n: draft.fund_cost(n), label="Fund")
        else:
            yield Static("You can't pay for more points this turn.", classes="form_hint")

    async def on_trade_row_requested(self, message: "TradeRow.Requested"):
        error = self.game_app.turn_draft.fund(message.row.amount)
        if error:
            self.notify(error, title="Can't fund it", severity="error")
            return
        await self.reload()

    def _plain_state(self, tech) -> tuple[str, str]:
        """(state, status without markup) for the boxes of the tree."""
        draft = self.game_app.turn_draft
        if tech in draft.original.researched:
            return "researched", "✓ done"
        progress = draft.tech_progress(tech)
        if tech is draft.research:
            progress += draft.original.research_bank
            return "researching", f"▶ {min(progress, tech.cost)}/{tech.cost}"
        state = "available" if all(r in draft.original.researched for r in tech.requires) else "locked"
        return state, f"{progress}/{tech.cost} pts" if progress else f"{tech.cost} pts"

    def on_mount(self):
        # Show the selected technology (the tree may be bigger than the screen)
        self.call_after_refresh(lambda: self.query_one(TechTree).choose(self.selected))

    def _detail(self):
        draft = self.game_app.turn_draft
        tech = self.selected
        researched = draft.original.researched
        state, status = self._state(tech)
        with Vertical(classes=f"plot_card tech_card {state}", id="tech_detail_card"):
            with Horizontal(classes="plot_header"):
                yield Static(f"{tech.name}  [$text-muted]{tech.era.label}[/]", classes="plot_name")
                yield Static(status, classes="plot_price")
            needs = "  ·  ".join(f"{r.name} {'[$success]✓[/]' if r in researched else '[$error]✗[/]'}"
                                 for r in tech.requires) or "nothing"
            yield Static(f"Needs:     {needs}", classes="building_line")
            leads = [t.name for t in technology.TECHNOLOGIES if tech in t.requires]
            yield Static(f"Leads to:  {', '.join(leads) or '—'}", classes="building_line")
            # Label and lines apart: leading spaces would be lost
            with Horizontal(classes="tech_gives"):
                yield Static("Gives:", classes="tech_gives_label")
                yield Static("\n".join(tech.describe() or ["Nothing else"]), classes="building_line")
            with Horizontal(classes="plot_footer"):
                points = draft.research_points()
                left = tech.cost - draft.tech_progress(tech) - (draft.original.research_bank if tech is draft.research else 0)
                if tech in researched:
                    hint = "[$success]Already researched.[/]"
                else:
                    turns = max(1, -(-max(0, left) // max(1, points)))
                    hint = f"About [b]{turns}[/] turns at {points} points per turn"
                    problem = draft.research_problem(tech)
                    if problem:
                        hint = f"[$error]{problem}[/]  ·  {hint}"
                yield Static(hint, classes="plot_resources")
                # A full-size button (not compact): it's the main action here
                if tech is draft.research:
                    yield Button("Researching", id="tech_research", disabled=True)
                else:
                    yield Button("Research", id="tech_research", variant="primary",
                                 disabled=tech in researched or draft.research_problem(tech) is not None)

    async def reload(self):
        await reload_sections(self)
        self.query_one(TechTree).redraw()

    async def on_tech_tree_chosen(self, message: TechTree.Chosen):
        self.selected = message.tech
        await self.reload()

    async def on_tech_tree_research_requested(self, message: TechTree.ResearchRequested):
        await self._research()

    async def on_button_pressed(self, event: Button.Pressed):
        if event.button.id != "tech_research":
            return
        event.stop()
        await self._research()

    async def _research(self):
        if self.selected in self.game_app.turn_draft.original.researched:
            return
        error = self.game_app.turn_draft.set_research(self.selected)
        if error:
            self.notify(error, title="Can't research it", severity="error")
            return
        await self.reload()


class VictoriesScreen(Screen):
    """Who is winning each victory: one column per victory, with the
    ranking of the companies (as they were at the start of this turn)."""

    def __init__(self, game: Game):
        super().__init__()
        self.game = game

    @property
    def game_app(self) -> "MarketConqueror":
        return cast("MarketConqueror", self.app)

    def compose(self):
        you = self.game_app.turn_draft.original
        yield Header()
        with Horizontal(id="victories_columns"):
            for standing in self.game.victory_standings():
                with VerticalScroll(classes="plots_column") as column:
                    column.border_title = f"Victory by {standing.name.lower()}"
                    yield Static(standing.how, classes="form_hint")
                    if standing.target:
                        yield Static(f"Target: [b $accent]{self._score(standing, standing.target)}[/]",
                                     classes="victory_status")
                    if standing.status:
                        yield Static(standing.status, classes="victory_status")
                    yield from self._ranking(standing, you)
        with Horizontal(id="plots_bar"):
            yield Static("Values at the start of this turn", id="bar_status")
            yield Button("Back", id="back")
        yield Footer()

    @staticmethod
    def _score(standing, value: int) -> str:
        if standing.unit == "money":
            return format_money(value)
        unit = standing.unit[:-1] if value == 1 and standing.unit.endswith("s") else standing.unit
        return f"{value} {unit}"

    def _ranking(self, standing, you):
        for position, (company, score) in enumerate(standing.ranking, start=1):
            classes = "plot_card victory_rank " + ("winner" if position == 1 else "owned")
            if company is you:
                classes += " you"
            with Vertical(classes=classes):
                with Horizontal(classes="plot_header"):
                    name = f"{position}. {company.name}" + ("  [$text-muted](you)[/]" if company is you else "")
                    yield Static(name, classes="plot_name")
                    yield Static(self._score(standing, score), classes="plot_price")
                if company in standing.details:
                    yield Static(standing.details[company], classes="plot_meta")
                if standing.target:
                    percent = standing.progress.get(company, max(0, min(100, score * 100 // standing.target)))
                    with Horizontal(classes="victory_progress_row"):
                        bar = ProgressBar(total=100, show_eta=False, show_percentage=False,
                                          classes="victory_progress")
                        bar.progress = percent
                        yield bar
                        yield Static(f"{percent}%", classes="victory_percent")


class VictoryScreen(Screen[None]):
    """End of the game: the winner and the ranking with each heritage."""

    def __init__(self, result: ShowVictory):
        super().__init__()
        # Not "self.task": Screen already has a read-only "task" attribute
        self.result = result

    def compose(self):
        task = self.result
        yield Header()
        with VerticalScroll(id="victory_menu", classes="form_screen"):
            with Vertical(id="victory_card", classes="form_card") as card:
                card.border_title = "Game over"
                yield Static(f"[b $accent]{task.winner.name}[/] wins!", id="victory_winner")
                how = {
                    "heritage": "the highest total heritage when the last round is over",
                    "wealth": "the first to reach the heritage needed to win",
                    "investment": "kept enough of every company for the rounds needed",
                    "magnificent": "the first to own the magnificent buildings needed",
                    "technology": "the first to research the final technology",
                }.get(task.victory, task.victory)
                yield Static(f"Victory by {task.victory}: {how}.", classes="form_hint")
                for position, (company, parts) in enumerate(task.ranking, start=1):
                    kind = "winner" if position == 1 else "owned"
                    with Vertical(classes=f"plot_card {kind}"):
                        with Horizontal(classes="plot_header"):
                            yield Static(f"{position}. {company.name}", classes="plot_name")
                            yield Static(format_money(parts["total"]), classes="plot_price")
                        yield Static(
                            f"Money {format_money(parts['money'])}  ·  Plots {format_money(parts['plots'])}  ·  "
                            f"Buildings {format_money(parts['buildings'])}  ·  Goods {format_money(parts['goods'])}  ·  "
                            f"Shares {format_money(parts['shares'])}  ·  "
                            f"Shareholders' part −{format_money(-parts['shareholders'])}",
                            classes="plot_meta")
                with Horizontal(classes="form_buttons"):
                    yield Button("Main menu", id="victory_close", variant="primary")
        yield Footer()

    def on_button_pressed(self, event: Button.Pressed):
        event.stop()
        self.dismiss(None)


class MarketConqueror(App):
    # Path relative to this file (src/ui/textual_ui.py)
    CSS_PATH = "../styles/styles.css"

    # No text selection with the mouse anywhere. The game doesn't need it,
    # and Textual's selection code crashed when clicking an empty part of a
    # screen that had just been rebuilt (AttributeError: 'NoneType' object
    # has no attribute 'region', in Screen._forward_event)
    ALLOW_SELECT = False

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

    def _back_to_main_menu(self):
        """After a game: close every screen above the main menu."""
        while not isinstance(self.screen, MainMenu) and len(self.screen_stack) > 1:
            self.pop_screen()

    def notify(self, message, *, title: str = "", **kwargs):
        """Notifications take one line (see ToastRack in styles.css), so the
        title goes in the same line as the message: "Can't build Mine: ..."."""
        if title:
            message = f"[b]{title}:[/] {message}"
        super().notify(message, title="", **kwargs)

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

            case "load_game":
                self.push_screen(LoadGameMenu())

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
            "Rounds": screen.query_one("#max_rounds", Input),
        }

        missing = [name for name, select in selects.items() if select.is_blank()]
        missing += [name for name, field in inputs.items() if not field.value.strip()]
        if missing:
            self.notify(f"Please complete: {', '.join(missing)}.", severity="error")
            return

        # An integer Input still lets you type just "-", so check the numbers
        # Wealth to win: 0 (or empty) turns that victory off
        try:
            wealth_target = max(0, int(screen.query_one("#wealth_target", Input).value or 0))
        except ValueError:
            wealth_target = 0

        # Victory by investment: percent 0 (or empty) turns it off
        def optional(field_id: str) -> int:
            try:
                return max(0, int(screen.query_one(field_id, Input).value or 0))
            except ValueError:
                return 0
        investment_percent = min(100, optional("#investment_percent"))
        investment_rounds = max(1, optional("#investment_rounds"))
        debug_player_money = optional("#debug_player_money")
        magnificent_target = optional("#magnificent_target")
        try:
            tech_cost_factor = max(0.01, float(screen.query_one("#tech_cost_factor", Input).value or 1))
        except ValueError:
            tech_cost_factor = 1.0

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
            max_rounds=numbers["Rounds"],
            wealth_target=wealth_target,
            investment_percent=investment_percent,
            investment_rounds=investment_rounds,
            magnificent_target=magnificent_target,
            cheaper_buildings=screen.query_one("#cheaper_buildings", Checkbox).value,
            tech_victory=screen.query_one("#tech_victory", Checkbox).value,
            tech_cost_factor=tech_cost_factor,
            magnificent_enabled=[str(c.label) for c in screen.query(".magnificent_choice").results(Checkbox) if c.value],
            debug_control_bots=screen.query_one("#debug_control_bots", Checkbox).value,
            debug_show_inventories=screen.query_one("#debug_show_inventories", Checkbox).value,
            debug_player_money=debug_player_money,
        )
        self._run_game(cast(int, selects["Players"].value), cast(int, selects["Bots"].value), config)

    @work(thread=True, exclusive=True)
    def _run_game(self, players: int, bots: int, config: GameConfig):
        # Runs in a separate thread, so the Game can block waiting for the UI
        # without freezing Textual's event loop.
        # Background under every game screen (see GameBackground)
        self.call_from_thread(self.push_screen, GameBackground())
        try:
            self.game.start_game(self, players, bots, config)
        except GameAborted:
            # App closing or player went back: let the thread end. If the
            # player went back, remove the background to show the config again
            if not self._shutting_down.is_set():
                try:
                    self.call_from_thread(self._remove_game_background)
                except RuntimeError:
                    pass  # the app stopped in the meantime

    def load_game(self, path):
        """Load a saved game and go on playing it."""
        from engine import save
        try:
            game = save.load(path)
        except Exception as error:   # old or broken file
            self.notify(f"{error}", title="Can't load it", severity="error")
            return
        self.game = game
        self._resume_game(game)

    @work(thread=True, exclusive=True)
    def _resume_game(self, game: Game):
        """Like _run_game, for a loaded game."""
        self.call_from_thread(self.push_screen, GameBackground())
        try:
            game.resume(self)
        except GameAborted:
            pass

    def _remove_game_background(self):
        if isinstance(self.screen, GameBackground):
            self.pop_screen()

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
        if isinstance(task, ShowMessage):
            self.call_from_thread(self.notify, task.text, title=task.title, timeout=6)
            return None
        if isinstance(task, ShowVictory):
            # Wait until the player closes it; then the game thread ends
            self._wait_for_screen(VictoryScreen(task))
            self.call_from_thread(self._back_to_main_menu)
            return None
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
        self.turn_draft = TurnDraft(company, self.game.available_plots, self.game.market, self.game.companies)
        # Returns the list of actions done this turn (see TurnScreen)
        return self._wait_for_screen(TurnScreen(self.game))