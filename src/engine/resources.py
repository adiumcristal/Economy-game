from enum import Enum

from engine.goods import GameGoodType


class ResourceType:
    """Defines the type of resources."""

    def __init__(self, name: str, good: GameGoodType) -> None:
        self.name: str = name
        self.good: GameGoodType = good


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

            resources[member] = ResourceType(
                row["Name"],
                good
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