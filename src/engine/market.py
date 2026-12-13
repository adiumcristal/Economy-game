"""The two goods markets of the game.

- Exterior: has every good, always, in unlimited amounts. Its prices change
  randomly every turn, following a trend. Buying here costs an extra
  EXTERIOR_SURCHARGE (40%); selling to it doesn't.
- Interior: starts empty. When a company sells goods they're listed here at
  the exterior price. The seller is paid when someone buys them, or, if
  nobody has bought them when the seller's turn comes back (a full round),
  they're sold to the exterior automatically and the seller is paid then.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import TYPE_CHECKING

from engine.buildings import round_half_up
from engine.goods import GameGoodType

if TYPE_CHECKING:
    from engine.companies import Company


EXTERIOR_SURCHARGE = 0.40     # +40% when buying from the exterior
MAX_PRICE_CHANGE = 0.10       # each round a price changes between 0% and 10%
TREND_PROBABILITY = 0.70      # chance of moving in the same direction as last round
REVERSION = 0.10              # each round a price moves 10% of the way back to its
                              # base price: the further it goes, the stronger the pull
MIN_PRICE_FRACTION = 0.40     # a price stays between 40% ...
MAX_PRICE_FRACTION = 2.50     # ... and 250% of its base price


@dataclass
class Listing:
    """Goods a company has put on sale in the interior market."""

    seller: Company
    good: GameGoodType
    amount: int


class Market:
    def __init__(self, rng: random.Random | None = None) -> None:
        self.rng = rng or random.Random()

        # ---- Exterior ----
        # Price of each good, starting at the base price from goods.csv
        self.prices: dict[GameGoodType, int] = {g: g.good.base_price for g in GameGoodType}
        # Direction of the last change: +1 went up, -1 went down
        self.trends: dict[GameGoodType, int] = {g: self.rng.choice((1, -1)) for g in GameGoodType}
        # Last change in %, to show it in the UI (e.g. 4.2 or -7.9)
        self.last_change: dict[GameGoodType, float] = {g: 0.0 for g in GameGoodType}

        # ---- Interior ----
        # Oldest listings first: buyers take from the oldest ones
        self.listings: list[Listing] = []

    # ---------- Exterior ----------

    def update_prices(self) -> None:
        """Change every exterior price randomly. Called at the start of each
        round. A price most likely (TREND_PROBABILITY) keeps going the way
        it went, but it's pulled back towards its base price (REVERSION) and
        kept between MIN_ and MAX_PRICE_FRACTION of it, so prices move in
        streaks without running away over a long game."""
        for good in GameGoodType:
            keep_trend = self.rng.random() < TREND_PROBABILITY
            direction = self.trends[good] if keep_trend else -self.trends[good]
            change = self.rng.uniform(0, MAX_PRICE_CHANGE) * direction

            old_price = self.prices[good]
            base = good.good.base_price
            moved = old_price * (1 + change)
            moved += (base - moved) * REVERSION
            minimum = max(1, round_half_up(base * MIN_PRICE_FRACTION))
            maximum = round_half_up(base * MAX_PRICE_FRACTION)
            new_price = min(maximum, max(minimum, round_half_up(moved)))

            self.prices[good] = new_price
            self.trends[good] = direction
            self.last_change[good] = (new_price - old_price) / old_price * 100

    def price(self, good: GameGoodType) -> int:
        """Current exterior price of one unit (what you get when selling)."""
        return self.prices[good]

    def exterior_buy_price(self, good: GameGoodType) -> int:
        """What one unit costs when buying from the exterior (+40%)."""
        return round_half_up(self.prices[good] * (1 + EXTERIOR_SURCHARGE))

    # ---------- Interior ----------

    def interior_price(self, good: GameGoodType) -> int:
        """Interior goods are sold at the exterior price (without the 40%)."""
        return self.price(good)


    def list_for_sale(self, seller: Company, good: GameGoodType, amount: int) -> None:
        """Put goods on sale in the interior market (the seller isn't paid yet).
        Every sale is its own listing, even if the same company sells the same
        good twice: each one is sold to the exterior on its own."""
        self.listings.append(Listing(seller, good, amount))

    def buy_from_listing(self, listing: Listing, amount: int) -> int:
        """Buy `amount` units of one listing and pay its seller.
        Returns the total price the buyer has to pay."""
        if amount > listing.amount:
            raise ValueError(f"That listing only has {listing.amount} {listing.good.name}")
        total = amount * self.interior_price(listing.good)
        listing.amount -= amount
        # The seller is paid now (with its sell bonus, if it has one)
        paid = listing.seller.sell_price(total)
        listing.seller.money += paid
        listing.seller.income += paid
        self.listings = [l for l in self.listings if l.amount > 0]
        return total

    def sell_unsold_to_exterior(self, seller: Company) -> list[Listing]:
        """At the start of the seller's turn: whatever they listed in a previous
        turn and nobody bought is sold to the exterior at the current price.
        Returns what was sold (e.g. to tell the player)."""
        unsold = [l for l in self.listings if l.seller is seller]
        for listing in unsold:
            earned = seller.sell_price(listing.amount * self.price(listing.good))
            seller.money += earned
            seller.income += earned
        self.listings = [l for l in self.listings if l.seller is not seller]
        return unsold
