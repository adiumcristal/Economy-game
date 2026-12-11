from enum import Enum


class GoodType(Enum):
    """Defines the difference between a capital good and a consumer good
    (consumer goods can only be bought and sold, while capital goods can also
    be used to produce other goods).
    """

    CAPITAL = 1
    CONSUMER = 2


class Good:
    """Defines the types of goods of the game."""

    def __init__(self, name: str, base_price: int, good_type: GoodType, size: int = 0) -> None:
        self.name: str = name
        self.base_price: int = base_price
        self.good_type: GoodType = good_type
        self.size: int = size


class GameGoodType(Enum):
    """The goods the game has. Each member's value is its Good definition."""

    IRON = Good("Iron", 50000, GoodType.CAPITAL)
    COPPER = Good("Copper", 25000, GoodType.CAPITAL)
    DIAMOND = Good("Diamond", 200000, GoodType.CAPITAL)
    COW = Good("Cow", 100000, GoodType.CAPITAL)
