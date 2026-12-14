"""Shares, control and the victory by investment.

Price of shares: fair, based on the heritage (without shares) of the
company. Whoever buys or sells gets exactly what they pay for: buying x% of
a company whose heritage is H costs p, the money goes into the company, and
afterwards x% of (H + p) is worth exactly p. So buying is never a way to
win or lose heritage, and buying and selling back gives nothing either.

Control: a company controls another one when it owns at least
CONTROL_PERCENT of it, counting the shares of the companies it already
controls (chains: if A controls B and B owns 50% of C, A controls C).
- A controlled company can't sell its shares of other companies (its
  owner doesn't let it), and bots invest for their controller.
- It can still buy itself free from its controller, but paying
  TAKEOVER_PREMIUM more than the fair price.

Victory by investment: own at least the configured percent of every other
company (counting the shares of the controlled ones) for some rounds.
"""

from __future__ import annotations

from typing import Callable, Iterable

CONTROL_PERCENT = 50
TAKEOVER_PREMIUM = 0.5   # +50% to buy yourself free from your controller

HoldersFn = Callable[[object], dict]  # company -> {holder: percent}


def fair_price(heritage: int, before: int, after: int) -> int:
    """Fair price of going from `before`% to `after`% of a company whose
    heritage (without shares) is `heritage`, both when buying (the money goes
    into the company) and when selling (the company pays). The new holding is
    worth exactly what was paid: p = change * H / (100 - after)."""
    change = abs(after - before)
    if change == 0 or heritage <= 0:
        return 0
    return round(change * heritage / max(1, 100 - after))


class Control:
    """Who controls whom, for one moment of the game. `holders_of(c)` gives
    {holder: percent} of company c (the real ones, or a turn draft's)."""

    def __init__(self, companies: Iterable, holders_of: HoldersFn):
        self.companies = list(companies)
        self.holders_of = holders_of
        self._holders = {c: holders_of(c) for c in self.companies}
        self.controlled: dict = {c: self._controlled_by(c) for c in self.companies}

    def _controlled_by(self, owner) -> set:
        ctrl: set = set()
        changed = True
        while changed:  # chains: each new controlled company may add more
            changed = False
            for c in self.companies:
                if c is owner or c in ctrl:
                    continue
                if self._stake(owner, c, ctrl) >= CONTROL_PERCENT:
                    ctrl.add(c)
                    changed = True
        return ctrl

    def _stake(self, owner, company, ctrl) -> int:
        holders = self._holders[company]
        return holders.get(owner, 0) + sum(holders.get(z, 0) for z in ctrl if z is not company)

    def stake(self, owner, company) -> int:
        """Percent of `company` that `owner` owns, directly or through the
        companies it controls."""
        return self._stake(owner, company, self.controlled[owner])

    def controllers(self, company) -> list:
        """Companies that control `company` (directly or through others)."""
        return [c for c in self.companies if company in self.controlled[c]]

    def is_controlled(self, company) -> bool:
        return bool(self.controllers(company))

    def top_controller(self, company):
        """The controller at the top of the chain (the one that isn't
        controlled itself), or None. In a loop of control, any of them."""
        ctrls = self.controllers(company)
        free = [c for c in ctrls if not self.is_controlled(c) or c is company]
        return (free or ctrls or [None])[0]

    def holder_is_controller(self, company, holder) -> bool:
        """`holder` is part of the group that controls `company`: buying
        back its shares costs the takeover premium."""
        return any(holder is x or holder in self.controlled[x] for x in self.controllers(company))

    def lowest_stake(self, owner) -> int:
        """The smallest stake `owner` has in any other company (0-100)."""
        others = [c for c in self.companies if c is not owner]
        return min((self.stake(owner, c) for c in others), default=0)
