from enum import Enum

from engine.goods import GameGoodType


class ResourceType:
    """Defines the type of resources."""

    def __init__(self, name: str, good: GameGoodType) -> None:
        self.name: str = name
        self.good: GameGoodType = good


class GameResourceTypes(Enum):
    """The resources the game has. Each member's value is its ResourceType definition."""

    IRON_ORE = ResourceType("Iron Ore", GameGoodType.IRON)
    COPPER_ORE = ResourceType("Copper Ore", GameGoodType.COPPER)
    DIAMOND_ORE = ResourceType("Diamond Ore", GameGoodType.DIAMOND)
    WILD_COW = ResourceType("Wild Cow", GameGoodType.COW)


class Resource:
    """Defines the possible resources on a plot."""

    def __init__(self, resource_type: GameResourceTypes, amount: int) -> None:
        self.resource_type: GameResourceTypes = resource_type
        self.amount: int = amount
