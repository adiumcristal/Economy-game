from enum import Enum, auto
from pathlib import Path
import csv
import math
import re

from engine.goods import GameGoodType

PROJECT_ROOT = Path(__file__).resolve().parents[2]
buildings_path = PROJECT_ROOT / "info_sheets" / "buildings.csv"

def round_half_up(number: float) -> int:
    """Round to the nearest whole number, halves up: 2.5 -> 3, 2.4 -> 2.
    (Python's round() sends halves to the even number: round(2.5) == 2.)"""
    return math.floor(number + 0.5)


# A list of goods with amounts, as written in buildings.csv
GoodsList = list[tuple[GameGoodType, int]]

# Tools: the number isn't an amount but a manpower multiplier: with that
# tool the manpower needed is multiplied by it (0.5 = half the manpower).
# INF in the CSV becomes REQUIRED: the building can't be built without
# that tool. (REQUIRED is only a marker: don't multiply by it.)
ToolsList = list[tuple[GameGoodType, float]]
REQUIRED = math.inf


class BuildingType:
    """Defines a type of building: what it costs to build and what it produces."""

    def __init__(self, name: str, materials: GoodsList, tools: ToolsList, manpower: int,
                 inputs: GoodsList, outputs: GoodsList, size: int) -> None:
        self.name: str = name
        self.materials: GoodsList = materials  # spent to build it
        self.tools: ToolsList = tools          # (tool, manpower multiplier or REQUIRED)
        self.manpower: int = manpower
        self.inputs: GoodsList = inputs        # consumed when producing
        self.outputs: GoodsList = outputs      # produced
        self.size: int = size

    def manpower_with(self, tool: GameGoodType) -> int:
        """Manpower needed when using this tool, as a whole number.
        Without the tool's multiplier (or for a REQUIRED tool) it's the
        normal manpower."""
        for good, multiplier in self.tools:
            if good is tool and multiplier != REQUIRED:
                return round_half_up(self.manpower * multiplier)
        return self.manpower

    def manpower_needed(self, tools_owned: "dict[GameGoodType, int]") -> int | None:
        """Manpower to build it with the tools in `tools_owned` (an inventory).
        Uses the best tool owned (the lowest multiplier); tools aren't spent.
        Returns None if a REQUIRED tool is missing (it can't be built)."""
        if any(tools_owned.get(tool, 0) <= 0 for tool in self.required_tools):
            return None
        owned = [tool for tool, multiplier in self.tools
                 if multiplier != REQUIRED and tools_owned.get(tool, 0) > 0]
        if not owned:
            return self.manpower
        return min(self.manpower_with(tool) for tool in owned)

    @property
    def required_tools(self) -> list[GameGoodType]:
        """Tools without which the building can't be built (INF in the CSV)."""
        return [tool for tool, multiplier in self.tools if multiplier == REQUIRED]


class GameBuildingTypes(Enum):
    """The buildings the game has. Data comes from buildings.csv."""

    CROPS = auto()
    MINE = auto()
    STEEL_FACTORY = auto()
    SAWMILL = auto()
    FARM = auto()
    BAKERY = auto()
    RANCH = auto()
    FISHERY = auto()
    COAL_MINE = auto()
    GLASSWORKS = auto()
    TAILOR = auto()
    CARPENTER = auto()
    JEWELER = auto()
    TOOL_FACTORY = auto()
    # Compact: little space, very expensive (for when there's no space left)
    VERTICAL_FARM = auto()
    ELECTRONICS_FACTORY = auto()
    PHARMA_LAB = auto()
    WATCHMAKER = auto()

    @property
    def building(self) -> BuildingType:
        return BUILDINGS[self]


# Which CSV is being read, for error messages (resources.py changes it)
_source = "buildings.csv"


def parse_tools_cell(text: str, name: str, source: str) -> "ToolsList":
    """Read a Tools cell (same format as buildings.csv) from another CSV."""
    global _source
    _source = source
    try:
        return _parse_tools(text, name)
    finally:
        _source = "buildings.csv"


# One "(GOOD, number)" pair, e.g. "(WOOD, 4)" or, for tools, "(DRILL, 0.5)"
# or "(DRILL, INF)"
_PAIR = re.compile(r"\(\s*([A-Za-z_ ]+?)\s*,\s*(\d+(?:\.\d+)?|INF)\s*\)", re.IGNORECASE)


def _parse_pairs(text: str, building: str, column: str) -> list[tuple[GameGoodType, str]]:
    """Turn "[(WOOD, 4), (ROCK, INF)]" into [(GameGoodType.WOOD, "4"), (GameGoodType.ROCK, "INF")].
    The numbers are left as text: each column decides what they mean.
    An empty cell means an empty list."""
    text = text.strip()
    if text in ("", "[]"):
        return []

    where = f"{_source}, '{building}', column '{column}'"
    expected = "Expected something like [(WOOD, 4), (ROCK, 2)]"

    if not (text.startswith("[") and text.endswith("]")):
        raise ValueError(f"{where}: '{text}' must be between [ ]. {expected}")

    pairs = _PAIR.findall(text)
    # Whatever isn't a "(GOOD, amount)" pair must be only commas and spaces;
    # otherwise something is badly written, e.g. "[WOOD, 2]" (no parentheses)
    leftover = _PAIR.sub("", text[1:-1]).replace(",", "").strip()
    if not pairs or leftover:
        raise ValueError(f"{where}: can't read '{text}'. {expected}")

    goods: list[tuple[GameGoodType, str]] = []
    for good_name, number in pairs:
        key = good_name.strip().upper().replace(" ", "_")
        try:
            good = GameGoodType[key]
        except KeyError:
            raise ValueError(
                f"{where}: unknown good '{good_name}'. "
                f"Add it to goods.csv and GameGoodType, or fix the name."
            ) from None
        goods.append((good, number.upper()))
    return goods


def _parse_goods_list(text: str, building: str, column: str) -> GoodsList:
    """Materials, inputs, outputs: the numbers are amounts."""
    goods: GoodsList = []
    for good, number in _parse_pairs(text, building, column):
        if number == "INF" or "." in number:
            raise ValueError(
                f"{_source}, '{building}', column '{column}': "
                f"the amount of {good.name} must be a whole number "
                f"(INF and decimals are only allowed in Tools)"
            )
        goods.append((good, int(number)))
    return goods


def _parse_tools(text: str, building: str) -> ToolsList:
    """Tools: the number multiplies the manpower; INF means the tool is required."""
    tools: ToolsList = []
    for good, number in _parse_pairs(text, building, "Tools"):
        if number == "INF":
            tools.append((good, REQUIRED))
            continue
        multiplier = float(number)
        if multiplier <= 0:
            raise ValueError(
                f"{_source}, '{building}', column 'Tools': "
                f"the multiplier of {good.name} must be greater than 0 (or INF)"
            )
        tools.append((good, multiplier))
    return tools


def _parse_int(text: str, building: str, column: str) -> int:
    try:
        return int(text.strip())
    except ValueError:
        raise ValueError(
            f"{_source}, '{building}', column '{column}': "
            f"'{text}' must be a whole number"
        ) from None


def load_buildings(path: Path = buildings_path) -> dict[GameBuildingTypes, BuildingType]:
    buildings: dict[GameBuildingTypes, BuildingType] = {}

    # skipinitialspace: ignores the spaces after commas, also in the header
    # ("Name, Materials, Tools" works the same as "Name,Materials,Tools")
    with open(path, "r", encoding="utf-8") as file:
        for row in csv.DictReader(file, skipinitialspace=True):
            name = row["Name"].strip()
            try:
                member = GameBuildingTypes[name.upper().replace(" ", "_")]
            except KeyError:
                raise ValueError(
                    f"buildings.csv: unknown building '{name}'. Add it to GameBuildingTypes."
                ) from None

            buildings[member] = BuildingType(
                name=name,
                materials=_parse_goods_list(row["Materials"] or "", name, "Materials"),
                tools=_parse_tools(row["Tools"] or "", name),
                manpower=_parse_int(row["Manpower"] or "", name, "Manpower"),
                inputs=_parse_goods_list(row["Inputs"] or "", name, "Inputs"),
                outputs=_parse_goods_list(row["Outputs"] or "", name, "Outputs"),
                size=_parse_int(row["Size"] or "", name, "Size"),
            )

    missing = set(GameBuildingTypes) - buildings.keys()
    if missing:
        raise ValueError(f"buildings.csv is missing: {[m.name for m in missing]}")

    return buildings


BUILDINGS = load_buildings()


MAX_LEVEL = 4               # level 1 + 3 upgrades
# Each upgrade takes half the building's size (rounded up) of extra space.

# Size of the building at each level: it multiplies its outputs AND its
# inputs (an upgrade makes the whole building bigger). Each upgrade adds
# less than the previous one: +0.5, +0.4, +0.3
LEVEL_MULTIPLIERS = {1: 1.0, 2: 1.5, 3: 1.9, 4: 2.2}

# What upgrading TO a level costs, as a part of what building it costs
# (materials and manpower). Each upgrade costs more than the previous one.
# Together with the smaller gains, each upgrade pays off worse than the
# previous one: it's only worth it on a good plot (features multiply it)
UPGRADE_COST_FACTORS = {2: 0.6, 3: 0.8, 4: 1.0}


def output_multiplier(level: int) -> float:
    """Level 1: ×1, level 2: ×1.5, level 3: ×1.9, level 4: ×2.2."""
    return LEVEL_MULTIPLIERS[level]


def upgrade_type(building_type: "BuildingType", to_level: int) -> "BuildingType":
    """A BuildingType that describes the upgrade to `to_level`: same
    building, with its materials and manpower scaled by
    UPGRADE_COST_FACTORS (rounded up). The same functions that check and
    pay for a building (materials, tools, manpower) work with it."""
    factor = UPGRADE_COST_FACTORS[to_level]
    return BuildingType(
        name=building_type.name,
        materials=[(g, math.ceil(n * factor)) for g, n in building_type.materials],
        tools=building_type.tools,
        manpower=math.ceil(building_type.manpower * factor),
        inputs=building_type.inputs,
        outputs=building_type.outputs,
        size=building_type.size,
    )


class Building():
    def __init__(self, building_type:BuildingType, level:int = 1, manpower_remaining:int = 0):
        self.building_type = building_type
        self.level = level
        # Manpower still needed to finish it. While > 0 it's under
        # construction: it doesn't produce, and every turn the company's
        # manpower goes to it automatically
        self.manpower_remaining = manpower_remaining
        # Upgrade in progress: manpower still needed to reach the next level.
        # Meanwhile it keeps producing at its current level
        self.upgrade_remaining: int = 0
        self.upgrading: bool = False
        # Active: it uses inputs and produces. Inactive: it does nothing
        self.active: bool = True
        # Autosell: what it produces goes straight to the interior market
        self.autosell: bool = False
        # Decimals of production not produced/used yet: {good: 0.5}
        self.output_carry: dict = {}
        self.input_carry: dict = {}

    @staticmethod
    def take_whole(rate: float, carry: dict, good) -> int:
        """Whole units for this turn from a per-turn rate with decimals,
        keeping the rest in `carry` for the next turn."""
        total = rate + carry.get(good, 0.0)
        whole = math.floor(total + 1e-9)
        carry[good] = total - whole
        return whole

    @property
    def under_construction(self) -> bool:
        return self.manpower_remaining > 0

    @staticmethod
    def space_at(building_type: BuildingType, level: int) -> int:
        """Space a building takes at a level: its size + half its size
        (rounded up) for each upgrade."""
        return building_type.size + math.ceil(building_type.size / 2) * (level - 1)

    @property
    def space(self) -> int:
        """Space it takes now (an upgrade in progress already reserves it)."""
        return Building.space_at(self.building_type, self.level + (1 if self.upgrading else 0))

    def materials_spent(self) -> GoodsList:
        """All the materials that went into it: building it and every
        upgrade it has (what a successful sabotage steals)."""
        spent: dict = {}
        for good, n in self.building_type.materials:
            spent[good] = spent.get(good, 0) + n
        for level in range(2, self.level + 1):
            for good, n in upgrade_type(self.building_type, level).materials:
                spent[good] = spent.get(good, 0) + n
        return list(spent.items())

    @property
    def can_upgrade(self) -> bool:
        return not self.under_construction and not self.upgrading and self.level < MAX_LEVEL

    # Production can have decimals (1.5 clothes per turn): the whole units
    # are produced each turn and the rest is kept for the next one (see
    # Building.carry and Game._produce). So every level and bonus gives
    # exactly what it says, instead of rounding (1 × 1.5 rounding to 2).

    @staticmethod
    def output_at(building_type: BuildingType, level: int, boost: float = 0.0) -> list[tuple[GameGoodType, float]]:
        """Outputs per turn of a building type at a level (on average, may
        have decimals). `boost` is the plot's bonus (features): it
        multiplies the level's size, so upgrades are worth more on a good plot."""
        return [(good, round(amount * output_multiplier(level) * (1 + boost), 2))
                for good, amount in building_type.outputs]

    @staticmethod
    def inputs_at(building_type: BuildingType, level: int) -> list[tuple[GameGoodType, float]]:
        """Inputs per turn at a level (on average): a bigger building also uses more."""
        return [(good, round(amount * output_multiplier(level), 2))
                for good, amount in building_type.inputs]

    @property
    def real_inputs(self) -> GoodsList:
        return Building.inputs_at(self.building_type, self.level)

    @property
    def real_output(self) -> GoodsList:
        """What this building produces at its level, without plot bonuses."""
        return Building.output_at(self.building_type, self.level)

    def output_on(self, plot) -> GoodsList:
        """What it produces on that plot: level bonus + the plot's features."""
        return Building.output_at(self.building_type, self.level, plot.boost_for(self.building_type))