"""Money over time: interest, loans, maintenance, economies of scale and
taxes. Together they make a slow snowball: the rich get a bit richer
(interest, scale), the indebted can sink (loans, maintenance, the bank
seizing plots), and the leader is slowed down (progressive tax).

All of it happens at the end of each company's turn (see Game._finance),
except maintenance, paid by each building when it produces (Game._produce).
"""

from __future__ import annotations

# Interest the bank pays on money (per round)
CASH_RATE = 0.003

# Loans: up to LOAN_SHARE of your heritage (without shares), paying
# LOAN_RATE per round. If the debt grows above SEIZE_SHARE of what you
# own, the bank sells your plots (with their buildings) to pay it
LOAN_SHARE = 0.5
LOAN_RATE = 0.015
SEIZE_SHARE = 0.8
# The bank sells seized plots for this part of what they're worth
SEIZE_VALUE = 0.6

# Maintenance: every finished building costs this part of the value of its
# materials per round. Without the money, it doesn't produce that turn
MAINTENANCE_RATE = 0.004

# Economies of scale: each extra building of the same type adds this much
# production to all of them, up to SCALE_MAX
SCALE_PER_BUILDING = 0.03
SCALE_MAX = 0.30

# Progressive tax: each round a company pays TAX_RATE x (its share of all the
# heritage) of its own heritage. Who has 25% of everything pays 0.25% per
# round; who has 5%, only 0.05%
TAX_RATE = 0.010


_counts: dict = {}  # {id(company): (key, company, {building type: finished ones})}


def scale_bonus(company, building_type) -> float:
    """Production bonus for having several buildings of this type."""
    from engine import magnificent
    # Game increases GENERATION whenever buildings may have changed (every
    # turn and after applying a turn's actions)
    key = (magnificent.GENERATION, len(company.plots))
    cached = _counts.get(id(company))
    if cached is None or cached[0] != key or cached[1] is not company:
        counts: dict = {}
        for p in company.plots:
            for b in p.buildings:
                if not b.under_construction:
                    counts[b.building_type] = counts.get(b.building_type, 0) + 1
        cached = (key, company, counts)
        _counts[id(company)] = cached
    n = cached[2].get(building_type, 0)
    return min(SCALE_MAX, SCALE_PER_BUILDING * max(0, n - 1))


def maintenance(market, building) -> int:
    """What a building costs to keep each round."""
    return round(building.materials_value(market) * MAINTENANCE_RATE)
