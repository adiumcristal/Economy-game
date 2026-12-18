"""Simulate many bots-only games to balance the victories.

Runs games in parallel and reports how they ended: which victory, when,
and how far the investors got. Used to tune the victory conditions of each
preset (see PRESETS in src/game.py).

    .venv/bin/python tools/simulate.py --rounds 500 --games 40
    .venv/bin/python tools/simulate.py --preset 250 --games 40
    .venv/bin/python tools/simulate.py --rounds 500 --set investment_rounds=60 --set SAVE_RATIO=1.5

--set changes a GameConfig field (investment_rounds, wealth_target...) or
a tuning constant of bot.py / engine/control.py / Game (SAVE_RATIO,
TAKEOVER_PREMIUM, INVESTOR_CHANCE...) for these games only.
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))


def _apply_overrides(overrides: dict[str, float]) -> dict[str, float]:
    """Set tuning constants; returns the GameConfig fields left to set."""
    import bot
    import engine.control as control
    import game
    config_fields = {}
    for name, value in overrides.items():
        for owner in (bot, control, game.Game):
            if hasattr(owner, name):
                setattr(owner, name, value)
                break
        else:
            config_fields[name] = value
    # bot.py imports CONTROL_PERCENT by name
    bot.CONTROL_PERCENT = control.CONTROL_PERCENT
    return config_fields


def play_one(args: tuple) -> dict:
    seed, bots, level, preset, rounds, overrides = args
    import random
    random.seed(seed)
    config_fields = _apply_overrides(overrides)
    from game import Game, GameConfig, preset_config
    from engine.actions import CompanyNames
    from ui.ui_tasks import AskCompanyNames, ShowVictory

    if preset:
        config = preset_config(preset, bot_dificulty=level)
    else:
        config = GameConfig(bot_dificulty=level, max_rounds=rounds)
    for name, value in config_fields.items():
        setattr(config, name, type(getattr(config, name))(value))

    game = Game()
    result: dict = {"best_controls": 0, "best_lowest": 0, "qualified_round": None,
                    "magnificent_rounds": {}, "era_rounds": {}}  # {era: first round someone researched in it}  # {k: first round someone had k magnificent}

    class UI:
        def do_task(self, task):
            if isinstance(task, AskCompanyNames):
                return [CompanyNames([])]
            if isinstance(task, ShowVictory):
                result.update(victory=task.victory, round=min(game.round, config.max_rounds),
                              winner_investor=task.winner.strategy == "investor",
                              heritage=task.ranking[0][1]["total"])
            return []

    # Track how far the takeovers got, once per round
    check = Game._check_investment_victory

    def tracked(self):
        check(self)
        if self.turn == len(self.companies) - 1:
            control = self.control()
            for c in self.companies:
                result["best_controls"] = max(result["best_controls"], len(control.controlled[c]))
                result["best_lowest"] = max(result["best_lowest"], control.lowest_stake(c))
            for c in self.companies:
                for tech in c.researched:
                    result["era_rounds"].setdefault(tech.era.name, self.round)
            most = max(len(self.magnificent_of(c)) for c in self.companies)
            for k in range(1, most + 1):
                result["magnificent_rounds"].setdefault(k, self.round)
            if self.investment_since and result["qualified_round"] is None:
                result["qualified_round"] = self.round
    Game._check_investment_victory = tracked

    game.start_game(UI(), player_amount=0, bot_amount=bots, game_config=config)
    result["investors"] = sum(c.strategy == "investor" for c in game.companies)
    result["techs"] = sorted(len(c.researched) for c in game.companies)
    result["max_rounds"] = config.max_rounds
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--games", type=int, default=40)
    parser.add_argument("--bots", type=int, default=7)
    parser.add_argument("--level", type=int, default=3)
    parser.add_argument("--rounds", type=int, default=500)
    parser.add_argument("--preset", type=int, default=0, help="use a preset (its rounds and victories)")
    parser.add_argument("--set", action="append", default=[], metavar="NAME=VALUE")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--workers", type=int, default=os.cpu_count())
    args = parser.parse_args()

    overrides = {}
    for item in args.set:
        name, value = item.split("=")
        overrides[name] = float(value) if "." in value else int(value)

    jobs = [(args.seed * 10_000 + i, args.bots, args.level, args.preset, args.rounds, overrides)
            for i in range(args.games)]
    with ProcessPoolExecutor(args.workers) as pool:
        results = list(pool.map(play_one, jobs))

    n = len(results)
    victories = Counter(r["victory"] for r in results)
    print(f"{n} games, {args.bots} bots level {args.level}, "
          f"{results[0]['max_rounds']} rounds {overrides or ''}")
    for victory, count in victories.most_common():
        rounds = [r["round"] for r in results if r["victory"] == victory]
        print(f"  {victory:<11} {count:3} ({count * 100 // n:3}%)  rounds: median {statistics.median(rounds):.0f}, "
              f"min {min(rounds)}, max {max(rounds)}")
    heritage = [r["heritage"] for r in results if r["victory"] == "heritage"]
    if heritage:
        print(f"  winner's heritage (heritage victories): median {statistics.median(heritage) / 1e6:,.0f} M, "
              f"max {max(heritage) / 1e6:,.0f} M")
    qualified = [r["qualified_round"] for r in results if r["qualified_round"]]
    print(f"  someone owned enough of everyone in {len(qualified)} games"
          + (f" (first at round {min(qualified)}, median {statistics.median(qualified):.0f})" if qualified else ""))
    reached = Counter(k for r in results for k in r["magnificent_rounds"])
    if reached:
        print("  one company had k magnificent buildings: " + "  ".join(
            f"{k}: {reached[k]} games (round {statistics.median(r['magnificent_rounds'][k] for r in results if k in r['magnificent_rounds']):.0f})"
            for k in sorted(reached)))
    eras = ["ANCIENT", "MEDIEVAL", "MODERN", "CONTEMPORARY", "DIGITAL"]
    print("  first round someone researched in each era: " + "  ".join(
        f"{e[:4]}: {statistics.median(r['era_rounds'][e] for r in results if e in r['era_rounds']):.0f}"
        f" ({sum(e in r['era_rounds'] for r in results)})" for e in eras if any(e in r['era_rounds'] for r in results)))
    print(f"  technologies at the end: best median {statistics.median(r['techs'][-1] for r in results):.0f}, "
          f"worst median {statistics.median(r['techs'][0] for r in results):.0f}")
    print(f"  most companies controlled: median {statistics.median(r['best_controls'] for r in results):.0f} "
          f"of {args.bots - 1}  ·  games with an investor: {sum(r['investors'] > 0 for r in results)}")


if __name__ == "__main__":
    main()
