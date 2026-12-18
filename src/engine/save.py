"""Saving and loading games.

A save is the whole Game object (companies, plots, market, history...)
pickled, plus what lives outside it: the magnificent buildings of the game
(when each one appears and its size). Games are saved at the start of each
player's turn, before anything of the turn happens: a loaded game starts
again at that moment.

Shared objects (building types, technologies, plot features) are saved by
name and found again when loading, so `is` comparisons keep working.

Files (saves/ in the project): the first pickle is a small summary (for
the list of saves), the second one the game.
"""

from __future__ import annotations

import datetime
import pickle
import sys
from pathlib import Path

from engine.buildings import PROJECT_ROOT, apply_cost_factors, set_scale, BUILDINGS
from engine import magnificent, technology

SAVES_DIR = PROJECT_ROOT / "saves"
AUTOSAVE = "autosave"
# Changes when saved games can't be loaded any more
VERSION = 1


def _state(game) -> dict:
    return {
        "version": VERSION,
        "game": game,
        "schedule": [(r, t.name) for r, t in magnificent.SCHEDULE],
        "appeared": [t.name for t in magnificent.APPEARED],
        "scales": {t.name: t.scale for t in magnificent.MAGNIFICENT_TYPES},
    }


def dumps(game) -> bytes:
    """The game as bytes (kept for the Save button: the start of the turn)."""
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(max(limit, 20_000))   # long lists of linked objects
    try:
        return pickle.dumps(_state(game), protocol=pickle.HIGHEST_PROTOCOL)
    finally:
        sys.setrecursionlimit(limit)


def summary(game) -> dict:
    players = [c.name for c in game.companies if c.type.name == "PLAYER"]
    return {"version": VERSION, "round": game.round, "max_rounds": game.game_config.max_rounds,
            "players": players, "companies": len(game.companies),
            "date": datetime.datetime.now().strftime("%Y-%m-%d %H:%M")}


def write(game, name: str, data: bytes | None = None) -> Path:
    """Save to saves/<name>.sav (data: bytes from dumps, else the game now)."""
    SAVES_DIR.mkdir(exist_ok=True)
    path = SAVES_DIR / f"{name}.sav"
    tmp = path.with_suffix(".tmp")
    with open(tmp, "wb") as file:
        pickle.dump(summary(game), file)
        file.write(data if data is not None else dumps(game))
    tmp.replace(path)   # never a half-written save
    return path


def autosave(game) -> None:
    """Players' games only, and never during simulations (no game_ui)."""
    if getattr(game, "autosave", True):
        try:
            write(game, AUTOSAVE, game.snapshot)
        except OSError:
            pass   # a full disk shouldn't stop the game


def list_saves() -> list[tuple[Path, dict]]:
    """Saves that can be loaded, newest first: [(path, summary)]."""
    result = []
    for path in SAVES_DIR.glob("*.sav") if SAVES_DIR.exists() else []:
        try:
            with open(path, "rb") as file:
                info = pickle.load(file)
        except Exception:
            continue
        if info.get("version") == VERSION:
            result.append((path, info))
    return sorted(result, key=lambda pi: pi[0].stat().st_mtime, reverse=True)


def load(path: Path):
    """The Game saved in `path`, ready to resume (game.resume(ui))."""
    with open(path, "rb") as file:
        pickle.load(file)             # the summary
        state = pickle.load(file)
    if state.get("version") != VERSION:
        raise ValueError("This save is from another version of the game.")
    game = state["game"]
    config = game.game_config
    # Shared things that depend on the game: building costs, technology
    # costs, the magnificent buildings (when they appear, their size)
    from game import CHEAP_FACTORS
    if config.cheaper_buildings:
        apply_cost_factors(CHEAP_FACTORS["normal"], CHEAP_FACTORS["magnificent"])
    else:
        apply_cost_factors()
    technology.set_cost_factor(config.tech_cost_factor)
    by_name = {t.name: t for t in BUILDINGS.values()}
    magnificent.SCHEDULE[:] = [(r, by_name[n]) for r, n in state["schedule"]]
    magnificent.APPEARED.clear()
    magnificent.APPEARED.update(by_name[n] for n in state["appeared"])
    for name, scale in state["scales"].items():
        if scale != 1.0:
            set_scale(by_name[name], scale)
    magnificent.GENERATION += 1
    return game


def delete(path: Path) -> None:
    path.unlink(missing_ok=True)
