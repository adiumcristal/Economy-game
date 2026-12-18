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

# Prices move in cycles (see Cycle): each good's price is its base price x
# the cycle of the whole market x the good's own cycle x a little noise. In
# every cycle prices rise slowly for most of it and fall fast at the end, and
# every cycle lasts about the same, so watching the market tells you roughly
# how long until the fall. The game doesn't show any forecast.
RISE_SHARE = 0.70             # part of each cycle spent rising (the rest, falling)
CYCLE_JITTER = 0.15           # each cycle lasts its length ±15%
MARKET_CYCLE = 60             # rounds of a whole-market cycle (booms and crises)
MARKET_LOW = (0.60, 0.85)     # whole market: bottom of a cycle (random in range)...
MARKET_HIGH = (1.20, 1.60)    # ... and top
GOOD_CYCLE = (24, 40)         # rounds of each good's own cycle (fixed per good)
GOOD_LOW = (0.50, 0.80)
GOOD_HIGH = (1.30, 1.90)
NOISE = 0.03                  # ±3% random each round
MIN_PRICE_FRACTION = 0.25     # a price stays between 25% ...
MAX_PRICE_FRACTION = 4.00     # ... and 400% of its base price


class Cycle:
    """A value that rises slowly from a low to a high and then falls fast,
    again and again. Each cycle gets a new length (about the same) and new
    low/high (in their ranges), so no two booms are the same."""

    def __init__(self, rng: random.Random, length: float, low: tuple, high: tuple):
        self.rng = rng
        self.base_length = length
        self.low_range, self.high_range = low, high
        self._new_cycle()
        # Start somewhere in the cycle, not always at the bottom
        self.t = rng.uniform(0, self.length)
        self.start = self.low

    def _new_cycle(self):
        self.length = max(4, self.base_length * self.rng.uniform(1 - CYCLE_JITTER, 1 + CYCLE_JITTER))
        self.low = self.rng.uniform(*self.low_range)
        self.high = self.rng.uniform(*self.high_range)
        self.t = 0.0

    def value(self) -> float:
        rise = self.length * RISE_SHARE
        if self.t < rise:
            x = self.t / rise
            # Slow start, steady rise, slows down near the top
            return self.low + (self.high - self.low) * (3 * x * x - 2 * x * x * x)
        x = (self.t - rise) / (self.length - rise)
        return self.high - (self.high - self.low) * x

    def value_in(self, rounds: int) -> float:
        """Expected value `rounds` rounds from now (the next cycles' lows and
        highs aren't known yet: their middle is used)."""
        t, length, low, high = self.t + rounds, self.length, self.low, self.high
        while t >= length:
            t -= length
            length = self.base_length
            low, high = sum(self.low_range) / 2, sum(self.high_range) / 2
        rise = length * RISE_SHARE
        if t < rise:
            x = t / rise
            return low + (high - low) * (3 * x * x - 2 * x * x * x)
        return high - (high - low) * (t - rise) / (length - rise)

    def step(self):
        self.t += 1
        if self.t >= self.length:
            self._new_cycle()

    @property
    def rising(self) -> bool:
        return self.t < self.length * RISE_SHARE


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
        self.market_cycle = Cycle(self.rng, MARKET_CYCLE, MARKET_LOW, MARKET_HIGH)
        self.cycles: dict[GameGoodType, Cycle] = {
            g: Cycle(self.rng, self.rng.uniform(*GOOD_CYCLE), GOOD_LOW, GOOD_HIGH) for g in GameGoodType}
        self.noise: dict[GameGoodType, float] = {g: 1.0 for g in GameGoodType}
        # Price of each good (from its cycles)
        self.prices: dict[GameGoodType, int] = {g: self._cycle_price(g) for g in GameGoodType}
        # Direction of the last change: +1 went up, -1 went down
        self.trends: dict[GameGoodType, int] = {g: 1 if self.cycles[g].rising else -1 for g in GameGoodType}
        # Last change in %, to show it in the UI (e.g. 4.2 or -7.9)
        self.last_change: dict[GameGoodType, float] = {g: 0.0 for g in GameGoodType}

        # ---- Interior ----
        # Oldest listings first: buyers take from the oldest ones
        # Changes every time prices change (see Building.materials_value)
        self.version = 0
        self.listings: list[Listing] = []

    # ---------- Exterior ----------

    def _clamp(self, good: GameGoodType, factor: float) -> int:
        base = good.good.base_price
        minimum = max(1, round_half_up(base * MIN_PRICE_FRACTION))
        maximum = round_half_up(base * MAX_PRICE_FRACTION)
        return min(maximum, max(minimum, round_half_up(base * factor)))

    def _cycle_price(self, good: GameGoodType) -> int:
        factor = self.market_cycle.value() * self.cycles[good].value() * self.noise[good]
        return self._clamp(good, factor)

    def update_prices(self) -> None:
        """Move every cycle one round and set the new exterior prices.
        Called at the start of each round."""
        self.market_cycle.step()
        self.version += 1   # cached values at the old prices are old now
        for good in GameGoodType:
            self.cycles[good].step()
            self.noise[good] = self.rng.uniform(1 - NOISE, 1 + NOISE)
            old_price = self.prices[good]
            new_price = self._cycle_price(good)
            self.prices[good] = new_price
            self.trends[good] = 1 if new_price >= old_price else -1
            self.last_change[good] = (new_price - old_price) / old_price * 100

    def forecast(self, good: GameGoodType, rounds: int) -> int:
        """Expected price of a good `rounds` rounds from now. Players don't
        see it (they can guess it from the cycles); bots use it."""
        factor = self.market_cycle.value_in(rounds) * self.cycles[good].value_in(rounds)
        return self._clamp(good, factor)

    @property
    def market_level(self) -> float:
        """The whole market right now: 1 = normal, 1.4 = boom, 0.7 = crisis."""
        return self.market_cycle.value()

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
