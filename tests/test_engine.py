"""Quick checks of the game rules (no long games). Run from the project:

    .venv/bin/python -m unittest discover tests
"""

import os
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from engine import technology, save                                     # noqa: E402
from engine.actions import CompanyNames                                 # noqa: E402
from engine.buildings import BUILDINGS, GameBuildingTypes, MAX_LEVEL, LEVEL_MULTIPLIERS  # noqa: E402
from engine.companies import Company, CompanyType                       # noqa: E402
from engine.goods import GameGoodType                                   # noqa: E402
from engine.market import Market                                        # noqa: E402
from engine.plots import Plot                                           # noqa: E402
from engine.sabotage import SABOTAGE_COOLDOWN                           # noqa: E402
from game import Game, preset_config                                    # noqa: E402
from ui.turn_draft import TurnDraft                                     # noqa: E402
from ui.ui_tasks import AskCompanyNames, ShowTurn                       # noqa: E402


def new_company(money=10_000_000) -> Company:
    plot = Plot(name="Test plot", size=30, relief=0, resources=[], rng=random.Random(1), features=[])
    return Company(name="Test", type=CompanyType.PLAYER, money=money, plots=[plot])


def draft_of(company: Company) -> TurnDraft:
    return TurnDraft(company, [], Market(random.Random(1)), [company])


class TreeTests(unittest.TestCase):
    def test_every_building_and_good_is_unlocked_once(self):
        # load_technologies checks it; here just that it loaded everything
        unlocked = {b for t in technology.TECHNOLOGIES for b in t.buildings}
        start = {m.building for m in technology.STARTING_BUILDINGS}
        self.assertEqual(unlocked | start, set(BUILDINGS.values()))
        goods = {g for t in technology.TECHNOLOGIES for g in t.goods} | set(technology.STARTING_GOODS)
        self.assertEqual(goods, set(GameGoodType))

    def test_final_needs_most_of_the_tree(self):
        self.assertIn(technology.FINAL, technology.VICTORY_PATH)
        self.assertGreater(len(technology.VICTORY_PATH), len(technology.TECHNOLOGIES) // 2)

    def test_later_buildings_are_bigger(self):
        crops = GameBuildingTypes.CROPS.building
        software = GameBuildingTypes.SOFTWARE_STUDIO.building
        self.assertEqual(crops.era_scale, 1)
        self.assertEqual(software.era_scale, technology.ERA_SCALE[technology.Era.DIGITAL])

    def test_levels_grow_less_each_time(self):
        gains = [LEVEL_MULTIPLIERS[lv + 1] - LEVEL_MULTIPLIERS[lv] for lv in range(1, MAX_LEVEL)]
        self.assertEqual(MAX_LEVEL, 10)
        self.assertTrue(all(a >= b for a, b in zip(gains, gains[1:])))


class DraftTests(unittest.TestCase):
    def test_locked_building_and_good(self):
        company = new_company()
        draft = draft_of(company)
        plot = company.plots[0]
        self.assertIn("Research", draft.build_problem(plot, GameBuildingTypes.STEEL_FACTORY.building))
        self.assertIsNotNone(draft.buy_good(GameGoodType.STEEL, 1, exterior=True))
        self.assertIsNone(draft.buy_good(GameGoodType.WOOD, 1, exterior=True))

    def test_research_unlocks(self):
        company = new_company()
        company.researched |= {technology.BY_NAME["Masonry"], technology.BY_NAME["Mining"]}
        draft = draft_of(company)
        self.assertIsNone(draft.buy_good(GameGoodType.IRON, 1, exterior=True))

    def test_research_needs_requirements(self):
        draft = draft_of(new_company())
        self.assertIsNotNone(draft.set_research(technology.BY_NAME["Metallurgy"]))
        self.assertIsNone(draft.set_research(technology.BY_NAME["Fishing"]))
        self.assertIs(draft.research, technology.BY_NAME["Fishing"])

    def test_funding(self):
        draft = draft_of(new_company())
        self.assertIsNotNone(draft.fund(1))          # nothing researched yet
        draft.set_research(technology.BY_NAME["Fishing"])
        limit = draft.fund_limit()
        self.assertGreater(limit, 0)
        self.assertIsNotNone(draft.fund(limit + 1))  # more than you make
        money = draft.company.money
        self.assertIsNone(draft.fund(2))
        self.assertLess(draft.company.money, money)
        # each point dearer than the one before
        self.assertGreater(draft.fund_cost(2), 2 * technology.fund_cost(0, 0, 1))

    def test_sabotage_needs_espionage_and_waits(self):
        me, rival = new_company(), new_company()
        rival.plots[0].buildings.append(__import__("engine.buildings", fromlist=["Building"]).Building(
            GameBuildingTypes.CROPS.building))
        draft = TurnDraft(me, [], Market(random.Random(1)), [me, rival])
        building = rival.plots[0].buildings[0]
        self.assertIn("Espionage", draft.sabotage(rival, rival.plots[0], building))
        me.researched.add(technology.BY_NAME["Espionage"])
        me.sabotage_cooldown = SABOTAGE_COOLDOWN
        draft = TurnDraft(me, [], Market(random.Random(1)), [me, rival])
        self.assertIn("again", draft.sabotage(rival, rival.plots[0], building))
        me.sabotage_cooldown = 0
        draft = TurnDraft(me, [], Market(random.Random(1)), [me, rival])
        self.assertIsNone(draft.sabotage(rival, rival.plots[0], building))


class _Stop(Exception):
    pass


class _UI:
    """A player who does nothing, until round `stop`."""

    def __init__(self, stop: int):
        self.stop = stop
        self.game = None

    def do_task(self, task):
        if isinstance(task, AskCompanyNames):
            return [CompanyNames(["Tester"])]
        if isinstance(task, ShowTurn):
            if self.game.round >= self.stop:
                raise _Stop()
            return []
        return None


class SaveTests(unittest.TestCase):
    def test_save_load_resume(self):
        saves_dir = save.SAVES_DIR
        with tempfile.TemporaryDirectory() as tmp:
            save.SAVES_DIR = Path(tmp)
            try:
                game, ui = Game(), _UI(12)
                ui.game = game
                with self.assertRaises(_Stop):
                    game.start_game(ui, 1, 3, preset_config(100))
                path = save.write(game, "test", game.snapshot)
                self.assertEqual(save.list_saves()[0][1]["round"], 12)
                loaded = save.load(path)
                self.assertEqual(loaded.round, 12)
                self.assertEqual([c.name for c in loaded.companies], [c.name for c in game.companies])
                # Shared objects are the game's own ones
                types = set(BUILDINGS.values())
                self.assertTrue(all(b.building_type in types
                                    for c in loaded.companies for p in c.plots for b in p.buildings))
                ui2 = _UI(15)
                ui2.game = loaded
                with self.assertRaises(_Stop):
                    loaded.resume(ui2)
                self.assertEqual(loaded.round, 15)
            finally:
                save.SAVES_DIR = saves_dir


if __name__ == "__main__":
    unittest.main()
