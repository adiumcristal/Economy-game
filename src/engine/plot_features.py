"""Plot features (river, forest, mountains...). Data comes from
plot_features.csv.

Each feature gives some buildings a production bonus on that plot, e.g.
a River gives Crops +50%. The bonuses of a plot's features add up, and are
added to the bonus of the building's level.

Unlike goods or buildings, features don't need an Enum: nothing in the code
refers to a specific feature, so a new row in the CSV is enough.
"""

from __future__ import annotations

import csv
import random
import re
from pathlib import Path

from engine.buildings import BuildingType, GameBuildingTypes

PROJECT_ROOT = Path(__file__).resolve().parents[2]
features_path = PROJECT_ROOT / "info_sheets" / "plot_features.csv"


# A feature is worth the extra profit it gives its best building during
# this many turns (about what a building takes to pay itself back)
FEATURE_VALUE_TURNS = 10


def _base_profit(building_type: BuildingType) -> float:
    """Profit per turn of a level 1 building at base prices."""
    outputs = sum(g.good.base_price * n for g, n in building_type.outputs)
    inputs = sum(g.good.base_price * n for g, n in building_type.inputs)
    return outputs - inputs


class PlotFeature:
    def __init__(self, name: str, chance: float,
                 boosts: dict[GameBuildingTypes, float]) -> None:
        self.name = name
        self.chance = chance    # probability (0-1) that a new plot has it
        self.boosts = boosts    # {building: +bonus}, e.g. {CROPS: 0.5} = +50%
        # The same by BuildingType, for boost_for (asked for all the time)
        self._by_type = {member.building: bonus for member, bonus in boosts.items()}

    def __reduce__(self):
        return (feature_named, (self.name,))   # saved by name

    def boost_for(self, building_type: BuildingType) -> float:
        return self._by_type.get(building_type, 0)

    @property
    def value(self) -> int:
        """Extra price it adds to a plot: what it's really worth, i.e. the
        extra profit it gives its best building, for FEATURE_VALUE_TURNS
        turns. Calculated from the bonuses, so it follows the CSVs."""
        # Later buildings make much more (era scale), but they're locked
        # at the start: count them as at the start, so a plot isn't priced
        # for a building nobody can build yet
        best = max((bonus * _base_profit(member.building) / member.building.era_scale
                    for member, bonus in self.boosts.items()), default=0)
        return round(best * FEATURE_VALUE_TURNS / 1000) * 1000  # rounded to thousands


# One "(BUILDING, number)" pair, e.g. "(CROPS, 0.5)"
_PAIR = re.compile(r"\(\s*([A-Za-z_ ]+?)\s*,\s*(\d+(?:\.\d+)?)\s*\)")


def _parse_boosts(text: str, feature: str) -> dict[GameBuildingTypes, float]:
    boosts: dict[GameBuildingTypes, float] = {}
    for name, number in _PAIR.findall(text or ""):
        key = name.strip().upper().replace(" ", "_")
        try:
            boosts[GameBuildingTypes[key]] = float(number)
        except KeyError:
            raise ValueError(
                f"plot_features.csv, feature '{feature}': unknown building '{name}'"
            ) from None
    return boosts


def load_features(path: Path = features_path) -> list[PlotFeature]:
    features = []
    with open(path, "r", encoding="utf-8") as file:
        for row in csv.DictReader(file, skipinitialspace=True):
            name = row["Name"].strip()
            features.append(PlotFeature(
                name,
                float(row["Chance"]),
                _parse_boosts(row["Boosts"], name),
            ))
    return features


FEATURES = load_features()


def random_features(rng: random.Random) -> list[PlotFeature]:
    """Features for a new plot: each one appears with its own chance."""
    return [f for f in FEATURES if rng.random() < f.chance]


def feature_named(name: str) -> "PlotFeature":
    """The PlotFeature with this name (loading saved games)."""
    for feature in FEATURES:
        if feature.name == name:
            return feature
    raise ValueError(f"Unknown plot feature '{name}' in the saved game")
