"""The driver's own part of the work: finding and numbering things in a drawn picture, and choosing by the answers. No arms, no AI."""

import io
import math
import unittest
from importlib.util import find_spec

from station import drive
from station.decide import _check
from station.drive import choose

NEED = find_spec("PIL") and find_spec("numpy")
PLACES = {11: (0, 0.3, 0.1), 12: (0, 0.4, 0.1), 13: (1, 0.3, 0.3)}


def said(done=0.02, tool="carry", sure=0.95, move=(0.9, 0.1), goal=None):
    rest = [one for one in drive.TOOLS if one != tool]
    found = {"done": {"yes": done}, "tool": {"one": tool, "chances": {tool: sure, rest[0]: 1 - sure, rest[1]: 0.0}}}
    for n, chance in enumerate(move, 1):
        chances = goal or {"11": 0.45, "12": 0.5, "13": 0.05}
        found[f"move_{n}"], found[f"goal_{n}"] = {"yes": chance}, {"one": max(chances, key=chances.get), "chances": chances}
    return found


class Choosing(unittest.TestCase):
    def test_the_likeliest_thing_goes_to_the_best_place(self):
        self.assertEqual(choose(said(), 2, PLACES), ("carry", 1, [12, 11]))  # two places of one area are equally right, and count together
        self.assertEqual(choose(said(move=(0.75, 0.99)), 2, PLACES), ("carry", 2, [12, 11]))
        self.assertEqual(choose(said(goal={"11": 0.1, "12": 0.1, "13": 0.8}), 2, PLACES), ("carry", 1, [13]))

    def test_what_is_not_sure_or_does_not_fit_is_no_answer(self):
        for name, answers in {"which area": said(goal={"11": 0.3, "12": 0.3, "13": 0.4}), "which tool": said(sure=0.6), "which thing": said(move=(0.6, 0.5)),
                              "done and not done": said(done=0.9), "half done": said(done=0.5), "nothing came": {}, "one is missing": dict(said(), move_2=None),
                              "finish, but not done": said(tool="finish", move=(0.1, 0.1)),
                              "finish, but one still has to move": said(0.95, "finish", move=(0.9, 0.1))}.items():
            self.assertIsNone(choose(answers, 2, PLACES), name)
        self.assertIsNone(choose(said(), 2, {}))  # the tray is full
        self.assertIsNone(choose(said(move=()), 0, PLACES))

    def test_the_end(self):
        self.assertEqual(choose(said(0.95, "finish", move=(0.1, 0.2)), 2, PLACES), ("finish",))
        self.assertEqual(choose(said(0.95, "finish", move=(0.1, 0.2)), 2, {}), ("finish",))
        self.assertEqual(choose(said(tool="ask the person"), 2, PLACES), ("ask",))

    def test_the_questions_fit_every_maker_and_a_chat_ai_can_answer_them(self):
        thing = drive.Thing((0.3, 0.1, 0.04), (0.04, 0.04), 0, 0.04, 0.0, "red", (100, 100))
        asked = drive.questions([thing] * 9, dict.fromkeys(range(11, 71), (0, 0, 0)))
        _check(asked)
        asked = drive.questions([thing] * 2, PLACES)
        given = {"done": "no", "tool": "carry", "move_1": "yes", "goal_1": "13", "move_2": "no", "goal_2": "11"}
        self.assertEqual(choose(drive.certain(given, asked), 2, PLACES), ("carry", 1, [13]))
        self.assertIsNone(choose(drive.certain({"done": "no"}, asked), 2, PLACES))
        self.assertNotIn("goal_1", drive.questions([thing], {11: PLACES[11]}))  # one place is no choice
        self.assertEqual(choose({"done": {"yes": 0}, "tool": said()["tool"], "move_1": {"yes": 1}}, 1, {11: PLACES[11]}), ("carry", 1, [11]))


@unittest.skipUnless(NEED, "Needs numpy and Pillow")
class Finding(unittest.TestCase):
    """A camera 1.1 metres above a drawn table."""

    @classmethod
    def setUpClass(cls):
        import numpy as np

        cls.np, cls.eye, focal = np, np.array([0.3, -0.3, 1.1]), 240 / math.tan(math.radians(29))
        rows, columns = np.mgrid[0:480, 0:640]
        cls.rays = np.stack([-(rows + 0.5 - 240) / focal, -(columns + 0.5 - 320) / focal, -np.ones(rows.shape)], axis=2)
        cls.rows = rows

    def setUp(self):
        self.places = self.eye + self.rays * self.eye[2]
        self.paint = self.np.array([214, 196, 166]) * (0.8 + 0.2 * self.rows / 480)[:, :, None]

    def level(self, x, y, a, b, turn, z, colour):
        np, points = self.np, self.eye + self.rays * (self.eye[2] - z)
        c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
        along, across = points[:, :, 0] - x, points[:, :, 1] - y
        there = (abs(along * c + across * s) <= a / 2) & (abs(across * c - along * s) <= b / 2) & (z >= self.places[:, :, 2])
        self.places[there], self.paint[there] = points[there], np.array(colour)

    def block(self, x, y, a, b, turn, base, top, colour):
        for z in self.np.linspace(base, top, 14):
            self.level(x, y, a, b, turn, z, self.np.array(colour) * (1 if z == top else 0.6))

    def tray(self, x, y, wide, long):
        self.level(x, y, wide, long, 0, 0.006, (235, 235, 232))
        for dx, dy, a, b in ((wide / 2, 0, 0.006, long), (-wide / 2, 0, 0.006, long), (0, long / 2, wide, 0.006), (0, -long / 2, wide, 0.006)):
            self.block(x + dx, y + dy, a, b, 0, 0, 0.03, (225, 225, 222))

    def find(self, arms=()):
        from PIL import Image

        out, noise = io.BytesIO(), self.np.random.default_rng(0).normal(0, 2, self.paint.shape)
        Image.fromarray(self.np.clip(self.paint + noise, 0, 255).astype("uint8")).save(out, "JPEG", quality=85)
        self.picture, self.spot = out.getvalue(), lambda x, y: tuple(self.places[y, x])
        return drive.find(self.picture, self.spot, arms)

    def scene(self):
        self.tray(0.36, -0.32, 0.168, 0.24)
        self.block(0.33, 0.08, 0.04, 0.04, 25, 0, 0.04, (200, 30, 25))
        self.block(0.36, -0.32, 0.04, 0.04, -20, 0.006, 0.046, (40, 140, 50))
        self.block(0.29, -0.03, 0.05, 0.03, 60, 0, 0.07, (30, 60, 190))
        self.paint[abs(self.places[:, :, 1] - 0.2 - (self.places[:, :, 0] - 0.3) * 0.4) < 0.03] *= 0.55  # a shadow is no area

    def test_things_and_a_tray(self):
        self.scene()
        things, areas = self.find()
        self.assertEqual([(one.colour, one.area) for one in things], [("red", None), ("blue", None), ("green", 0)])
        for one, (x, y, turn) in zip(things, ((0.33, 0.08, 25), (0.29, -0.03, 60), (0.36, -0.32, -20))):
            self.assertLess(math.dist(one.at[:2], (x, y)), 0.004)
            off = (one.turn - turn) % (180 if one.colour == "blue" else 90)
            self.assertLess(min(off, (180 if one.colour == "blue" else 90) - off), 7)
        self.assertAlmostEqual(things[1].tall, 0.07, delta=0.003)
        self.assertAlmostEqual(things[2].base, 0.006, delta=0.002)
        self.assertEqual((len(areas), areas[0].colour), (1, "white"))
        self.assertLess(math.dist(areas[0].at, (0.36, -0.32)), 0.006)

    def test_an_arm_is_no_thing(self):
        self.scene()
        self.block(0.1, 0.3, 0.05, 0.3, 0, 0, 0.1, (200, 200, 40))
        self.assertGreater(len(self.find()[0]), 3)
        self.assertEqual([one.colour for one in self.find(arms=[((0.1, 0.15, 0.1), (0.1, 0.45, 0.1))])[0]], ["red", "blue", "green"])

    def test_an_empty_table(self):
        self.assertEqual(self.find(), ([], []))

    def test_free_places_are_free_and_the_numbers_stand_on_them(self):
        from PIL import Image

        self.scene()
        things, areas = self.find()
        free = drive.spots(areas[0], things, 0.03)
        self.assertGreaterEqual(len(free), 4)
        for x, y in free:
            self.assertGreater(math.dist((x, y), (0.36, -0.32)), 0.05)
            self.assertTrue(abs(x - 0.36) < 0.084 - 0.03 and abs(y + 0.32) < 0.12 - 0.03)
        places = {n: (0, x, y) for n, (x, y) in enumerate(free, 11)}
        pixels = drive._pixels(self.spot, self.picture, places)
        for n, (x, y) in pixels.items():
            self.assertLess(math.dist(self.places[round(y), round(x)][:2], places[n][1:]), 0.004)
        plain, numbered = (self.np.asarray(Image.open(io.BytesIO(one))).astype(int) for one in drive.mark(self.picture, things, places, pixels))
        self.assertEqual((plain.shape, max(plain.shape)), (numbered.shape, 1024))
        blue = (numbered[:, :, 2] > 140) & (numbered[:, :, 0] < 60) & (abs(numbered - plain).max(axis=2) > 80)
        self.assertGreater(blue.sum(), 300 * len(free))
        self.assertIn("2 is blue, 5 x 3 cm, 7 cm high, now on the table", drive.notes("Tidy up.", things, areas, places))


if __name__ == "__main__":
    unittest.main()
