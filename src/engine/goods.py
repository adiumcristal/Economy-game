from enum import Enum, auto
from pathlib import Path
import csv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
goods_path = PROJECT_ROOT / "info_sheets" / "goods.csv"

class GoodType(Enum):
    """Defines the difference between a capital good and a consumer good
    (consumer goods can only be bought and sold, while capital goods can also
    be used to produce other goods).
    """

    CAPITAL = auto()
    CONSUMER = auto()


class Good:
    """Defines the types of goods of the game."""

    def __init__(self, name: str, base_price: int, good_type: GoodType, size: int = 0) -> None:
        self.name: str = name
        self.base_price: int = base_price
        self.good_type: GoodType = good_type
        self.size: int = size


class GameGoodType(Enum):
    """The goods the game has. Data (price, type...) comes from goods.csv."""

    # Members are only ever compared by identity: the default object hash
    # (in C) is much faster than Enum's (in Python), and goods are dict keys
    # everywhere (inventories, prices...)
    __hash__ = object.__hash__

    IRON = auto()
    COPPER = auto()
    DIAMOND = auto()
    COW = auto()
    WOOD = auto()
    ROCK = auto()
    DRILL = auto()
    FOOD = auto()
    STEEL = auto()
    COAL = auto()
    GOLD = auto()
    PLANKS = auto()
    SAND = auto()
    GLASS = auto()
    FISH = auto()
    MEAT = auto()
    LEATHER = auto()
    CLOTHES = auto()
    WHEAT = auto()
    BREAD = auto()
    FURNITURE = auto()
    JEWELRY = auto()
    ELECTRONICS = auto()
    MEDICINE = auto()
    WATCHES = auto()
    PAPER = auto()
    BOOKS = auto()
    BEER = auto()
    CHEMICALS = auto()
    OIL = auto()
    PLASTIC = auto()
    SOFTWARE = auto()
    WINE = auto()
    COTTON = auto()
    FABRIC = auto()
    CEMENT = auto()
    CARS = auto()
    ROBOTS = auto()

    @property
    def good(self) -> Good:
        return GOODS[self]


def load_goods() -> dict[GameGoodType, Good]:
    goods: dict[GameGoodType, Good] = {}
    with open(goods_path, "r", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            member = GameGoodType[row["Name"].upper().replace(" ", "_")]
            goods[member] = Good(row["Name"], int(row["Price"]), GoodType[row["Type"]])

    missing = set(GameGoodType) - goods.keys()
    if missing:
        raise ValueError(f"goods.csv is missing: {[m.name for m in missing]}")
    return goods


GOODS = load_goods()
