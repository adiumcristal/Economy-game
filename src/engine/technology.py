"""Technology tree (info_sheets/technologies.csv).

- Every company starts with only STARTING_BUILDINGS and STARTING_GOODS. The
  rest of the buildings (magnificent ones too) and goods are unlocked by
  technologies. A good that isn't unlocked doesn't appear in the market to
  buy and can't be mined from a plot (it can still be sold, e.g. loot).
- A technology unlocking a building also unlocks, by itself or through the
  technologies it requires, every good the building needs or makes
  (materials, required tools, inputs, outputs): checked when loading.
- Technology points: BASE_POINTS each turn, plus technologies' TECH effect,
  magnificent buildings and research buildings (Research column of
  buildings.csv). At the end of the turn they go to the technology being
  researched. Without one, they're lost. When a technology is finished, the
  points left over are kept for the next one chosen.
- Only one technology at a time. Progress isn't lost when switching.
- Researching FINAL_TECH wins the game (victory by technology).
"""

from __future__ import annotations

import csv
from enum import Enum
from functools import lru_cache

from engine.buildings import PROJECT_ROOT, BUILDINGS, BuildingType, GameBuildingTypes, REQUIRED
from engine.goods import GameGoodType
from engine.magnificent import Effects, parse_effects

technologies_path = PROJECT_ROOT / "info_sheets" / "technologies.csv"

# Technology points every company gets each turn
BASE_POINTS = 5

# Funding research: money buys extra technology points in a turn, at most
# as many as the company makes itself. Each point costs FUND_PRICE x
# FUND_GROWTH^(technologies researched) (dearer as you advance) and each
# extra point this turn a bit more than the one before (x (1 + n / FUND_STEP))
FUND_PRICE = 20_000
FUND_GROWTH = 1.12
FUND_STEP = 10


def fund_cost(researched_count: int, already: int, extra: int) -> int:
    """What `extra` more funded points cost, after `already` this turn."""
    price = FUND_PRICE * FUND_GROWTH ** researched_count

    def total(n: int) -> float:
        return price * (n + n * n / (2 * FUND_STEP))
    return round(total(already + extra) - total(already))


# Researching this one wins the game
FINAL_TECH = "Technological Singularity"

STARTING_BUILDINGS = [GameBuildingTypes.CROPS, GameBuildingTypes.FARM,
                      GameBuildingTypes.SAWMILL, GameBuildingTypes.MINE]
STARTING_GOODS = [GameGoodType.WOOD, GameGoodType.ROCK, GameGoodType.PLANKS,
                  GameGoodType.FOOD, GameGoodType.WHEAT, GameGoodType.COW]


class Era(Enum):
    ANCIENT = "Ancient Age"
    MEDIEVAL = "Medieval Age"
    MODERN = "Modern Age"
    CONTEMPORARY = "Contemporary Age"
    DIGITAL = "Digital Age"

    @property
    def label(self) -> str:
        return self.value


class Technology:
    def __init__(self, name: str, era: Era, cost: int, requires: list[str],
                 buildings: list[BuildingType], goods: list[GameGoodType], effects: Effects) -> None:
        self.name = name
        self.era = era
        self.base_cost = cost
        self.cost = cost              # in this game (see set_cost_factor)
        self.requires_names = requires
        self.requires: list[Technology] = []
        self.buildings = buildings
        self.goods = goods
        self.effects = effects

    def __reduce__(self):
        return (technology_named, (self.name,))   # saved by name

    @property
    def is_final(self) -> bool:
        return self.name == FINAL_TECH

    def __repr__(self) -> str:
        return f"Technology({self.name})"

    def describe(self) -> list[str]:
        """What it gives, in words."""
        lines = []
        if self.buildings:
            lines.append("Buildings: " + ", ".join(b.name for b in self.buildings))
        if self.goods:
            lines.append("Goods: " + ", ".join(g.good.name for g in self.goods))
        lines += self.effects.describe()
        if self.is_final:
            lines.append("Wins the game (victory by technology)")
        return lines


def technology_named(name: str) -> "Technology":
    """The Technology with this name (loading saved games)."""
    return BY_NAME[name]


def _split(text: str) -> list[str]:
    return [part.strip() for part in (text or "").split(";") if part.strip()]


def _building(name: str, tech: str) -> BuildingType:
    try:
        return GameBuildingTypes[name.upper().replace(" ", "_").replace("-", "_")].building
    except KeyError:
        raise ValueError(f"technologies.csv, '{tech}': unknown building '{name}'") from None


def _good(name: str, tech: str) -> GameGoodType:
    try:
        return GameGoodType[name.upper().replace(" ", "_")]
    except KeyError:
        raise ValueError(f"technologies.csv, '{tech}': unknown good '{name}'") from None


def load_technologies() -> list[Technology]:
    techs: list[Technology] = []
    with open(technologies_path, encoding="utf-8") as file:
        for row in csv.DictReader(file, skipinitialspace=True):
            name = row["Name"].strip()
            try:
                era = Era[row["Era"].strip().upper()]
            except KeyError:
                raise ValueError(f"technologies.csv, '{name}': unknown era '{row['Era']}'") from None
            techs.append(Technology(
                name, era, int(row["Cost"]), _split(row["Requires"]),
                [_building(b, name) for b in _split(row["Buildings"])],
                [_good(g, name) for g in _split(row["Goods"])],
                parse_effects(row["Effects"] or "", name, "technologies.csv"),
            ))
    by_name = {t.name: t for t in techs}
    for tech in techs:
        for required in tech.requires_names:
            if required not in by_name:
                raise ValueError(f"technologies.csv, '{tech.name}': unknown technology '{required}'")
            tech.requires.append(by_name[required])
    _check(techs)
    return techs


def ancestors(tech: Technology) -> set[Technology]:
    """Every technology needed before this one (not itself)."""
    result: set[Technology] = set()
    pending = list(tech.requires)
    while pending:
        t = pending.pop()
        if t not in result:
            result.add(t)
            pending += t.requires
    return result


def building_goods(building_type: BuildingType) -> set[GameGoodType]:
    """Goods a building needs or makes (optional tools don't count)."""
    goods = {g for g, _ in building_type.materials + building_type.inputs + building_type.outputs}
    goods |= {t for t, m in building_type.tools if m == REQUIRED}
    return goods


def _check(techs: list[Technology]) -> None:
    order = list(Era)
    for tech in techs:
        if tech in ancestors(tech):
            raise ValueError(f"technologies.csv: '{tech.name}' requires itself")
        for required in tech.requires:
            if order.index(required.era) > order.index(tech.era):
                raise ValueError(f"technologies.csv: '{tech.name}' requires '{required.name}', of a later era")
    # Every building and good is unlocked once (or from the start)
    starting_buildings = {m.building for m in STARTING_BUILDINGS}
    seen_buildings: dict = {b: "the start" for b in starting_buildings}
    seen_goods: dict = {g: "the start" for g in STARTING_GOODS}
    for tech in techs:
        for b in tech.buildings:
            if b in seen_buildings:
                raise ValueError(f"technologies.csv: {b.name} is unlocked by {seen_buildings[b]} and by {tech.name}")
            seen_buildings[b] = tech.name
        for g in tech.goods:
            if g in seen_goods:
                raise ValueError(f"technologies.csv: {g.name} is unlocked by {seen_goods[g]} and by {tech.name}")
            seen_goods[g] = tech.name
    missing = [b.name for b in BUILDINGS.values() if b not in seen_buildings]
    if missing:
        raise ValueError(f"technologies.csv: no technology unlocks {missing}")
    missing = [g.name for g in GameGoodType if g not in seen_goods]
    if missing:
        raise ValueError(f"technologies.csv: no technology unlocks {missing}")
    # A building's goods are unlocked with it or before
    for b in starting_buildings:
        if not building_goods(b) <= set(STARTING_GOODS):
            raise ValueError(f"{b.name} is unlocked from the start, but not all its goods are")
    for tech in techs:
        known = set(STARTING_GOODS).union(*(t.goods for t in ancestors(tech) | {tech}))
        for b in tech.buildings:
            lacking = building_goods(b) - known
            if lacking:
                raise ValueError(f"technologies.csv: '{tech.name}' unlocks {b.name}, but it needs "
                                 f"{[g.name for g in lacking]}, unlocked later (or never) on its path")
    if FINAL_TECH not in {t.name for t in techs}:
        raise ValueError(f"technologies.csv: the final technology '{FINAL_TECH}' is missing")


TECHNOLOGIES: list[Technology] = load_technologies()
BY_NAME: dict[str, Technology] = {t.name: t for t in TECHNOLOGIES}
FINAL: Technology = BY_NAME[FINAL_TECH]
# Who unlocks each building and good (None: from the start)
BUILDING_TECH: dict[BuildingType, Technology] = {b: t for t in TECHNOLOGIES for b in t.buildings}
GOOD_TECH: dict[GameGoodType, Technology] = {g: t for t in TECHNOLOGIES for g in t.goods}
# Technologies needed to win: the final one and everything it requires
VICTORY_PATH: set[Technology] = ancestors(FINAL) | {FINAL}


# Later buildings cost much more and produce much more: the buildings a
# technology unlocks get their materials, inputs and outputs x this (by the
# technology's era) and their manpower x its square root (else they'd need
# many turns of manpower). Their size doesn't change, so later buildings
# make much more of their space. Research buildings (already tiered) and
# magnificent ones (scaled when they appear) aren't changed.
ERA_SCALE = {Era.ANCIENT: 1, Era.MEDIEVAL: 2, Era.MODERN: 4, Era.CONTEMPORARY: 8, Era.DIGITAL: 16}


def _scale_late_buildings() -> None:
    from engine.buildings import BuildingCategory
    for tech in TECHNOLOGIES:
        factor = ERA_SCALE[tech.era]
        for b in tech.buildings:
            if factor == 1 or b.is_magnificent or b.category is BuildingCategory.RESEARCH or b.era_scale != 1:
                continue
            b.era_scale = factor
            b.base_materials = [(g, n * factor) for g, n in b.base_materials]
            b.materials = list(b.base_materials)
            b.base_manpower = b.manpower = round(b.base_manpower * factor ** 0.5)
            b.inputs = [(g, n * factor) for g, n in b.inputs]
            b.base_outputs = [(g, n * factor) for g, n in b.base_outputs]
            b.outputs = list(b.base_outputs)


_scale_late_buildings()


def set_cost_factor(factor: float) -> None:
    """Costs of this game: shorter games have a cheaper tree."""
    for tech in TECHNOLOGIES:
        tech.cost = max(1, round(tech.base_cost * factor))


@lru_cache(maxsize=4096)
def _unlocked(researched: frozenset) -> tuple[frozenset, frozenset, Effects]:
    goods = set(STARTING_GOODS)
    buildings = {m.building for m in STARTING_BUILDINGS}
    effects = Effects()
    # Always in the same order (sums of decimals depend on it)
    for tech in sorted(researched, key=TECHNOLOGIES.index):
        goods.update(tech.goods)
        buildings.update(tech.buildings)
        effects.add(tech.effects)
    return frozenset(goods), frozenset(buildings), effects


def unlocked(researched) -> tuple[frozenset, frozenset, Effects]:
    """(goods, buildings, effects) of a set of researched technologies."""
    return _unlocked(frozenset(researched))


def available(researched) -> list[Technology]:
    """Technologies that can be researched now (not researched, requirements met)."""
    return [t for t in TECHNOLOGIES if t not in researched and all(r in researched for r in t.requires)]


def victory_progress(researched, progress: dict) -> float:
    """Part (0-1) of the points needed to win by technology already spent."""
    total = sum(t.cost for t in VICTORY_PATH)
    done = sum(t.cost if t in researched else min(t.cost, progress.get(t, 0)) for t in VICTORY_PATH)
    return done / total if total else 0.0
