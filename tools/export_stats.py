"""Simulate many bots-only games and export per-round averages to a CSV
(for LibreOffice Calc / spreadsheets). Only the game engine, no Textual.

Every game lasts all its rounds: the early victories (wealth, investment,
magnificent) don't end it here, but the round each one would have happened
is recorded. Bots play exactly as usual.

    .venv/bin/python tools/export_stats.py --games 100 --out stats_500.csv

The CSV uses ";" between columns and "," for decimals (Spanish locale), so
Calc opens it with the numbers right. Use --sep "," --decimal "." for an
English locale.

Columns (each one the average of all the games, for each round):
- totals and averages of every company: money, plots, heritage, income...
- the same by position in that round (rank_1 = the richest company in
  that round, by heritage; each round they're ordered again)
- the whole market: investments, sabotages, magnificent buildings...
"""

from __future__ import annotations

import argparse
import math
import os
import statistics
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

# Per company, every round (averaged over all companies, and by rank)
COMPANY_FIELDS = [
    ("money", "Money (€)"),
    ("plots", "Plots"),
    ("size", "Total plot size"),
    ("manpower", "Manpower per turn"),
    ("buildings", "Buildings (finished)"),
    ("under_construction", "Buildings under construction"),
    ("magnificent", "Magnificent buildings"),
    ("heritage", "Heritage (€)"),
    ("heritage_log_pct", "Heritage, log % to the wealth target"),
    ("invested_value", "Value of its shares of others (€)"),
    ("invested_money", "Money it has invested, total so far (€)"),
    ("owned_by_others", "% of it owned by others"),
    ("income", "Income this round (€)"),
    ("spending", "Spending this round (€)"),
    ("profit", "Profit this round (€)"),
    ("dividends_paid", "Dividends paid this round (€)"),
    ("debt", "Debt with the bank (€)"),
    ("hired", "Workers hired this round"),
    ("technologies", "Technologies researched"),
    ("tech_progress", "% of the way to the technology victory"),
    ("era", "Era reached (0 none, 1 Ancient ... 5 Digital)"),
    ("tech_points", "Technology points this round"),
    ("tech_wasted", "Technology points lost this round (nothing researched)"),
    ("research_buildings", "Research buildings (finished)"),
    ("buildings_unlocked", "Building types unlocked"),
    ("goods_unlocked", "Goods unlocked"),
]

# Whole game, every round
GLOBAL_FIELDS = [
    ("investments", "Investments made, total so far"),
    ("invested_total", "Money invested by everyone, total so far (€)"),
    ("buybacks", "Shares bought back, total so far"),
    ("sabotages", "Sabotages tried, total so far"),
    ("sabotages_ok", "Sabotages that worked, total so far"),
    ("prepared_sabotages", "Sabotages of magnificent prepared, total so far"),
    ("magnificent_destroyed", "Magnificent destroyed, total so far"),
    ("magnificent_built", "Magnificent buildings standing"),
    ("protection_levels", "Protection levels bought, total"),
    ("controlled", "Companies controlled by another one"),
    ("best_lowest_stake", "Highest 'at least x% of everyone' (investment victory)"),
    ("plots_for_sale", "Plots for sale"),
    ("market_level", "Whole market level (% of normal)"),
    ("seizures", "Plots seized by the bank, total so far"),
    ("market_price_index", "Market prices, % of base price (average)"),
    ("gini_heritage", "Inequality of heritage (Gini, 0-1)"),
    ("richest_share", "Richest company's share of all heritage (%)"),
    ("techs_known", "Technologies researched by someone (of all)"),
    ("best_tech_progress", "Best % of the way to the technology victory"),
]

# Rounds when each early victory would have happened (one row each at the end)
VICTORIES = ["wealth", "investment", "magnificent", "technology"]


def gini(values: list[float]) -> float:
    values = sorted(v for v in values if v > 0)
    n = len(values)
    if n == 0 or sum(values) == 0:
        return 0.0
    cumulative = sum((i + 1) * v for i, v in enumerate(values))
    return (2 * cumulative) / (n * sum(values)) - (n + 1) / n


def play_one(args: tuple) -> dict:
    seed, bots, level, rounds = args
    import random
    random.seed(seed)
    from game import Game, GameConfig, preset_config, PRESETS
    from engine import technology
    eras = list(technology.Era)
    from engine.actions import (CompanyNames, InvestIn, BuyBackShares, Sabotage,
                                PrepareSabotage, ProtectBuilding, HireWorkers)
    from engine.goods import GameGoodType
    from ui.ui_tasks import AskCompanyNames

    config = (preset_config(rounds, bot_dificulty=level) if rounds in PRESETS
              else GameConfig(bot_dificulty=level, max_rounds=rounds))
    game = Game()
    n_companies = bots
    rows: list[dict] = []
    would_win: dict[str, int] = {}
    would_win_strategy: dict[str, str] = {}
    tech_first: dict[str, int] = {}     # technology -> first round someone had it
    counters = dict(investments=0, invested_total=0, buybacks=0, sabotages=0, prepared_sabotages=0,
                    protection_levels=0)
    per_company: dict = {}   # company -> {"invested_money", "income", "spending", "dividends_paid"}

    class UI:
        def do_task(self, task):
            if isinstance(task, AskCompanyNames):
                return [CompanyNames([])]
            return []

    # Early victories don't end the game: only record when they'd happen
    end_game = Game._end_game

    def end_game_hook(self, victory="heritage", winner=None):
        if victory == "heritage":
            end_game(self, victory, winner)
        else:
            if victory not in would_win:
                would_win[victory] = self.round
                # Who would have won (the richest for wealth) and how it played
                who = winner or max(self.companies, key=lambda c: self.heritage(c)["total"])
                would_win_strategy[victory] = who.strategy or "normal"
    Game._end_game = end_game_hook

    apply_actions = Game._apply_actions

    def apply_hook(self, company, actions):
        stats = per_company.setdefault(company, dict(invested_money=0, income=0, spending=0, dividends_paid=0))
        for a in actions:
            if isinstance(a, InvestIn):
                counters["investments"] += 1
                counters["invested_total"] += a.cost
                stats["invested_money"] += a.cost
            elif isinstance(a, BuyBackShares):
                counters["buybacks"] += 1
            elif isinstance(a, Sabotage):
                counters["sabotages"] += 1
            elif isinstance(a, PrepareSabotage):
                counters["prepared_sabotages"] += 1
            elif isinstance(a, ProtectBuilding):
                counters["protection_levels"] += 1
            elif isinstance(a, HireWorkers):
                stats["hired"] = stats.get("hired", 0) + a.amount
        apply_actions(self, company, actions)
    Game._apply_actions = apply_hook

    pay = Game._pay_dividends

    def pay_hook(self, company):
        stats = per_company.setdefault(company, dict(invested_money=0, income=0, spending=0, dividends_paid=0))
        stats["income"] += company.income
        stats["spending"] += company.spending
        before = company.money
        pay(self, company)
        # What it paid its investors (dividends received by it count in income)
        stats["dividends_paid"] += max(0, before - company.money)
    Game._pay_dividends = pay_hook

    research = Game._research

    def research_hook(self, company, from_buildings):
        stats = per_company.setdefault(company, dict(invested_money=0, income=0, spending=0, dividends_paid=0))
        points = self.research_points(company, from_buildings)
        stats["tech_points"] = stats.get("tech_points", 0) + points
        if company.research is None or company.research in company.researched:
            stats["tech_wasted"] = stats.get("tech_wasted", 0) + points
        research(self, company, from_buildings)
        for tech in company.researched:
            tech_first.setdefault(tech.name, self.round)
    Game._research = research_hook

    check = Game._check_magnificent_victory

    def end_of_turn(self):
        check(self)
        if self.turn != len(self.companies) - 1:
            return
        # Last turn of the round: one row
        control = self.control()
        heritages = {c: self.heritage(c) for c in self.companies}
        companies = []
        for c in self.companies:
            stats = per_company.setdefault(c, dict(invested_money=0, income=0, spending=0, dividends_paid=0))
            buildings = [b for p in c.plots for b in p.buildings]
            companies.append({
                "money": c.money,
                "plots": len(c.plots),
                "size": sum(p.size for p in c.plots),
                "manpower": c.manpower_per_turn,
                "buildings": sum(not b.under_construction for b in buildings),
                "under_construction": sum(b.under_construction for b in buildings),
                "magnificent": len(self.magnificent_of(c)),
                "heritage": heritages[c]["total"],
                "heritage_log_pct": self.wealth_progress(heritages[c]["total"]),
                "invested_value": heritages[c]["shares"],
                "invested_money": stats["invested_money"],
                "owned_by_others": c.owned_by_others,
                "income": stats["income"],
                "spending": stats["spending"],
                "profit": stats["income"] - stats["spending"],
                "dividends_paid": stats["dividends_paid"],
                "debt": c.debt,
                "hired": stats.get("hired", 0),
                "technologies": len(c.researched),
                "tech_progress": round(100 * technology.victory_progress(c.researched, c.research_progress)),
                "era": max((eras.index(t.era) + 1 for t in c.researched), default=0),
                "tech_points": stats.get("tech_points", 0),
                "tech_wasted": stats.get("tech_wasted", 0),
                "research_buildings": sum(bool(b.building_type.research) and not b.under_construction
                                          for b in buildings),
                "buildings_unlocked": len(c.unlocked[1]),
                "goods_unlocked": len(c.unlocked[0]),
            })
            stats["income"] = stats["spending"] = stats["dividends_paid"] = stats["hired"] = 0
            stats["tech_points"] = stats["tech_wasted"] = 0
        total = sum(h["total"] for h in heritages.values()) or 1
        all_buildings = [b for c in self.companies for p in c.plots for b in p.buildings]
        prices = [self.market.price(g) / g.good.base_price for g in GameGoodType]
        history = self.history
        rows.append({
            "companies": companies,
            "investments": counters["investments"],
            "invested_total": counters["invested_total"],
            "buybacks": counters["buybacks"],
            "sabotages": counters["sabotages"],
            "sabotages_ok": sum(" sabotaged " in e.text for e in history),
            "prepared_sabotages": counters["prepared_sabotages"],
            "magnificent_destroyed": sum(" destroyed " in e.text for e in history),
            "magnificent_built": sum(b.building_type.is_magnificent and not b.under_construction
                                     for b in all_buildings),
            "protection_levels": counters["protection_levels"],
            "controlled": sum(control.is_controlled(c) for c in self.companies),
            "best_lowest_stake": max(control.lowest_stake(c) for c in self.companies),
            "plots_for_sale": len(self.available_plots),
            "market_level": 100 * self.market.market_level,
            "seizures": sum(e.text.count(",") + 1 for e in history if "seized" in e.text),
            "market_price_index": 100 * sum(prices) / len(prices),
            "gini_heritage": gini([h["total"] for h in heritages.values()]),
            "richest_share": 100 * max(h["total"] for h in heritages.values()) / total,
            "techs_known": len(tech_first),
            "best_tech_progress": max(c["tech_progress"] for c in companies),
        })
    Game._check_magnificent_victory = end_of_turn

    game.start_game(UI(), player_amount=0, bot_amount=n_companies, game_config=config)
    return {"rows": rows, "would_win": would_win, "would_win_strategy": would_win_strategy,
            "tech_first": tech_first,
            "tech_owners": {t.name: sum(t in c.researched for c in game.companies) for t in technology.TECHNOLOGIES},
            "strategies": [c.strategy or "normal" for c in game.companies]}


def fmt(value: float, decimal: str) -> str:
    if isinstance(value, float) and not value.is_integer() and abs(value) < 1000:
        text = f"{value:.2f}"
    else:
        text = str(round(value))
    return text.replace(".", decimal)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--games", type=int, default=100)
    parser.add_argument("--bots", type=int, default=7)
    parser.add_argument("--level", type=int, default=3)
    parser.add_argument("--rounds", type=int, default=500)
    parser.add_argument("--out", default="stats.csv")
    parser.add_argument("--sep", default=";")
    parser.add_argument("--decimal", default=",")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--workers", type=int, default=os.cpu_count())
    args = parser.parse_args()

    start = time.time()
    jobs = [(args.seed * 10_000 + i, args.bots, args.level, args.rounds) for i in range(args.games)]
    with ProcessPoolExecutor(args.workers) as pool:
        games = list(pool.map(play_one, jobs))
    n_rounds = min(len(g["rows"]) for g in games)

    header = ["Round"]
    header += [f"Average: {label}" for _, label in COMPANY_FIELDS]
    for rank in range(1, args.bots + 1):
        header += [f"Rank {rank}: {label}" for _, label in COMPANY_FIELDS]
    header += [label for _, label in GLOBAL_FIELDS]

    lines = [args.sep.join(header)]
    for r in range(n_rounds):
        rows = [g["rows"][r] for g in games]
        line = [str(r + 1)]
        # Average of every company of every game
        for key, _ in COMPANY_FIELDS:
            line.append(fmt(statistics.mean(c[key] for row in rows for c in row["companies"]), args.decimal))
        # By position in this round (richest first), averaged over the games
        ranked = [sorted(row["companies"], key=lambda c: c["heritage"], reverse=True) for row in rows]
        for rank in range(args.bots):
            for key, _ in COMPANY_FIELDS:
                line.append(fmt(statistics.mean(rk[rank][key] for rk in ranked), args.decimal))
        for key, _ in GLOBAL_FIELDS:
            line.append(fmt(statistics.mean(row[key] for row in rows), args.decimal))
        lines.append(args.sep.join(line))

    # When the early victories would have happened
    lines.append("")
    lines.append(args.sep.join(["Early victories (they didn't end these games)", "Games where it would happen",
                                "Median round", "First round", "Winner: normal", "Winner: investor",
                                "Winner: scientist"]))
    for victory in VICTORIES:
        rounds = [g["would_win"][victory] for g in games if victory in g["would_win"]]
        who = Counter(g["would_win_strategy"][victory] for g in games if victory in g["would_win"])
        lines.append(args.sep.join([victory, str(len(rounds)),
                                    fmt(float(statistics.median(rounds)), args.decimal) if rounds else "",
                                    str(min(rounds)) if rounds else "",
                                    str(who["normal"]), str(who["investor"]), str(who["scientist"])]))
    strategies = Counter(s for g in games for s in g["strategies"])
    lines.append(args.sep.join(["Bots by strategy (all games)", f"normal {strategies['normal']}",
                                f"investor {strategies['investor']}", f"scientist {strategies['scientist']}"]))

    # Technologies: when the first company got each one, and how many have it at the end
    from engine import technology
    lines.append("")
    lines.append(args.sep.join(["Technology", "Era", "Cost", "Games where someone researched it",
                                "Median first round", "First round", "Companies with it at the end (average)"]))
    for tech in technology.TECHNOLOGIES:
        firsts = [g["tech_first"][tech.name] for g in games if tech.name in g["tech_first"]]
        owners = statistics.mean(g["tech_owners"][tech.name] for g in games)
        lines.append(args.sep.join([tech.name, tech.era.label, str(tech.cost), str(len(firsts)),
                                    fmt(float(statistics.median(firsts)), args.decimal) if firsts else "",
                                    str(min(firsts)) if firsts else "", fmt(float(owners), args.decimal)]))
    lines.append("")
    lines.append(args.sep.join(["Era", "Games where someone reached it", "Median first round"]))
    for era in technology.Era:
        names = [t.name for t in technology.TECHNOLOGIES if t.era is era]
        firsts = [min(g["tech_first"][n] for n in names if n in g["tech_first"]) for g in games
                  if any(n in g["tech_first"] for n in names)]
        lines.append(args.sep.join([era.label, str(len(firsts)),
                                    fmt(float(statistics.median(firsts)), args.decimal) if firsts else ""]))
    lines.append(args.sep.join(["Games", str(len(games)), "Bots per game", str(args.bots),
                                "Bot level", str(args.level)]))

    with open(args.out, "w", encoding="utf-8-sig") as file:  # BOM: Calc detects UTF-8 (€)
        file.write("\n".join(lines) + "\n")
    print(f"{len(games)} games, {n_rounds} rounds, {len(header)} columns -> {args.out} "
          f"({time.time() - start:.0f} s)")


if __name__ == "__main__":
    main()
