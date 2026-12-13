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


class PlotFeature:
    def __init__(self, name: str, chance: float, value: int,
                 boosts: dict[GameBuildingTypes, float]) -> None:
        self.name = name
        self.chance = chance    # probability (0-1) that a new plot has it
        self.value = value      # extra price it adds to the plot
        self.boosts = boosts    # {building: +bonus}, e.g. {CROPS: 0.5} = +50%

    def boost_for(self, building_type: BuildingType) -> float:
        return sum(bonus for member, bonus in self.boosts.items() if member.building is building_type)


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
                int(row["Value"]),
                _parse_boosts(row["Boosts"], name),
            ))
    return features


FEATURES = load_features()


def random_features(rng: random.Random) -> list[PlotFeature]:
    """Features for a new plot: each one appears with its own chance."""
    return [f for f in FEATURES if rng.random() < f.chance]
