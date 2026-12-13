from enum import Enum

from engine.goods import GameGoodType
from engine.buildings import parse_tools_cell


class ResourceType:
    """Defines the type of resources."""

    def __init__(self, name: str, good: GameGoodType, manpower: int = 0, tools=None) -> None:
        self.name: str = name
        self.good: GameGoodType = good
        self.manpower: int = manpower  # manpower to mine one unit
        # Same format as buildings: (tool, multiplier) or (tool, REQUIRED).
        # When mining, each tool helps (or is needed for) one unit
        self.tools = tools or []


from enum import Enum, auto
from pathlib import Path
import csv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
resources_path = PROJECT_ROOT / "info_sheets" / "resources.csv"


class GameResourceTypes(Enum):
    """The resources the game has. Data comes from resources.csv."""

    IRON_ORE = auto()
    COPPER_ORE = auto()
    DIAMOND_ORE = auto()
    WILD_COW = auto()
    COAL_SEAM = auto()
    GOLD_ORE = auto()
    FOREST = auto()
    SAND_DUNES = auto()
    FISH_SHOAL = auto()

    @property
    def resource(self) -> ResourceType:
        return RESOURCES[self]


def load_resources() -> dict[GameResourceTypes, ResourceType]:
    resources: dict[GameResourceTypes, ResourceType] = {}

    with open(resources_path, "r", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            member = GameResourceTypes[
                row["Name"].upper().replace(" ", "_")
            ]

            good = GameGoodType[row["Good"].strip()]
            name = row["Name"].strip()

            resources[member] = ResourceType(
                name,
                good,
                manpower=int((row.get("Manpower") or "0").strip()),
                tools=parse_tools_cell(row.get("Tools") or "", name, "resources.csv"),
            )

    missing = set(GameResourceTypes) - resources.keys()
    if missing:
        raise ValueError(
            f"resources.csv is missing: {[m.name for m in missing]}"
        )

    return resources


RESOURCES = load_resources()


class Resource:
    """Defines the possible resources on a plot."""

    def __init__(self, resource_type: GameResourceTypes, amount: int) -> None:
        self.resource_type: GameResourceTypes = resource_type
        self.amount: int = amount