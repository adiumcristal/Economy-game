"""Sabotage: pay to try to destroy a building of another company.

It costs SABOTAGE_COST_SHARE of the value (at market price) of everything
that went into the building (its materials and its upgrades'). With
SABOTAGE_CHANCE it succeeds: the building is destroyed and the saboteur
gets all those materials. If it fails, the money is lost.
"""

SABOTAGE_COST_SHARE = 0.30
SABOTAGE_CHANCE = 0.40
# After a sabotage, a company has to wait this many of its turns to
# sabotage again (else rich companies sabotage every turn late in the game)
SABOTAGE_COOLDOWN = 10


def sabotage_cost(market, building) -> int:
    value = building.materials_value(market)
    return max(1, round(value * SABOTAGE_COST_SHARE))


def sabotage_loot(building):
    """What a successful sabotage gets: all the building's materials."""
    return building.materials_spent()
