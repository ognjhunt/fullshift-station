"""What Station notices by itself before and during a try: cameras out of place, hands that do not do what they were told, and what the
Office hears of it. Pretend arms and drawn pictures only."""

import sys
import tempfile
import time
import unittest
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from station import agent, robot
from station.arms import YAM
from station.files import Trouble

if not find_spec("numpy"):
    raise unittest.SkipTest("Needs numpy")

import numpy as np

from station import eyes, placed

LENS = (300.0, 300.0, 160.0, 120.0)
ROOM = ((-0.4, 0.8), (-1.0, 0.4), (0.0, 1.1))


def turned(degrees, about=0):
    """Axes of a camera that looks straight down with ahead on top, turned a little: right, down and ahead of it."""
    c, s = np.cos(np.radians(degrees)), np.sin(np.radians(degrees))
    tilt = [[[1, 0, 0], [0, c, -s], [0, s, c]], [[c, 0, s], [0, 1, 0], [-s, 0, c]]][about]
    return np.array(tilt) @ [[0.0, -1.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 0.0, -1.0]]


class Table:
    """Eyes over a flat table. `really` is where each camera is, and `said` where it is said to be. A box may lie on the table."""

    table = 0.0

    def __init__(self, box=None, noise=0.001, ends=None):
        self.said = {"above": (np.array([0.3, -0.3, 0.9]), turned(0)), "wrist": (np.array([0.25, 0.0, 0.3]), turned(35, 1))}
        self.really, self.box, self.noise, self.random = dict(self.said), box, noise, np.random.default_rng(3)
        self.ends = ends  # metres ahead: beyond it there is only the floor, 80 cm lower
        self.views = ("above", "wrist")
        self.cameras = {"above": {"measured": np.hstack([self.said["above"][1], self.said["above"][0][:, None]]).tolist()}, "wrist": {"on": "left"}}
        self.stuck, self.dark, self.dead, self.slow, self.count, self.shots = False, False, (), (), 0, {}
        self.take()

    def tells(self, view):
        return True

    def _shape(self, view):
        return 4

    @property
    def newest(self):
        """The cameras go on by themselves, but for the dead ones."""
        self.take()
        return self.shots

    def take(self):
        self.count += not self.stuck
        y, x = np.mgrid[0:240, 0:320]
        rays, old, self.shots = np.stack([(x - 160) / 300, (y - 120) / 300, np.ones_like(x, float)], -1), self.shots, {}
        for view, (place, axes) in self.really.items():
            way = rays @ axes.T
            depth = np.where(way[..., 2] < -0.05, -place[2] / np.minimum(way[..., 2], -1e-6), 0.0)
            if self.ends:
                floor = (-0.8 - place[2]) / np.minimum(way[..., 2], -1e-6)
                depth = np.where((place[0] + way[..., 0] * depth > self.ends) & (depth > 0), floor, depth)
            if self.box:  # something flat and high that lies on a part of the table
                (low, high), top = self.box
                over = (top - place[2]) / np.minimum(way[..., 2], -1e-6)
                at = place[0] + way[..., 0] * over
                depth = np.where((at > low) & (at < high) & (depth > 0), over, depth)
            picture = np.random.default_rng(self.count).integers(0, 9 if self.dark else 200, (240, 320, 3), np.uint8)
            if view in old and (view in self.dead or view in self.slow and time.monotonic() - old[view][0] < 0.5):
                self.shots[view] = old[view]
                continue
            self.shots[view] = (time.monotonic(), picture, depth + self.random.normal(0, self.noise, depth.shape) * (depth > 0), LENS)

    def look(self):
        time.sleep(0.002)
        self.take()
        self.kept = {view: (*shot, [0.0] * 14) for view, shot in self.shots.items()}
        return {view: b"" for view in self.views}


class Before(unittest.TestCase):
    def look(self, eyes, kept=None, rows=()):
        reach = SimpleNamespace(frame=lambda pose, body: eyes.said["wrist"])
        one = SimpleNamespace(eyes=eyes, reach=reach, apart=SimpleNamespace(room=ROOM), health=SimpleNamespace(kept={}, rows=rows))
        return placed.look(one, kept or {}, Path("/nowhere"))

    def test_nothing_is_wrong_and_nothing_is_said(self):
        found, kept = self.look(Table())
        self.assertEqual((found, sorted(kept)), ([], ["above", "wrist"]))
        for noise in (0.001, 0.004):
            self.assertEqual(self.look(Table(noise=noise), kept)[0], [])

    def test_a_camera_that_was_turned_is_named_and_stops_the_start(self):
        _, kept = self.look(Table())
        for view, words in (("above", "camera above has moved"), ("wrist", "camera on the left hand has moved")):
            for about in (0, 1):
                eyes = Table()
                place, axes = eyes.said[view]
                eyes.really[view] = place, turned(4 if view == "above" else 35 + 4 * about, about) if view == "above" or about else axes @ turned(0).T @ turned(5, 0)
                (what, do, stop), = self.look(eyes, kept)[0]
                self.assertIn(words, what)
                self.assertTrue(stop and "call Fullshift" in do)

    def test_its_own_error_from_the_first_day_does_not_count(self):
        eyes = Table()
        eyes.really["above"] = eyes.said["above"][0] + [0, 0, 0.02], eyes.said["above"][1]  # it has always measured 2 cm too far
        found, kept = self.look(eyes)
        self.assertEqual(found, [])
        self.assertEqual(self.look(eyes, kept)[0], [])

    def test_a_lower_table_is_not_a_moved_camera(self):
        _, kept = self.look(Table())
        eyes = Table()
        eyes.really = {view: (place + [0, 0, 0.03], axes) for view, (place, axes) in eyes.said.items()}
        self.assertIn("table is 3 cm lower", self.look(eyes, kept)[0][0][0])

    def test_a_table_that_was_written_down_too_low_is_said(self):
        eyes = Table()
        eyes.really = {view: (place - [0, 0, 0.1], axes) for view, (place, axes) in eyes.said.items()}
        (what, _, stop), = self.look(eyes)[0]
        self.assertIn("10 cm higher than was written down", what)
        self.assertFalse(stop)

    def test_things_that_cover_the_table_are_no_news(self):
        _, kept = self.look(Table())
        for box in (((0.0, 0.35), 0.06), ((-1, 2), 0.1)):
            self.assertEqual(self.look(Table(box=box), kept)[0], [], box)

    def test_a_camera_that_shows_nothing_new_or_nothing_at_all(self):
        for change, words in ((dict(stuck=True), "same picture again"), (dict(dark=True), "only black"), (dict(dead=("above",)), "above gives no picture")):
            eyes = Table()
            vars(eyes).update(change)
            eyes.take()
            self.assertIn(words, self.look(eyes)[0][0][0])

    def test_a_camera_that_has_only_just_gone_is_named_and_no_other(self):
        eyes = Table()
        eyes.dead = ("above",)  # its last picture is fresh
        self.assertEqual([what for what, *_ in self.look(eyes)[0]], ["The camera above gives no picture"])

    def test_a_slow_camera_is_said_and_no_reason_to_stop(self):
        eyes = Table()
        eyes.slow = ("wrist",)
        for usual, found in ((12, [("The camera on the left hand sends only few pictures", False)]), (2, [])):  # one that is always slow is no news
            rows = [dict(kind="up"), dict(kind="try", n={"wrist.rate": usual})]
            self.assertEqual([(what, stop) for what, _, stop in self.look(eyes, rows=rows)[0]], found)

    def test_a_hand_camera_that_does_not_fit_its_arm(self):
        eyes = Table()
        eyes.look()
        reach, gap = SimpleNamespace(frame=lambda pose, body: eyes.said["wrist"]), SimpleNamespace(room=ROOM)
        self.assertEqual(placed.odd(eyes, reach, gap), [])
        right = eyes.said["wrist"]
        for said in ((right[0] - [0, 0, 0.1], right[1]), (right[0], turned(5, 1))):  # the arm says that it went down or turned, and its camera did not
            eyes.said["wrist"] = said
            words, = placed.odd(eyes, reach, gap)
            self.assertIn("camera on the left hand", words)
        eyes.said["wrist"], eyes.box = right, ((-1, 2), 0.1)
        eyes.look()
        self.assertEqual(placed.odd(eyes, reach, gap), [])  # a thing that fills the picture


    def test_a_table_that_is_smaller_than_the_room_is_no_trouble(self):
        reach, gap = SimpleNamespace(frame=lambda pose, body: eyes.said["wrist"]), SimpleNamespace(room=ROOM)
        for ends in (0.35, 0.45, 0.6):
            eyes = Table(ends=ends)
            found, kept = self.look(eyes)
            self.assertEqual((found, self.look(eyes, kept)[0], placed.odd(eyes, reach, gap)), ([], [], []), ends)

    def test_what_is_wrong_on_the_first_day_stays_wrong_until_a_person_accepts_it(self):
        eyes = Table()
        eyes.really["above"] = eyes.said["above"][0], turned(9)
        found, kept = self.look(eyes)
        self.assertTrue(found[0][2])
        self.assertTrue(self.look(eyes, kept)[0])
        one = SimpleNamespace(eyes=eyes, reach=SimpleNamespace(frame=lambda pose, body: eyes.said["wrist"]), apart=SimpleNamespace(room=ROOM), health=SimpleNamespace(kept={}, rows=()))
        self.assertEqual(self.look(eyes, placed.look(one, {}, Path("/nowhere"), accept=True)[1])[0], [])


class Pretend:
    """Arms that are where they are told to be, but for what a test changes."""

    row = YAM.row

    def __init__(self):
        self.target, self.pose, self.arms = [0.0] * 6 + [1.0] + [0.0] * 6 + [1.0], [0.0] * 6 + [1.0] + [0.0] * 6 + [1.0], (object(), object())

    def by_word(self, attempt):
        pass

    def commanded(self, attempt):
        return tuple(self.target)

    def measured(self):
        return tuple(self.pose)

    def resting(self):
        return False

    def left(self, attempt):
        return 0


class OnTheWay(unittest.TestCase):
    def setUp(self):
        reach = SimpleNamespace(arm=YAM, opening=0.1, one=False, hands=lambda pose: [((pose[0], 0.0, pose[1]), 90, 0, 0), ((0.0, -0.6, 0.3), 90, 0, 0)])
        self.pair = Pretend()
        self.hands, self.time = agent.Hands(self.pair, reach, SimpleNamespace(views=("above",)), "a", SimpleNamespace(read=lambda: {"round": ""})), 100.0
        clock = patch.object(agent, "time", SimpleNamespace(monotonic=lambda: self.time, sleep=time.sleep))
        clock.start()
        self.addCleanup(clock.stop)

    def feel(self, seconds=0, **now):
        self.time += seconds
        for k, value in now.items():
            self.pair.pose[int(k[1:])] = value
        self.hands.fresh = []
        self.hands._feel(still=True)
        return self.hands.fresh

    def grip(self, wide=0.4):
        self.feel()
        self.pair.target[6] = 0.0
        self.feel()
        self.assertEqual(self.feel(_6=wide) + self.feel() + self.feel(0.4), [])

    def test_a_part_that_is_lost_on_the_way(self):
        self.grip()
        self.assertEqual(self.feel(_6=0.4), [])
        self.assertIn("lost what it held", self.feel(_6=0.0)[0])
        self.assertEqual(self.feel(_6=0.0), [])  # once is enough

    def test_a_thin_thing_is_not_lost_because_its_reading_trembles(self):
        self.grip(0.0205)
        self.assertTrue(self.hands.gripped)
        self.assertEqual([self.feel(0.1, _6=wide) for wide in (0.0195, 0.0205, 0.0195)], [[]] * 3)
        self.assertFalse(self.hands.broke)

    def test_a_soft_thing_that_is_pressed_thin_is_still_held(self):
        self.grip(0.04)
        self.assertEqual(self.feel(_6=0.017) + self.feel(0.4), [])

    def test_an_empty_hand_that_closes_slowly_has_lost_nothing(self):
        self.feel()
        self.pair.target[6] = 0.0
        self.assertEqual([self.feel(0.1, _6=wide) for wide in (0.9, 0.7, 0.5, 0.3, 0.1, 0.0, 0.0)], [[]] * 7)

    def test_letting_go_on_purpose_is_no_loss(self):
        self.grip()
        self.pair.target[6] = 1.0
        self.assertEqual(self.feel(_6=1.0) + self.feel(_6=1.0), [])

    def test_a_soft_part_that_gives_way_a_little_is_none_either(self):
        self.grip()
        self.assertEqual(self.feel(_6=0.3) + self.feel(_6=0.25), [])

    def test_fingers_that_slide_open_or_stick(self):
        self.grip()
        self.assertIn("slid open by itself", self.feel(_6=0.6)[0])
        self.pair.target[6] = 1.0
        self.feel()
        self.assertIn("did not open", self.feel(_6=0.6)[0])
        with self.assertRaisesRegex(ValueError, "did not open"):
            self.hands._finish(True, "Done")

    def test_fingers_that_do_not_close(self):
        self.pair.target[6] = 0.0
        self.feel()
        self.assertIn("did not close", self.feel(_6=1.0)[0])

    def test_a_hand_that_stops_beside_its_place(self):
        self.assertEqual(self.feel(_0=0.02), [])
        self.assertIn("Something may be in its way", self.feel(_0=0.05)[0])
        self.assertIn("too heavy", self.feel(_0=0.0, _1=-0.05)[0])
        self.assertIn("under it", self.feel(_1=0.05)[0])
        self.assertEqual(len(self.hands.saw), 3)

    def test_done_with_a_hand_still_among_the_things(self):
        self.hands.gripped, self.hands.sequence = True, 1
        with patch.object(self.hands, "home"), patch.object(self.pair, "done", lambda attempt: True, create=True):
            with self.assertRaisesRegex(ValueError, "left hand is still down .* Lift it"):
                self.hands._finish(True, "Done")
            self.hands._finish(True, "Done")
        self.assertTrue(self.hands.result["done"])

    def test_what_a_robot_model_held_under_its_boss_counts_too(self):
        self.pair.pose[1] = self.pair.target[1] = 0.3
        self.hands.sequence, self.hands.watch.felt["held"] = 9, 1
        self.hands._unlikely()

    def test_done_without_ever_holding_anything_is_asked_about_once(self):
        self.pair.pose[1] = self.pair.target[1] = 0.3
        with self.assertRaisesRegex(ValueError, "No arm has moved"):
            self.hands._finish(True, "All done")
        self.hands.sequence = 1
        with self.assertRaisesRegex(ValueError, "No hand felt that it held anything"):
            self.hands._finish(True, "All done")
        self.assertEqual(self.hands.saw, [])  # it is asked, and may take something now
        with patch.object(self.hands, "home"), patch.object(self.pair, "done", lambda attempt: True, create=True):
            self.hands._finish(True, "All done")
        self.assertEqual((self.hands.result["done"], self.hands.left()), (True, [agent.NEVER]))
        self.hands.gripped = True
        self.assertEqual(self.hands.left(), [])


class Around(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "linux", "only Linux has these names")
    def test_two_programs_never_take_the_same_arm(self):
        with patch.object(robot, "TAKEN", f"\0test-{time.time()}-"):
            first = robot._take("can0")
            robot._take("can1").close()
            with self.assertRaisesRegex(ValueError, "Another program"):
                robot._take("can0")
            first.close()
            robot._take("can0").close()

    def test_a_person_who_says_stop_is_not_only_told_to_the_ai(self):
        for words, stops in (("stop", True), ("Stop!", True), ("please stop now", True), ("stop when the box is full", False), ("do not stop", False), ("the bus stop sign", False)):
            pressed = []
            one = SimpleNamespace(hands=SimpleNamespace(tell=lambda words: None, watch=SimpleNamespace(heard=lambda words: None)), stop=lambda: pressed.append(1), _note=lambda **_: None)
            robot.Robot.tell(one, words)
            self.assertEqual(bool(pressed), stops, words)

    def test_points_that_were_typed_on_the_wrong_side(self):
        from tests.test_eyes import LENS as _, pixel
        one = SimpleNamespace(np=np, table=0.0)
        corners = [(0.1, 0.1), (0.1, -0.5), (0.5, 0.1), (0.5, -0.5), (0.32, -0.1), (0.2, -0.3)]
        for side in (1, -1):
            marks = [(pixel((x, y, 0)), (x, side * y, 0.0)) for x, y in corners]
            self.assertEqual(bool(eyes.Eyes._mirrored(one, eyes.flat([(at, place[:2]) for at, place in marks])[0], marks)), side < 0)

    def test_a_camera_that_was_moved_is_found_again_by_the_robot_that_found_it_before(self):
        def look():
            raise Trouble("The camera above has moved.")
        with tempfile.TemporaryDirectory() as folder:
            for known, shifted, phase, finds in ((dict(at=0), True, "ready", True), (dict(at=0, by="person"), True, "ready", False), (dict(at=time.time()), True, "ready", False),
                                                 (dict(at=0), False, "ready", False), (dict(at=0), True, "between", False), (None, True, "ready", False)):
                begun = []
                one = SimpleNamespace(phase=phase, awake=lambda: None, bell=SimpleNamespace(check=lambda: None), desk=SimpleNamespace(check=lambda: None), lock=__import__("threading").RLock(), pair=1, trouble=None,
                                      job=SimpleNamespace(read=lambda: {"do": "x"}), cell={"known": known}, fixed=1, practice=None, home=Path(folder), _heat=lambda: 20, start=None,
                                      health=SimpleNamespace(before_start=lambda: None, look=look, shifted=shifted), knowing=SimpleNamespace(wanted=lambda: None, begin=begun.append))
                one._may = lambda turn, one=one: robot.Robot._may(one, turn)
                if finds:
                    robot.Robot._start(one, None)
                else:
                    with self.assertRaisesRegex(Trouble, "has moved"):
                        robot.Robot._start(one, {} if phase == "ready" else {"round": 2})
                self.assertEqual(len(begun), finds)

    def test_a_full_disk_refuses_the_start_and_says_so(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(robot.shutil, "disk_usage", return_value=SimpleNamespace(free=1000)):
            one = SimpleNamespace(phase="ready", awake=lambda: None, bell=SimpleNamespace(check=lambda: None), desk=SimpleNamespace(check=lambda: None), _gone=lambda: [], lock=__import__("threading").RLock(), job=SimpleNamespace(read=lambda: {"do": "x"}), pair=1, trouble=None, cell=None,
                                  fixed=1, practice=None, home=Path(folder), _heat=lambda: 20, health=SimpleNamespace(before_start=lambda: None), refused=None)
            one._may = lambda turn: robot.Robot._may(one, turn)
            one._start = lambda turn, saw: robot.Robot._start(one, turn, saw)
            with self.assertRaisesRegex(Trouble, "disk"):
                robot.Robot.start(one)
            self.assertIn("disk", one.refused)


if __name__ == "__main__":
    unittest.main()
