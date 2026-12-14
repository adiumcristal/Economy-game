"""Balance report: how profitable each building, upgrade and mined resource is.

Run it from the project root after changing the CSVs in info_sheets/:

    python tools/balance.py            # manpower valued at 2500 € per point
    python tools/balance.py 3000       # or another value

"Payback" = turns a building (or an upgrade) needs to pay back what it
costs, at base prices: cost / profit per turn. The cost counts its
materials, its manpower (valued in €) and the plot space it takes (a plot
costs 40 000 € per unit of size). A balanced game has similar paybacks for
every building (about 10-14 turns), and each upgrade worse than the
previous one: upgrades are only worth it on plots that boost the building.
"""

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from engine.buildings import (BUILDINGS, MAX_LEVEL, REQUIRED, Building,  # noqa: E402
                              upgrade_type)
from engine.resources import RESOURCES  # noqa: E402
from engine.plot_features import FEATURES, FEATURE_VALUE_TURNS, _base_profit  # noqa: E402
from engine.plots import Plot  # noqa: E402

MP_VALUE = int(sys.argv[1]) if len(sys.argv) > 1 else 2500   # € per manpower point
SPACE_VALUE = 40_000                                         # € per plot space unit


def price(good) -> int:
    return good.good.base_price


def value(goods) -> int:
    return sum(price(g) * n for g, n in goods)


def profit(building_type, level: int, boost: float = 0.0) -> int:
    return (value(Building.output_at(building_type, level, boost))
            - value(Building.inputs_at(building_type, level)))


def build_cost(building_type) -> int:
    return (value(building_type.materials) + building_type.manpower * MP_VALUE
            + building_type.size * SPACE_VALUE)


def upgrade_cost(building_type, to_level: int) -> int:
    u = upgrade_type(building_type, to_level)
    return value(u.materials) + u.manpower * MP_VALUE + math.ceil(building_type.size / 2) * SPACE_VALUE


def payback(cost: float, gain: float) -> str:
    return f"{cost / gain:5.1f}" if gain > 0 else "  ---"


print(f"Manpower valued at {MP_VALUE} €, space at {SPACE_VALUE} €/unit\n")
print("BUILDINGS: turns to pay back the building, and each upgrade")
print("(\"best plot\" = a plot with every feature that boosts that building)\n")
header = f"{'Building':20} {'size':>4} {'profit':>9} {'/space':>7} {'build':>6}"
for level in range(2, MAX_LEVEL + 1):
    header += f" {'up→' + str(level):>6}"
header += "   | best plot: bonus" + "".join(f" {'up→' + str(lv):>6}" for lv in range(2, MAX_LEVEL + 1))
print(header)

rows = []
for b in BUILDINGS.values():
    base_profit = profit(b, 1)
    # The best a plot can do for it: all the features that boost it
    best = sum(f.boost_for(b) for f in FEATURES)
    line = (f"{b.name:20.20} {b.size:>4} {round(base_profit):>9,} {round(base_profit / b.size):>7,} "
            f"{payback(build_cost(b), base_profit):>6}")
    if b.is_magnificent:
        # Can't be upgraded; its boosts aren't counted in the profit
        rows.append((1000 + build_cost(b) / base_profit, line + "   (magnificent: no upgrades, + its boosts)"))
        continue
    for level in range(2, MAX_LEVEL + 1):
        gain = profit(b, level) - profit(b, level - 1)
        line += f" {payback(upgrade_cost(b, level), gain):>6}"
    line += f"   |             {'+' + str(round(best * 100)) + '%' if best else 'none':>5}"
    for level in range(2, MAX_LEVEL + 1):
        if not best:
            line += f" {'':>6}"
            continue
        gain = profit(b, level, best) - profit(b, level - 1, best)
        line += f" {payback(upgrade_cost(b, level), gain):>6}"
    rows.append((build_cost(b) / base_profit if base_profit > 0 else 999, line))
for _, line in sorted(rows):
    print(line)

print("\nMINING: € earned per manpower point")
print(f"{'Resource':12} {'good':8} {'price':>8} {'mp/unit':>7} {'€ per mp':>9}  tools")
for r in RESOURCES.values():
    tools = ", ".join(f"{t.name} {'INF' if m == REQUIRED else m}" for t, m in r.tools) or "-"
    print(f"{r.name:12} {r.good.name:8} {price(r.good):>8,} {r.manpower:>7} "
          f"{price(r.good) / max(1, r.manpower):>9,.0f}  {tools}")

print("\nPLOTS: price = base + size + 25% of resources + what each feature is worth")
print(f"Base {Plot.BASE_PRICE:,} €, {Plot.PRICE_PER_SIZE:,} € per unit of size, "
      f"resources at {round(Plot.RESOURCE_SHARE * 100)}% of their goods' value")
for size in (4, 10, 25, 50):
    price_ = Plot.BASE_PRICE + size * Plot.PRICE_PER_SIZE
    print(f"   size {size:>2}: {price_:>10,} €  ({price_ // size:>7,} € per unit of space)")
print(f"\nFeatures: worth the extra profit of their best building for {FEATURE_VALUE_TURNS} turns")
print(f"{'Feature':13} {'value':>9}  best building (extra profit/turn)")
for f in FEATURES:
    member, bonus = max(f.boosts.items(), key=lambda mb: mb[1] * _base_profit(mb[0].building))
    extra = bonus * _base_profit(member.building)
    print(f"{f.name:13} {f.value:>9,}  {member.building.name} +{round(bonus * 100)}% (+{round(extra):,} €/turn)")

