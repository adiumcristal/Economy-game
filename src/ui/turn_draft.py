"""Working copy of a company during its turn.

The UI changes this draft while the player buys, sells or cancels. The real
Company in Game is never touched: the draft only records Actions, which are
handed to Game when the turn ends.
"""

from engine.actions import Action, BuyPlot, SellPlot
from engine.companies import Company
from engine.plots import Plot


def _contains(plots: list[Plot], plot: Plot) -> bool:
    """`plot in plots`, but comparing identity (the very same Plot object)."""
    return any(p is plot for p in plots)


class TurnDraft:
    def __init__(self, company: Company, market: list[Plot]) -> None:
        self.original = company          # the real company: read only
        self._market = market            # the game's plots for sale: read only
        self.actions: list[Action] = []
        self.actions_left: int = company.total_actions
        self.company: Company = company.copy()
        self._rebuild()

    # ---------- What the turn looks like right now ----------

    @property
    def bought(self) -> list[Plot]:
        """Plots bought this turn (pending)."""
        return [a.plot for a in self.actions if isinstance(a, BuyPlot)]

    @property
    def sold(self) -> list[Plot]:
        """Plots sold this turn (pending)."""
        return [a.plot for a in self.actions if isinstance(a, SellPlot)]

    @property
    def for_sale(self) -> list[Plot]:
        """Market plots that haven't been bought this turn."""
        bought = self.bought
        return [p for p in self._market if not _contains(bought, p)]

    def is_pending_buy(self, plot: Plot) -> bool:
        return _contains(self.bought, plot)

    def is_pending_sale(self, plot: Plot) -> bool:
        return _contains(self.sold, plot)

    # ---------- Changes ----------

    def buy(self, plot: Plot) -> bool:
        """Buy a plot. Returns False if there isn't enough money."""
        if self.company.money <= plot.price:
            return False
        self.actions.append(BuyPlot(plot))
        self._rebuild()
        return True

    def sell(self, plot: Plot) -> None:
        self.actions.append(SellPlot(plot))
        self._rebuild()

    def cancel(self, plot: Plot) -> None:
        """Undo the pending purchase or sale of this plot."""
        self.actions = [
            a for a in self.actions
            if not (isinstance(a, (BuyPlot, SellPlot)) and a.plot is plot)
        ]
        self._rebuild()

    def _rebuild(self) -> None:
        """Recalculate the copy's money and plots from the original company
        plus the actions. Calculating it from scratch (instead of adding and
        subtracting on every click) means cancelling always leaves everything
        exactly as it was."""
        bought, sold = self.bought, self.sold

        self.company.money = (
            self.original.money
            - sum(p.price for p in bought)
            + sum(p.price for p in sold)
        )
        self.company.plots[:] = (
            [p for p in self.original.plots if not _contains(sold, p)] + bought
        )
