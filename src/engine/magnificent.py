"""Magnificent buildings: unique, extremely expensive buildings that produce
a lot and give boosts to their owner (like the wonders of the world).

- Only one of each in the whole game. Several companies can build the same
  one at the same time: the first one to finish it keeps it, and the others
  get REFUND_SHARE of its materials back.
- They can't be upgraded, and the plot they're on can't be sold.
- Effects (magnificent.csv) only work once it's finished:
    PRIMARY / SECONDARY / TERTIARY / ALL: +x production of the owner's
        buildings of that category (ALL: every one)
    MANPOWER: +n manpower per turn
    BUY: pays x less when buying; SELL: gets x more when selling
    DEFENSE: sabotages against the owner succeed x less often
    RESEARCH: +x technology points of the owner's research buildings
    TECH: +n technology points per turn
    EXPAND: expanding plots costs x less
    SABOTAGE: (technologies) lets the owner sabotage other companies
  The same effects are used by technologies (engine/technology.py).
- Sabotage: it isn't instant. It costs a lot, takes SABOTAGE_ROUNDS rounds
  and the owner knows who and when, so it can buy protection meanwhile.
  Protection levels are permanent; the chance of success goes down with
  each one (already low without protection). If it succeeds, the building
  is destroyed (the saboteur gets its materials) and it's free again for
  anyone to build.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field

from engine.buildings import (PROJECT_ROOT, BUILDINGS, BuildingCategory, BuildingType,
                              GameBuildingTypes, _PAIR)

magnificent_path = PROJECT_ROOT / "info_sheets" / "magnificent.csv"

# Part of the materials you get back when someone else finishes it first
REFUND_SHARE = 0.5

# Sabotage of a magnificent building
SABOTAGE_ROUNDS = 5            # rounds it takes to prepare
SABOTAGE_COST_SHARE = 0.30     # of the value of its materials
# Chance of success at each protection level (index = level). Level 0 (no
# protection bought) is already lowish, so nobody destroys one right away;
# even at the top it's never quite impossible
PROTECTION_CHANCES = [0.30, 0.22, 0.15, 0.10, 0.06]
MAX_PROTECTION = len(PROTECTION_CHANCES) - 1
# What each protection level costs, as a part of the value of its materials
PROTECTION_COST_SHARES = [0.06, 0.10, 0.15, 0.20]

EFFECT_NAMES = ("PRIMARY", "SECONDARY", "TERTIARY", "RESEARCH", "ALL", "MANPOWER", "BUY", "SELL", "DEFENSE",
                "TECH", "EXPAND", "SABOTAGE")


@dataclass
class Effects:
    """Boosts of one or several magnificent buildings (summed)."""
    production: dict = field(default_factory=dict)  # {BuildingCategory or "ALL": +x}
    manpower: int = 0
    buy: float = 0.0
    sell: float = 0.0
    defense: float = 0.0
    tech: int = 0           # technology points per turn
    expand: float = 0.0     # plot expansions cost x less
    sabotage: bool = False  # can sabotage other companies

    def add(self, other: "Effects") -> None:
        for key, value in other.production.items():
            self.production[key] = self.production.get(key, 0.0) + value
        self.manpower += other.manpower
        self.buy += other.buy
        self.sell += other.sell
        # Defenses multiply: two of 50% leave 25% of the chance
        self.defense = 1 - (1 - self.defense) * (1 - other.defense)
        self.tech += other.tech
        self.expand = 1 - (1 - self.expand) * (1 - other.expand)
        self.sabotage = self.sabotage or other.sabotage

    def production_for(self, category: BuildingCategory) -> float:
        return self.production.get(category, 0.0) + self.production.get("ALL", 0.0)

    def describe(self) -> list[str]:
        """Each effect in words, e.g. "+30% production of secondary buildings"."""
        lines = []
        for key, value in self.production.items():
            what = "all your buildings" if key == "ALL" else f"your {key.label.lower()} buildings"
            lines.append(f"+{round(value * 100)}% production of {what}")
        if self.tech:
            lines.append(f"+{self.tech} technology points per turn")
        if self.manpower:
            lines.append(f"+{self.manpower} manpower per turn")
        if self.buy:
            lines.append(f"You pay {round(self.buy * 100)}% less when buying")
        if self.sell:
            lines.append(f"You get {round(self.sell * 100)}% more when selling")
        if self.defense:
            lines.append(f"Sabotages against you succeed {round(self.defense * 100)}% less often")
        if self.expand:
            lines.append(f"Expanding your plots costs {round(self.expand * 100)}% less")
        if self.sabotage:
            lines.append("You can sabotage other companies' buildings")
        return lines


def parse_effects(text: str, name: str, source: str = "magnificent.csv") -> Effects:
    """Read an Effects cell, e.g. "[(PRIMARY, 0.1), (TECH, 3)]"."""
    effects = Effects()
    for key, number in _PAIR.findall(text):
        key = key.strip().upper()
        if key not in EFFECT_NAMES:
            raise ValueError(f"{source}, '{name}': unknown effect '{key}'. "
                             f"Use one of {', '.join(EFFECT_NAMES)}")
        value = float(number)
        if key in ("PRIMARY", "SECONDARY", "TERTIARY", "RESEARCH"):
            effects.production[BuildingCategory[key]] = value
        elif key == "ALL":
            effects.production["ALL"] = value
        elif key == "MANPOWER":
            effects.manpower = int(value)
        elif key == "TECH":
            effects.tech = int(value)
        elif key == "SABOTAGE":
            effects.sabotage = value > 0
        else:
            setattr(effects, key.lower(), value)
    return effects


def load_effects() -> dict[BuildingType, Effects]:
    effects: dict[BuildingType, Effects] = {}
    with open(magnificent_path, encoding="utf-8") as file:
        for row in csv.DictReader(file, skipinitialspace=True):
            name = row["Name"].strip()
            try:
                member = GameBuildingTypes[name.upper().replace(" ", "_").replace("-", "_")]
            except KeyError:
                raise ValueError(f"magnificent.csv: unknown building '{name}'") from None
            building_type = BUILDINGS[member]
            if not building_type.is_magnificent:
                raise ValueError(f"magnificent.csv: '{name}' isn't MAGNIFICENT in buildings.csv")
            effects[building_type] = parse_effects(row["Effects"] or "", name)
    missing = [t.name for t in BUILDINGS.values() if t.is_magnificent and t not in effects]
    if missing:
        raise ValueError(f"magnificent.csv is missing: {missing}")
    return effects


EFFECTS = load_effects()

MAGNIFICENT_TYPES: list[BuildingType] = [t for t in BUILDINGS.values() if t.is_magnificent]


# Cache of effects_of: {id(company): (GENERATION, plots, Effects)}. Game
# increases GENERATION whenever a magnificent building may have changed (every
# turn), so a cached value is only used within the same turn
GENERATION = 0
_cache: dict = {}


def effects_of(company) -> Effects:
    """Boosts a company gets from its finished magnificent buildings."""
    key = (GENERATION, len(company.plots))
    cached = _cache.get(id(company))
    if cached is not None and cached[0] == key and cached[1] is company:
        return cached[2]
    total = _effects_of(company)
    _cache[id(company)] = (key, company, total)
    return total


def _effects_of(company) -> Effects:
    total = Effects()
    for plot in company.plots:
        for building in plot.buildings:
            if building.building_type.is_magnificent and not building.under_construction:
                total.add(EFFECTS[building.building_type])
    return total


def materials_value(market, building_type: BuildingType) -> int:
    return sum(market.price(g) * n for g, n in building_type.materials)


def sabotage_cost(market, building_type: BuildingType) -> int:
    return max(1, round(materials_value(market, building_type) * SABOTAGE_COST_SHARE))


def protection_cost(market, building_type: BuildingType, level: int) -> int | None:
    """What buying protection level `level` + 1 costs (None at the maximum)."""
    if level >= MAX_PROTECTION:
        return None
    return round(materials_value(market, building_type) * PROTECTION_COST_SHARES[level])


def sabotage_chance(protection: int, defense: float) -> float:
    """Chance that a sabotage succeeds against a building with this
    protection level, owned by a company with this defense."""
    return PROTECTION_CHANCES[min(protection, MAX_PROTECTION)] * (1 - defense)


# ---------- When each one appears (set by Game for each game) ----------

# They appear one by one, the cheapest first: one every (rounds of the game
# / APPEAR_DIVISOR) rounds. Each one's price is set when it appears, as a
# part of the average heritage of the companies at that moment: the first
# one FIRST_COST_SHARE, the last one LAST_COST_SHARE (in between, evenly).
# Its outputs grow with its price, so it pays back the same
APPEAR_DIVISOR = 10
FIRST_COST_SHARE = 0.5
LAST_COST_SHARE = 1.5

# Magnificent buildings in this game, in order of appearance, and the round
# each one appears in (see Game._setup_magnificent)
SCHEDULE: list[tuple[int, BuildingType]] = []
APPEARED: set = set()


def schedule(enabled: list[BuildingType], max_rounds: int) -> list[tuple[int, BuildingType]]:
    """Rounds when the enabled magnificent buildings appear, cheapest first."""
    interval = max(1, max_rounds // APPEAR_DIVISOR)
    by_cost = sorted(enabled, key=lambda t: sum(g.good.base_price * n for g, n in t.base_materials))
    return [(interval * (i + 1), t) for i, t in enumerate(by_cost)]


def appears_in(building_type: BuildingType) -> int | None:
    """Round it appears in, or None if it isn't in this game."""
    for round_, t in SCHEDULE:
        if t is building_type:
            return round_
    return None


def cost_share(building_type: BuildingType) -> float:
    """Its price, as a part of the average heritage when it appears."""
    order = [t for _, t in SCHEDULE]
    if len(order) <= 1:
        return FIRST_COST_SHARE
    i = order.index(building_type)
    return FIRST_COST_SHARE + (LAST_COST_SHARE - FIRST_COST_SHARE) * i / (len(order) - 1)


@dataclass
class Threat:
    """A sabotage being prepared against a magnificent building."""
    saboteur: object      # Company
    finish_round: int     # resolved at the end of the saboteur's turn that round
