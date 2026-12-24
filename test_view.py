import random
import unittest
from array import array
from unittest import mock

import view
from picture import Grey

WIDE, HIGH = 64, 48


def scene(seed=1, right=0, down=0, arm=None, light=1.0, noise=1):
    """A bench with things on it, as a grey picture. The arm is a dark bar with a pattern of its own."""
    draw = random.Random(seed)
    things = [(draw.randrange(-10, WIDE), draw.randrange(-10, HIGH), draw.randrange(5, 14), draw.randrange(5, 12), draw.randrange(40, 230))
              for _ in range(26)]
    rows = [[120] * WIDE for _ in range(HIGH)]
    for x, y, w, h, shade in things:
        for row in rows[max(0, y + down):max(0, y + h + down)]:
            left, end = max(0, x + right), min(WIDE, max(0, x + w + right))
            row[left:end] = [shade] * (end - left)
    if arm is not None:
        for y in range(HIGH):
            for x in range(max(0, arm), min(WIDE, arm + 12)):
                rows[y][x] = 25 if (x - arm + y) // 5 % 3 else 90
    grain = random.Random(f"{seed}{right}{down}{arm}{light}")
    return [[max(0, min(255, round(value * light + grain.uniform(-noise, noise)))) for value in row] for row in rows]


def grey(rows):
    return Grey(len(rows[0]), len(rows), array("f", [value for row in rows for value in row]), (len(rows[0]), len(rows)))


class ViewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fewer = mock.patch.object(view, "GRID", (8, 5))
        fewer.start()
        cls.addClassCleanup(fewer.stop)
        cls.plate, cls.marks = view.landmarks([grey(scene(arm=at)) for at in (0, 17, 34, 51)], per_cell=1)

    def look(self, **how):
        return view.compare(grey(scene(**how)), self.marks, self.plate)

    def test_the_arm_is_left_out_of_the_view_by_itself(self):
        self.assertGreater(len(self.marks), 2 * view.ENOUGH)
        bare = grey(scene(noise=0))
        apart = sum(abs(a - b) > 25 for a, b in zip(self.plate.data, bare.data)) / len(bare.data)
        self.assertLess(apart, 0.1)

    def test_in_place_with_the_arm_somewhere_new_and_other_light(self):
        for how in (dict(arm=9), dict(arm=40, light=0.6), dict(light=1.1)):
            seen = self.look(**how)
            self.assertEqual(seen["answer"], "placed", how)
            self.assertLess(seen["shift"], 0.0075, how)

    def test_a_shift_is_measured_with_its_direction(self):
        for right, down in ((2, 0), (-4, 3)):
            seen = self.look(right=right, down=down, arm=30)
            self.assertEqual(seen["answer"], "placed")
            self.assertAlmostEqual(seen["right"], right / WIDE, delta=0.006)
            self.assertAlmostEqual(seen["down"], down / WIDE, delta=0.006)

    def test_covered_blank_strange_and_plain_are_told_apart(self):
        covered = scene()
        for row in covered[:40]:
            row[:] = [140] * WIDE
        self.assertEqual(view.compare(grey(covered), self.marks, self.plate)["answer"], "blocked")
        self.assertEqual(view.compare(grey([[7] * WIDE] * HIGH), self.marks, self.plate)["answer"], "blank")
        self.assertNotEqual(self.look(seed=9)["answer"], "placed")
        self.assertEqual(view.compare(grey([row[:50] for row in scene()]), self.marks, self.plate)["answer"], "cannot tell")
        self.assertEqual(view.compare(grey(scene()), self.marks[:5], self.plate)["answer"], "cannot tell")

    def test_a_thing_seen_in_only_a_few_pictures_can_be_refused(self):
        rooms = [grey(scene(seed=room)) for room in (1, 1, 2)]
        small = [Grey(40, 32, array("f", [v for y in range(32) for v in one.row(y, 0, 40)]), (40, 32)) for one in rooms]
        self.assertEqual([len(view.landmarks(small, per_cell=1, least=least)[1]) > 0 for least in (2, 3)], [True, False])

    def test_pictures_of_different_sizes_cannot_be_approved_together(self):
        with self.assertRaises(ValueError):
            view.landmarks([grey(scene()), grey([row[:50] for row in scene()])])


if __name__ == "__main__":
    unittest.main()
