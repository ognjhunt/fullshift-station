"""The map of the place: what counts as empty, what is behind a pixel, what a named place is. Boxes stand in for the world,
and a camera that measures distances is a few lines of geometry with the errors of a real one. Draws nothing.

    pip install numpy opencv-python open3d-cpu
"""

import json
import math
import unittest

try:
    import cv2
    import numpy as np
    import open3d  # noqa: F401
except ImportError:
    raise unittest.SkipTest("Needs numpy, OpenCV and Open3D")

from station import regions
from station.scene import CELL, Scene, rays_of

LENS, SIZE = (216.0, 216.0, 159.5, 119.5), (320, 240)
ROOM = ((0.0, 0.8), (-0.48, 0.48), (-0.08, 0.64))
TABLE = ((-1, 2), (-2, 2), (-0.04, 0.0))
SHELF = [((0.40, 0.70), (-0.3, 0.3), (0.18, 0.20)), ((0.40, 0.70), (-0.3, 0.3), (0.48, 0.50)), ((0.70, 0.72), (-0.3, 0.3), (0.0, 0.50))]
BIN = [((0.30, 0.304), (-0.12, 0.12), (0.0, 0.15)), ((0.546, 0.55), (-0.12, 0.12), (0.0, 0.15)),
       ((0.30, 0.55), (-0.12, -0.116), (0.0, 0.15)), ((0.30, 0.55), (0.116, 0.12), (0.0, 0.15))]


def facing(place, point):
    """The axes of a camera at `place` that looks at `point`: right, down and ahead."""
    ahead = np.subtract(point, place) / np.linalg.norm(np.subtract(point, place))
    right = np.cross(ahead, [0, 0, 1.0] if abs(ahead[2]) < 0.95 else [1.0, 0, 0])
    right /= np.linalg.norm(right)
    return np.stack([right, np.cross(ahead, right), ahead], axis=1)


def picture(boxes, place, axes, lens=LENS):
    """The true distances of a world of boxes, ahead of the camera."""
    x, y = np.meshgrid(np.arange(SIZE[0]), np.arange(SIZE[1]))
    rays = np.stack([(x - lens[2]) / lens[0], (y - lens[3]) / lens[1], np.ones_like(x)], axis=-1) @ np.asarray(axes).T
    rays = np.where(np.abs(rays) < 1e-9, 1e-9, rays)
    far = np.full(x.shape, 5.0)
    for box in boxes:
        a, b = ((np.array([side[k] for side in box]) - place) / rays for k in (0, 1))
        near, last = np.minimum(a, b).max(axis=-1), np.maximum(a, b).min(axis=-1)
        far = np.where((near < last) & (near > 0), np.minimum(far, near), far)
    return far.astype(np.float32)


class Eye:
    """A distance camera that is always 5 mm and half a degree off, and blurs with distance."""

    def __init__(self, seed=1, off=0.005, lean=0.5):
        self.chance = np.random.default_rng(seed)
        self.off, self.lean = self.unit() * off, cv2.Rodrigues(self.unit() * math.radians(lean))[0]

    def unit(self):
        v = self.chance.normal(size=3)
        return v / np.linalg.norm(v)

    def __call__(self, scene, boxes, place, point, view="wrist", own=None):
        if any(all(side[0] - 0.04 < v < side[1] + 0.04 for v, side in zip(place, box)) for box in boxes):
            return  # no camera gets there
        axes = facing(place, point)
        far = picture(boxes, place, axes)
        blur = cv2.GaussianBlur(self.chance.normal(size=far.shape).astype(np.float32), (0, 0), 1.5) * 5.2
        scene.look(view, far + blur * 0.012 * far ** 2, LENS, np.asarray(place) + axes @ self.off, axes @ self.lean, own=own)


def around(point, far=0.42, high=(0.25, 0.38), sides=(180, 140, 220, 100, 260)):
    """Places all round and over a point, for a camera that looks at it."""
    return [np.add(point, [math.cos(math.radians(a)) * far * 0.7, math.sin(math.radians(a)) * far * 0.7, h]) for h in high for a in sides]


class Map(unittest.TestCase):
    def looks(self, boxes, places, point, seed=1, scene=None):
        scene, eye = scene or Scene(ROOM), Eye(seed)
        for place in places:
            eye(scene, boxes, place, point)
        return scene

    def inside(self, scene, boxes, cells):
        at = np.argwhere(cells) * CELL + scene.low
        return at[np.any([np.all([(at[:, k] > side[0] + 1e-4) & (at[:, k] < side[1] - 1e-4) for k, side in enumerate(box)], axis=0) for box in boxes], axis=0)]

    def test_nothing_is_empty_before_it_was_seen(self):
        scene = Scene(ROOM)
        self.assertTrue(scene.tight(np.array([[0.4, 0.0, 0.3]]))[0])
        self.looks([TABLE], [(0.4, 0.0, 0.5)], (0.41, 0.0, 0.0), scene=scene)
        where = np.array([[0.4, 0.0, 0.3], [0.4, 0.0, -0.02], [0.05, 0.4, 0.3], [0.4, 0.0, 9.0]])  # seen, under the table, beside the picture, outside
        self.assertEqual(scene.tight(where, 0.01).tolist(), [False, True, True, True])

    def test_a_place_its_height_and_its_slope(self):
        scene = self.looks([TABLE, *SHELF], [*around((0.5, 0, 0.2), 0.45, (0.12, 0.2), (180, 150, 210)), (0.35, 0.05, 0.6), (0.3, 0, 0.62)], (0.52, 0.0, 0.2))
        eye = Eye(3)
        for name, place, point, wanted, lean in (("floor", (0.18, 0.0, 0.40), (0.5, 0.0, 0.2), (0.5, 0.0, 0.2), 0), ("back", (0.1, 0.05, 0.33), (0.7, 0.05, 0.33), (0.7, 0.05, 0.33), 90)):
            eye(scene, [TABLE, *SHELF], place, point)
            found = scene.where("wrist", 159.5, 119.5)
            self.assertLess(math.dist(found["place"], wanted), 0.015, name)
            self.assertAlmostEqual(found["lean"], lean, delta=4, msg=name)

    def test_a_camera_without_distances_asks_the_map(self):
        scene = self.looks([TABLE, SHELF[0]], around((0.5, 0, 0.2)), (0.5, 0.0, 0.2))
        place = np.array([0.45, 0.1, 1.3])
        scene.look("above", None, LENS, place, facing(place, (0.5, 0.0, 0.2)))
        found = scene.where("above", 159.5, 119.5)
        self.assertLess(math.dist(found["place"], (0.5, 0.0, 0.2)), 0.012)  # on the shelf, not on the table under it
        self.assertFalse(found["sure"])  # between it and the camera there is room that nobody has seen
        self.assertIsNone(scene.where("hall", 1, 1))

    def test_a_board_above_the_room_is_not_looked_through(self):
        boxes = [TABLE, ((0.30, 0.60), (-0.2, 0.2), (0.70, 0.72))]  # the room ends at 0.64, and the camera hangs higher
        scene = self.looks(boxes, [*around((0.45, 0, 0)), *[(x, y, 0.45) for x in (0.05, 0.1) for y in (-0.1, 0.1)]], (0.45, 0.0, 0.0))
        for y in (-0.1, 0, 0.1):
            self.looks(boxes, [(0.05, y, 0.55)], (0.45, 0.0, 0.5), scene=scene)
        place = np.array([0.45, 0.0, 1.1])
        scene.look("above", None, LENS, place, facing(place, (0.45, 0.0, 0.0)))
        self.assertFalse(scene.where("above", LENS[2], LENS[3])["sure"])

    def test_nothing_solid_is_ever_called_empty(self):
        for seed in (1, 2):
            for boxes, point in (([TABLE, *BIN], (0.42, 0.0, 0.05)), ([TABLE, *SHELF], (0.5, 0.0, 0.2)), ([TABLE, ((0.4, 0.43), (0, 0.03), (0, 0.6))], (0.42, 0.0, 0.2))):
                scene = self.looks(boxes, [*around(point), *around(point, 0.3, (0.3,)), np.add(point, (0.02, 0.01, 0.45))], point, seed)
                self.assertGreater(scene.empty.sum(), 60_000)
                self.assertEqual(self.inside(scene, boxes, scene.empty).round(3).tolist(), [], seed)
                # A thin wall is not a cell wide, so no cell of the map may lie on both its sides and be empty.
                for box in boxes[1:]:
                    middle = np.array([np.random.default_rng(seed).uniform(*side, 300) for side in box]).T
                    self.assertTrue(scene.tight(middle, 0.0).all(), (seed, box))

    def test_the_further_away_the_more_room_is_kept(self):
        lowest = []
        for place in ((0.45, 0.0, 0.3), (0.45, 0.0, 0.62)):  # straight down on a table, from 30 cm and from 62
            scene = self.looks([TABLE], [place] * 2, (0.46, 0.0, 0.0))
            column = scene.empty[scene._cells(np.array([[0.46, 0.0, 0.0]]))[0][0][0], :, :][scene.shape[1] // 2]
            lowest.append(float(np.argmax(column) * CELL + scene.low[2]))
        self.assertGreaterEqual(lowest[0], 0.02)
        self.assertGreaterEqual(lowest[1], lowest[0] + 0.01)

    def test_what_was_moved_goes_and_what_is_new_is_there_at_once(self):
        block = ((0.38, 0.44), (-0.03, 0.03), (0.0, 0.08))
        spot = np.array([[0.41, 0.0, 0.06], [0.41, 0.0, 0.08], [0.40, 0.01, 0.08], [0.38, 0.0, 0.05]])  # in it, on top and at its side
        scene = self.looks([TABLE, block], around((0.41, 0, 0.03))[:5], (0.41, 0.0, 0.03))
        self.assertTrue(scene.tight(spot).all())
        for n, place in enumerate(around((0.41, 0, 0.03), 0.4, (0.35, 0.4)), 1):
            Eye(5)(scene, [TABLE], place, (0.41, 0.0, 0.03))
            if not scene.tight(spot).any():
                break
        self.assertLessEqual(n, 7)
        Eye(6)(scene, [TABLE, block], (0.2, 0.1, 0.4), (0.41, 0.0, 0.03))
        self.assertTrue(scene.tight(spot, 0.01)[0])

    def test_the_robot_itself_is_no_part_of_the_place(self):
        arm = ((0.36, 0.40), (-0.02, 0.02), (0.2, 0.64))
        points = np.array([[x, y, z] for x in (0.36, 0.38, 0.4) for y in (-0.02, 0, 0.02) for z in np.arange(0.2, 0.64, 0.02)])
        own, face = (points, np.zeros(len(points), bool)), np.array([[0.36, 0.0, 0.3]])
        seen = lambda scene: bool(scene.solid[scene._cells(face)[0]][0])
        look = lambda scene, own: Eye(1)(scene, [TABLE, arm], (0.15, 0.0, 0.45), (0.45, 0.0, 0.1), own=own)
        told, untold = Scene(ROOM), Scene(ROOM)
        look(told, own)
        look(untold, None)
        self.assertEqual((seen(told), seen(untold)), (False, True))
        look(untold, own)  # what was taken for a thing there before goes too
        self.assertFalse(seen(untold))
        self.assertTrue(told.tight(points).all())  # but that an arm was somewhere is no proof that there is room

    def test_what_is_told_to_be_glass_is_closed_though_the_camera_sees_through_it(self):
        pane = np.array([[0.45, y, z] for y in (-0.1, 0.1) for z in (0.05, 0.3)])
        scene, shots = self.looks([TABLE], around((0.45, 0, 0.1)), (0.45, 0.0, 0.1)), []
        self.assertFalse(scene.tight(np.array([[0.45, 0.0, 0.15]]))[0])  # the pane is no box here, just as no camera sees it
        for place in ((0.1, 0.1, 0.4), (0.2, -0.3, 0.45)):
            axes = facing(place, (0.45, 0.0, 0.1))
            right, down, ahead = ((pane - place) @ axes).T
            corners = np.stack([right / ahead * LENS[0] + LENS[2], down / ahead * LENS[1] + LENS[3]], axis=1)
            shots.append(((None, LENS, np.array(place), axes), cv2.convexHull(corners.astype(np.float32))[:, 0], SIZE))
        scene.shut(shots, keep=np.array([[0.45, 0.0, 0.05]]))
        where = np.array([[0.45, 0.0, 0.2], [0.45, 0.06, 0.25], [0.3, 0.2, 0.25], [0.45, 0.0, 0.06]])  # in it, in it, beside it, at an arm at rest
        self.assertEqual(scene.tight(where).tolist(), [True, True, False, False])
        self.assertTrue(scene.tight(where[:1], beside=True)[0])
        self.assertTrue(scene.tight(where[:1], told=True)[0])
        self.looks([TABLE], around((0.45, 0, 0.1)), (0.45, 0.0, 0.1), scene=scene)
        self.assertTrue(scene.tight(where[:1])[0])  # and more looks through it do not open it

        # A picture that shows only a part of the pane says nothing of the rest.
        half, (shot, corners, size) = Scene(ROOM), shots[1]
        self.looks([TABLE], around((0.45, 0, 0.1)), (0.45, 0.0, 0.1), scene=half)
        far, lens, place, axes = shot
        cut = (far, (lens[0], lens[1], lens[2] - corners[:, 0].mean(), lens[3]), place, axes)
        half.shut([shots[0], (cut, np.maximum(corners - [corners[:, 0].mean(), 0], 0), size)], keep=np.zeros((1, 3)))
        self.assertEqual(half.tight(np.array([[0.45, 0.08, 0.2], [0.45, -0.08, 0.2]])).tolist(), [True, True])

    def test_somebody_s_word_that_there_is_room_does_not_reach_down_to_the_table(self):
        scene = Scene(ROOM)
        scene.tell(np.array([[0.4, y, 0.12] for y in np.arange(-0.1, 0.1, 0.02)]), 0.10)
        self.assertEqual(scene.tight(np.array([[0.4, 0.0, 0.12], [0.4, 0.05, 0.18], [0.4, 0.0, 0.07], [0.4, 0.0, 0.04]])).tolist(), [False, False, True, True])

    def test_somebody_s_word_lasts_when_a_part_is_forgotten_but_not_against_what_a_camera_sees(self):
        scene, here = Scene(ROOM), np.array([[0.4, 0.0, 0.25]])
        scene.tell(here, 0.10)
        scene.forget((0.2, -0.2, 0.0), (0.6, 0.2, 0.5))
        self.assertFalse(scene.tight(here)[0])  # or a hand at rest would stand in room that nobody knows, and never leave
        self.looks([TABLE, ((0.38, 0.42), (-0.02, 0.02), (0.0, 0.26))], around((0.4, 0, 0.2)), (0.4, 0.0, 0.2), scene=scene)
        self.assertTrue(scene.tight(here)[0])

    def test_forgetting_a_part(self):
        scene = self.looks([TABLE], around((0.4, 0, 0)), (0.4, 0.0, 0.0))
        self.assertFalse(scene.tight(np.array([[0.4, 0.0, 0.2]]))[0])
        scene.forget((0.35, -0.05, 0.15), (0.45, 0.05, 0.25))
        self.assertEqual(scene.tight(np.array([[0.4, 0.0, 0.2], [0.4, 0.0, 0.1]])).tolist(), [True, False])


    def test_a_lens_that_bends_the_picture(self):
        bent = rays_of((400.0, 400.0, 320.0, 240.0, -0.12), 600.0, 60.0)
        self.assertTrue(np.allclose(bent[:2] * (1 - 0.12 * (bent[:2] ** 2).sum()), [0.7, -0.45], atol=1e-6))
        self.assertGreater(bent[0], 0.7)
        self.assertEqual(rays_of((400.0, 400.0, 320.0, 240.0), 600.0, 60.0).round(9).tolist(), [0.7, -0.45, 1.0])


class Places(unittest.TestCase):
    def scene(self, boxes, point, more=()):
        scene, eye = Scene(ROOM), Eye(2)
        for place in [*around(point), *more]:
            eye(scene, boxes, place, point)
        return scene

    def test_a_bin_ends_at_its_walls(self):
        one = regions.surface(self.scene([TABLE, *BIN], (0.42, 0.0, 0.05), [(0.42, 0.02, 0.55), (0.35, -0.05, 0.5), (0.5, 0.05, 0.5)]), (0.42, 0.0, 0.0))
        self.assertLess(math.dist(one["place"], (0.425, 0, 0)), 0.02)
        for size, wanted in zip(one["size"], (0.246, 0.232)):
            self.assertAlmostEqual(size, wanted, delta=0.035)
        self.assertAlmostEqual(one["walls"], 0.15, delta=0.025)
        self.assertIn("with walls 1", regions.words("bin", one))

    def test_a_shelf_floor_has_room_above_it(self):
        scene = self.scene([TABLE, *SHELF], (0.5, 0.0, 0.2), [(0.15, 0.1, 0.3), (0.15, -0.1, 0.42), (0.3, 0.0, 0.62), (0.5, 0.1, 0.63), (0.5, -0.1, 0.63)])
        lower, upper = regions.surface(scene, (0.5, 0, 0.2)), regions.surface(scene, (0.5, 0, 0.5))
        self.assertAlmostEqual(lower["free"], 0.28, delta=0.03)
        self.assertEqual((lower["way"], upper["free"]), (None, None))
        self.assertAlmostEqual(upper["place"][2], 0.5, delta=0.01)
        for y in (-0.1, 0.0, 0.1):  # now also from below. Then it is still the upper side that things lie on
            Eye(7)(scene, [TABLE, *SHELF], (0.2, y, 0.3), (0.52, 0.0, 0.48))
        self.assertGreater(regions.surface(scene, (0.5, 0, 0.47))["lean"], 170)
        self.assertLess(regions.surface(scene, (0.5, 0, 0.49))["lean"], 5)

    def test_what_the_ai_says(self):
        class Brain:
            def __init__(self, said):
                self.said = said

            def _ask(self, talk, tools, wait, stopped):
                self.talk = talk
                return self.said, [7, 3]

        call = lambda places, clear=(): {"tool_calls": [{"function": {"name": "name_places", "arguments": json.dumps({"places": places, "see_through": clear})}}]}
        good = {"name": " left  bin ", "picture": 1, "point": [250, 1200], "can_move": False}
        brain = Brain(call([good, dict(good, name="tray", picture=3), dict(good, point="here"), {"name": "x"}, good]))
        found, clear, tokens = regions.ask(brain, "Pack the jars", [b"a", b"b"], None)
        self.assertEqual((found, tokens), ([dict(name="left bin", picture=0, point=(1.0, 0.25), can_move=False)], [7, 3]))
        self.assertIn("Pack the jars", brain.talk[0]["content"][0]["text"])
        for odd in (None, {"content": "No."}, {"tool_calls": [{"function": {"arguments": "{"}}]}, call("none")):
            self.assertEqual(regions.ask(Brain(odd), "", [b"a"], None)[:2], ([], {}))
        pane = {"name": "glass door", "picture": 1, "corners": [[0, 0], [0, 500], [1000, 500], [1000, 0]]}
        clear = regions.ask(Brain(call([], [pane, dict(pane, picture=2), dict(pane, corners=[[1, 2]]), dict(pane, picture=5), "x"])), "", [b"a", b"b"], None)[1]
        self.assertEqual(clear, {"glass door": [(0, [(0.0, 0.0), (0.5, 0.0), (0.5, 1.0), (0.0, 1.0)]), (1, [(0.0, 0.0), (0.5, 0.0), (0.5, 1.0), (0.0, 1.0)])]})


if __name__ == "__main__":
    unittest.main()
