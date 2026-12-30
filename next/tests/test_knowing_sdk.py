"""The robot gets to know a place by itself: the real program from Start to the job, with pretend arms and pictures.

Needs the maker's SDK, for the model of the arms. The arms go where they are sent at once, and the cameras see the ground
and two boxes in place of the hands. Nothing is simulated or drawn.
"""

import functools
import json
import math
import random
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from .bench import unittest

try:
    import cv2
    import i2rt  # noqa: F401
    import mujoco  # noqa: F401
    import numpy as np
except ImportError:
    raise unittest.SkipTest("Needs the maker's SDK and OpenCV")

from station import eyes, knowing, robot, selfsee, setups
from station.yam import Gap, Reach

from .test_selfsee import Hand, camera

GROUND = 0.012  # where it really is. The setup says 0
CELL = {"setup": "two-yams", "cameras": {"above": {"source": "0"}, "wrist": {"source": "realsense:1"}, "wrist2": {"source": "realsense:2"}}}


class Tips(Hand):
    """`selfsee.Model` for hands that are boxes."""

    def __init__(self, gap, sizes=()):
        self.reach = Reach(gap)

    def corners(self, row, arm=0):
        (x, y, z), _, turn, _ = self.reach.hands(row)[arm]
        return Hand.corners((x, y, z, math.radians(turn), 1))

    def middle(self, arm, *rows):
        return np.mean([self.corners(row, arm).mean(axis=0) for row in rows], axis=0)

    def changes(self, seen_by, arm, before, after):
        mask = np.zeros(seen_by.size[::-1], np.uint8)
        cv2.fillConvexPoly(mask, cv2.convexHull(np.round(seen_by.pixels(self.corners(before, arm))).astype(np.int32)), 1)
        return mask.astype(bool)

    def close(self):
        pass


class Arm:
    lag, stuck, fault = (0.3,) * 6, (0.15,) * 6, None

    def __init__(self):
        self.pose, self.least = [0.0] * 6 + [1.0], 0.0

    def read(self):
        return [*self.pose[:6], max(self.pose[6], self.least)]

    def send(self, pose):
        self.pose = list(pose)

    state, heat = lambda self: "simulation", lambda self: None
    free = close = lambda self: None


class Lens:
    """One pretend camera. It shows the open hands as boxes over a ground that never changes, and paints that in no time."""

    def __init__(self, place, view):
        self.place, self.view, r = place, view, np.random.default_rng(7)
        ground = cv2.resize(r.uniform(60, 200, (60, 80, 3)), (640, 480), interpolation=cv2.INTER_CUBIC)
        self.ground = [np.clip(ground + r.normal(0, 2, ground.shape), 0, 255).astype(np.uint8) for _ in range(6)]
        self.count, y, x = 0, *np.mgrid[0:48, 0:64] * 10
        self.ways = np.stack([(x - 319.5) / 430, (y - 239.5) / 430, np.ones(x.shape)], axis=-1)

    def read(self):
        time.sleep(0.02)
        for _ in range(4):  # a busy computer paints so slowly that the arms have gone on meanwhile
            row = self._row()
            shot = self._paint(row)
            if self._row() == row:
                break
        self._sign(shot[0])
        return shot

    def _row(self):
        with self.place.lock:
            return self.place.arms[0].read() + self.place.arms[1].read()

    def _paint(self, row):
        place = self.place
        self.ground.append(self.ground.pop(0))
        self.count += 1
        picture = self.ground[0].copy()
        if self.view != "above":
            with place.lock:
                at, axes = place.true.reach.frame(row, {"wrist": "left_camera", "wrist2": "right_camera"}[self.view])
            down = self.ways @ axes[2]
            far = np.where(down < -0.05, (GROUND - at[2]) / np.minimum(down, -0.05), 0).astype(np.float32)
            return picture, cv2.resize(far, (640, 480), interpolation=cv2.INTER_NEAREST), (430.0, 430.0, 319.5, 239.5)
        if place.camera is not place.first:  # what stands there moves in the picture too
            picture = np.roll(picture, 40, axis=1)
        with place.lock:
            for k in (0, 1):
                if row[7 * k + 6] > 0.5:
                    spots = np.round(place.camera.pixels(place.true.corners(row, k))).astype(np.int32)
                    cv2.fillConvexPoly(picture, cv2.convexHull(spots), ((210, 40, 30), (30, 60, 220))[k])
        if place.covered or place.light != 1:
            picture = (picture * (0.02 if place.covered else place.light) + 50 * place.covered).astype(np.uint8)
        return picture, None, None

    def _sign(self, picture):
        """No two pictures of a camera are the same."""
        picture[:8, self.count % 80 * 8 :][:, :8] = 255

    def close(self):
        pass


class Brain:
    """An AI that finds one place in the picture from above, and is done."""

    name = "Pretend"

    def __init__(self, place):
        self.place, self.runs, self.found = place, 0, None

    def run(self, hands, prompt, stopped, seconds):
        self.runs += 1
        hands.eyes.look()
        spot = self.place.camera.pixels([[0.35, -0.2, GROUND]])[0]
        self.found = hands.call("where", {"view": "above", "points": [[float(v) for v in spot]]})[0][0]
        self.seen = hands.eyes.spot("above", *spot)
        hands.call("finish", {"done": True, "note": "Done."})
        return dict(ended="finished", calls=2)


class Place:
    """Where the robot stands, which is not quite what its cell.json says."""

    def __init__(self, test, folder, cell=CELL, right=(0.012, -0.625, 0.004), turn=2.0):
        if not (folder / "cell.json").is_file():
            (folder / "cell.json").write_text(json.dumps(cell))
        self.cell, self.lock = setups.full(json.loads((folder / "cell.json").read_text())), threading.Lock()
        told = robot.gap_of(self.cell)
        one = self.cell["arms"] == 1
        self.true = Tips(told if one else Gap(gap=0.05, right=right, turn=turn))
        self.arms, self.light, self.covered = [Arm(), setups.Nobody(told.arm) if one else Arm()], 1.0, False
        self.first = self.camera = camera((0.46, -0.28, 1.12), (0.36, -0.31, 0), 370)
        names = {str(one["source"]): view for view, one in self.cell["cameras"].items()}
        for change in (patch.object(selfsee, "Model", Tips), patch.object(eyes, "_open", lambda source: Lens(self, names[str(source)])),
                       patch.multiple(knowing, STEP=0.05, PLACES=(11, 7), PROOF=4)):
            change.start()
            test.addCleanup(change.stop)
        self.eyes = eyes.Eyes({view: {k: v for k, v in one.items() if k != "words"} for view, one in self.cell["cameras"].items()}, Reach(told),
                              lambda: self.arms[0].read() + self.arms[1].read(), told.room[2][0])
        self.brain, self.guard = Brain(self), True
        self.robot = robot.Robot(folder, self.arms, self.eyes, told, Reach(told), lambda: self.guard, right=told.right, brain=self.brain, cell=self.cell,
                                 table=told.room[2][0])
        self.robot.job.write(title="Cups", do="Put the cup on the plate.")
        test.addCleanup(self.robot.quit)

    def until(self, step):
        """Wait until it has been at so many places."""
        end = time.monotonic() + 60
        while time.monotonic() < end and (self.robot.knowing.now or dict(step=0))["step"] < step:
            time.sleep(0.01)

    def wait(self, *phases, seconds=300):
        until = time.monotonic() + seconds
        while time.monotonic() < until and not (self.robot.phase in phases and not self.robot.now):
            time.sleep(0.02)
        return self.robot.state()


def patient(test):
    """A computer that is busy with other things may stop the arms by itself. Then once more, from the beginning."""
    @functools.wraps(test)
    def tried(self):
        for last in (False, False, True):
            try:
                return test(self)
            except AssertionError as problem:
                if last or not any(words in str(problem) for words in ("is not running", "was interrupted", "too old", "stopped renewing")):
                    raise
            self.doCleanups()
            self.setUp()
    return tried


class Knows(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    @patient
    def test_the_first_start_measures_and_then_does_the_job(self):
        place = Place(self, self.folder)
        self.assertTrue(place.robot.state()["unseen"])
        place.robot.start()
        self.assertEqual(place.robot.phase, "knowing")
        self.assertEqual(place.robot.state()["knowing"], {"step": 0, "steps": 15})
        until = time.monotonic() + 300
        while not place.brain.runs and time.monotonic() < until and place.robot.phase != "held" and not place.robot.trouble:
            time.sleep(0.02)  # it is ready for a moment between the two
        state = place.wait("ready", "held")
        self.assertEqual((state["phase"], state["why"], place.brain.runs), ("ready", None, 1))
        self.assertLess(math.dist(place.brain.seen, (0.35, -0.2, GROUND)), 0.015)
        self.assertIn("about right", place.brain.found)
        # The right arm stands and looks where it really does, and all of it is kept for the next start of the program.
        kept = json.loads((self.folder / "cell.json").read_text())
        self.assertLess(math.dist(kept["right_foot"], (0.012, -0.625, 0.004)), 0.01)
        self.assertAlmostEqual(kept["right_turn"], 2.0, delta=0.7)
        self.assertAlmostEqual(kept["room"][2][0], GROUND, delta=0.003)
        self.assertEqual((len(kept["cameras"]["above"]["measured"][0]), len(kept["cameras"]["above"]["lens"])), (4, 4))
        self.assertEqual(place.robot.apart.right, tuple(kept["right_foot"]))
        again = Place(self, self.folder)
        self.assertIsNone(again.robot.knowing.wanted())
        self.assertFalse(again.robot.state()["unseen"])

        # Somebody pushed the camera: it notices, and measures again before the next try.
        place = again
        place.camera = camera((0.36, -0.26, 1.12), (0.28, -0.29, 0), 370)
        time.sleep(0.1)
        self.assertIn('"above" was moved', place.eyes.moved())
        self.assertIsNone(place.robot.measure_again())
        self.assertEqual(place.robot.phase, "ready")
        self.assertIsNone(place.eyes.moved())
        place.eyes.look()
        self.assertLess(math.dist(place.eyes.spot("above", *place.camera.pixels([[0.35, -0.2, GROUND]])[0]), (0.35, -0.2, GROUND)), 0.015)

    @patient
    def test_what_a_person_can_do_is_said_in_one_sentence(self):
        place = Place(self, self.folder, {"setup": "one-yam", "cameras": {"above": {"source": "0"}, "wrist": None}})
        for change, words in ((dict(covered=True), "Something covers the camera above. Uncover it"), (dict(light=0.05), "too dark for the camera above")):
            place.covered, place.light = change.get("covered", False), change.get("light", 1.0)
            place.robot.start()
            state = place.wait("ready", "held")
            self.assertEqual((state["phase"], words in str(state["why"])), ("ready", True), state["why"])
            self.assertEqual((place.brain.runs, place.robot.cell["known"]), (0, None))
            self.assertEqual(state["setup"]["cameras"], ["above"])  # now a person may show it instead
        place.light, place.arms[0].least = 1.0, 0.3
        place.robot.start()
        self.assertIn("left hand holds something. Take it out", place.wait("ready", "held")["why"])
        self.assertTrue(place.robot.pair.resting())

    @patient
    def test_stop_holds_and_the_other_button_goes_back(self):
        place = Place(self, self.folder)
        place.robot.start()
        place.until(2)
        place.robot.end()
        self.assertTrue(place.robot.state()["ending"])
        state = place.wait("ready", "held")
        self.assertEqual((state["phase"], state["why"], place.brain.runs), ("ready", None, 0))
        place.robot.start()
        place.until(1)
        place.robot.stop()
        state = place.wait("held")
        self.assertIn("Somebody pressed Stop", state["why"])
        self.assertFalse(place.robot.pair.resting())
        place.robot.back(True)
        state = place.wait("ready", "held")
        self.assertEqual((state["phase"], state["why"]), ("ready", None))

    @patient
    def test_a_camera_that_fails_on_the_way_ends_it_before_a_hand_goes_down(self):
        """The robot goes by what its cameras measured. With an old picture it does not know any more how low the ground is."""
        place = Place(self, self.folder)
        down, lens = [], place.eyes.open["wrist"]
        with patch.object(knowing.Look, "_down", lambda one, hands: down.append(time.monotonic()) or []):
            place.robot.start()
            place.until(2)
            lens.read = lambda: 1 / 0
            failed = time.monotonic()
            state = place.wait("ready", "held", seconds=30)
        self.assertIn("camera on the left hand", state["why"] or "")
        self.assertLess(max(down) - failed, 2)
        self.assertEqual((place.brain.runs, place.robot.cell["known"]), (0, None))

    def test_a_right_arm_that_faces_the_left_one_can_be_turned_either_way(self):
        look, one = knowing.Look.__new__(knowing.Look), camera((0.4, 0, 1), (0.4, 0, 0), 400)
        look.np, look.cameras, look.pairs, look.model, seen = np, {"above": one}, {"above": [(1,)] * 9}, None, [0.004] * 9
        look.robot = SimpleNamespace(apart=SimpleNamespace(one=False, right=(0.94, 0.0, 0.0), turn=180.0))
        look.see = SimpleNamespace(proof=lambda *_: seen)
        for turn, right in ((3.0, -177.0), (-3.0, 177.0)):
            one.foot = np.array([0.01, -0.02, 0, math.radians(turn)])
            self.assertEqual(look._foot(), dict(right_foot=[0.95, -0.02, 0.0], right_turn=right))  # -180 to 180, or `Gap` does not take it
        seen[:5] = [math.inf] * 5
        with self.assertRaisesRegex(knowing.Unsure, "does not stand where this setup has it"):
            look._foot()
        seen[4:] = []
        self.assertEqual(look._foot(), {})  # it hardly sees that hand

    def test_hands_that_nod_down_at_rest_do_not_keep_it_from_starting(self):
        """Between two tries the hands of these arms sink a few centimetres. Station begins from where they really are."""
        told = robot.gap_of(setups.full(CELL))
        places = knowing.Places(told, Reach(told), random.Random(5))
        nodding = [x - 0.246 if n % 7 == 3 else x for n, x in enumerate(places.start)]
        self.assertLess(places.lowest(nodding), places.least - 0.03)
        self.assertTrue(any(places.way(nodding, places.one()) for _ in range(6)))

    def test_it_stays_high_and_apart_until_it_knows(self):
        told = robot.gap_of(setups.full(CELL))
        places, true = knowing.Places(told, Reach(told), random.Random(5)), Tips(Gap(gap=0.05, right=(0.02, -0.63, -0.01), turn=4.0))
        apart, pose = Gap(gap=0.02, right=(0.02, -0.63, -0.01), turn=4.0), places.start
        for _ in range(12):
            goal = places.one()
            rows = places.way(pose, goal)
            if not rows:
                continue
            for n, row in enumerate(rows):
                self.assertTrue(apart(row), "Also where the right arm really stands it is far enough from the left one")
                if places.lowest(row) < knowing.SAFE:
                    self.assertIs(pose, places.start)
                    self.assertLess(n, len(rows) * 0.8)
            pose = goal
            self.assertGreater(min(corner[2] for k in (0, 1) for corner in true.corners(goal, k)), 0.12)


if __name__ == "__main__":
    unittest.main()
