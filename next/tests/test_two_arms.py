"""Two arms, from the prediction to the last setpoint. Pretend arms, no model, no network, nothing moves."""

import itertools
import random
import time
from unittest.mock import MagicMock, patch

from station import deployments, equipment, hardware, intelligence, manufacturer, open_model, production as engine, workcell
from station.files import read_json, write_json, Trouble
from station import field
from .test_field import example
from station.pair import Held, Pair
from station.yam import Yam
from . import test_dream_control
from .bench import unittest
from .test_robot_check import RobotCheck

HOME = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0] * 2
LIMITS = [(-2.0, 2.5)] * 6 + [(0.0, 1.0)]


def picture(numbers=itertools.count()):
    """No two pictures of a live camera are the same."""
    return b"\xff\xd8sample %d\xff\xd9" % next(numbers)


def yam(stiff=0.5):
    """An arm that trails what it was told, as the soft real ones do."""
    arm = RobotCheck.yam()
    arm.info["joint_limits"] = [(-2, 2.5)] * 6
    arm.q, arm.goal, arm.told, arm.stiff = HOME[:7], HOME[:7], [], stiff

    def command(goal):
        arm.told.append(list(goal))
        arm.goal = list(goal)

    def read():
        arm.q = [q + (g - q) * arm.stiff for q, g in zip(arm.q, arm.goal)]
        return list(arm.q)

    def states():
        for motor in arm.motor_chain.rows:
            motor.timestamp = time.time()
        return arm.motor_chain.rows

    arm.command_joint_pos, arm.get_joint_pos, arm.motor_chain.read_states = command, read, states
    arm.enter_gravity_comp_idle = lambda: arm.told.append("free")
    return arm


def path(*corners, step=0.05):
    """Setpoints between poses given as {place: value}. Everything else stays in the start pose."""
    rows, last = [], list(HOME)
    for corner in corners:
        goal = [corner.get(k, HOME[k]) for k in range(14)]
        count = max(1, round(max(abs(a - b) for a, b in zip(goal, last)) / step))
        rows += [[a + (b - a) * n / count for a, b in zip(last, goal)] for n in range(1, count + 1)]
        last = goal
    return rows


class Driver(unittest.TestCase):
    def setUp(self):
        self.now, self.closed = 100.0, True
        self.arms = [yam(), yam()]
        self.near = MagicMock(return_value=True, settings=None)
        self.pair = self.make()

    def make(self, arms=None, **changes):
        options = dict(
            cameras=lambda: (self.now, {"above": picture()}), interlock=lambda: self.closed, apart=self.near,
            home=HOME, limits=LIMITS * 2, step=[0.15] * 14, max_age=0.6, clock=lambda: self.now,
        )
        return Pair(*map(Yam, arms or self.arms), **{**options, **changes})

    def go(self, seconds, renew=True, pair=None):
        pair = pair or self.pair
        for n in range(round(seconds * 100)):
            self.now += 0.01
            if renew and n % 50 == 0 and not pair.fault:
                pair.renew(pair.attempt, 1.8)
            pair.beat()

    def begin(self, rows=None, hz=30):
        self.assertTrue(self.pair.start("tray", "job-1", 1.8))
        if rows:
            self.assertTrue(self.pair.submit("job-1", 0, self.now, hz, rows))

    def test_an_agents_job_ends_by_word_and_not_by_passing_the_start_pose(self):
        self.assertTrue(self.pair.start("job", "one", 1.8))
        self.pair.by_word("one")
        self.assertTrue(self.pair.submit("one", 0, self.now, 30, path({0: 0.5}, {0: 0.1}, {0: 0.5}, {})))
        self.go(6)
        self.assertEqual((self.pair.finished, self.pair.fault), (None, None))
        self.assertTrue(self.pair.done("one"))
        self.assertEqual(self.pair.report()["phase"], "completed")

    def test_done_is_refused_while_an_arm_is_out(self):
        self.pair.start("job", "one", 1.8)
        self.pair.by_word("one")
        self.pair.submit("one", 0, self.now, 30, path({0: 0.5}))
        self.assertFalse(self.pair.done("one"))
        self.go(2)
        self.assertFalse(self.pair.done("one"))

    def test_the_next_stretch_goes_on_from_the_end_of_the_last_and_not_from_elsewhere(self):
        self.pair.start("job", "one", 1.8)
        rows = path({0: 1.0})
        self.assertTrue(self.pair.submit("one", 0, self.now, 30, rows[:10], follow=True))
        self.go(0.2)
        self.assertGreater(self.pair.left("one"), 0)
        self.assertTrue(self.pair.submit("one", 1, self.now, 30, rows[10:], follow=True))
        self.go(3)
        self.assertAlmostEqual(self.pair.target[0], 1.0)
        self.pair.submit("one", 2, self.now, 30, path({0: 1.0}, {0: 0.5})[-10:], follow=True)
        self.assertFalse(self.pair.submit("one", 3, self.now, 30, rows[:3], follow=True))  # a jump
        self.assertIn("refused", self.pair.fault)

    def test_a_joint_that_rests_a_hair_outside_its_range_can_be_brought_back(self):
        limits = [(0.0, 2.5), *LIMITS[1:]]
        pair = self.make(limits=limits * 2)
        self.assertTrue(pair.start("job", "one", 1.8))
        pair.by_word("one")
        self.assertTrue(pair.submit("one", 0, self.now, 30, path({1: 0.5})))
        self.go(0.2, pair=pair)  # it is stopped on the way
        self.arms[0].q[0] = -4e-20  # as a simulated arm on its stop reads
        self.arms[0].stiff = 0
        pair.stop("one")
        name = pair.again(confirmed=True)
        self.assertTrue(name, pair.fault)
        here = list(pair.commanded(name))
        self.assertTrue(pair.submit(name, 0, self.now, 30, [here]), (pair.fault, here[0]))

    def test_the_way_back_needs_a_yes_a_shut_guard_and_nothing_in_the_way(self):
        self.pair.start("job", "one", 1.8)
        self.pair.submit("one", 0, self.now, 30, path({0: 1.0}))
        self.go(1)
        with self.assertRaises(ValueError):
            self.pair.again(confirmed=True)  # nothing is on hold
        self.closed = False
        self.go(0.1)
        self.assertIn("guard is open", self.pair.fault)
        for no in (False, None, "yes", 1):
            with self.assertRaises(ValueError):
                self.pair.again(confirmed=no)
        self.assertIsNone(self.pair.again(confirmed=True))
        self.closed = True
        self.near.return_value = False
        self.assertIsNone(self.pair.again(confirmed=True))
        self.near.return_value = True
        self.pair.beat()
        name = self.pair.again(confirmed=True)
        self.assertTrue(name and self.pair.fault is None)
        self.pair.by_word(name)
        back = [[x * (1 - n / 20) if k % 7 != 6 else x for k, x in enumerate(self.pair.target)] for n in range(1, 21)]
        self.assertTrue(self.pair.submit(name, 0, self.now, 30, back))
        self.go(2)
        self.assertTrue(self.pair.done(name))
        self.go(2.1)
        self.pair.report()
        self.assertTrue(self.pair.start("job", "two", 1.8))

    def test_only_a_wrist_may_hang_lower_when_it_is_folded(self):
        for joint, far, wrist, folded in ((3, 0.33, 0.1, True), (3, 0.33, 0, False), (2, 0.29, 0.1, False), (3, 0.37, 0.1, False)):
            arms = [yam(), yam()]
            arms[1].q[joint] = arms[1].goal[joint] = HOME[joint] + far
            if folded:
                self.assertNotEqual(self.make(arms, wrist=wrist).settings, self.pair.settings)  # another rule is another approval
                continue
            with self.assertRaisesRegex(ValueError, "start pose"):
                self.make(arms, wrist=wrist)

    def test_an_arm_on_its_stop_may_read_a_hair_outside_its_range(self):
        for far, starts in ((-2.01, True), (-2.05, False)):
            arms = [yam(), yam()]
            arms[0].q[0] = arms[0].goal[0] = far
            pair = self.make(arms, home=[-2.0] + HOME[1:])
            self.assertEqual(pair.start("job", "one", 1.8), starts, pair.reason)
            if starts:
                self.assertEqual(arms[0].told[-1][0], -2.0)

    def test_plays_both_arms_at_the_models_pace_and_then_asks_for_more(self):
        rows = path({1: 0.6, 9: -0.3})
        self.begin(rows)
        self.assertFalse(self.pair.needs_chunk("job-1"))
        self.go(len(rows) / 30 - 0.05)
        self.assertFalse(self.pair.needs_chunk("job-1"))
        self.go(0.1)
        self.assertTrue(self.pair.needs_chunk("job-1"))
        self.assertAlmostEqual(self.arms[0].told[-1][1], 0.6)
        self.assertAlmostEqual(self.arms[1].told[-1][2], -0.3)
        for arm in self.arms:
            for a, b in zip(arm.told, arm.told[1:]):
                self.assertLess(max(abs(x - y) for x, y in zip(a, b)), 0.03)
        self.assertEqual(self.pair.commanded("job-1"), tuple(self.arms[0].told[-1] + self.arms[1].told[-1]))

    def test_every_doubt_holds_both_arms_where_they_are(self):
        def permit():
            self.go(2, renew=False)

        def guard():
            self.closed = False
            self.go(0.01)

        def blocked():
            self.arms[1].stiff = 0
            self.go(1)

        def close():
            self.near.return_value = False
            self.go(0.01)

        def dead():
            self.arms[0].get_joint_pos = MagicMock(side_effect=RuntimeError("control loop died"))
            self.go(0.01)

        def paused():
            self.now += 0.6
            self.pair.renew("job-1", 1.8)
            self.pair.beat()

        def withdrawn():
            self.assertTrue(self.pair.stop("job-1"))

        for trouble in (permit, guard, blocked, close, dead, paused, withdrawn):
            with self.subTest(trouble.__name__):
                self.setUp()
                self.begin(path({1: 1.6, 6: 0.0, 8: 1.6}))
                self.go(0.4)
                self.assertIsNone(self.pair.fault)
                trouble()
                self.assertTrue(self.pair.fault)
                self.assertFalse(self.pair.protected())
                if trouble is not paused:  # by then the arms had come to rest
                    self.assertEqual(self.arms[1].told[-1][1], self.arms[1].q[1])
                self.assertAlmostEqual(self.arms[0].told[-1][6], self.pair.target[6])
                told = [len(arm.told) for arm in self.arms]
                self.closed, self.near.return_value = True, True
                self.go(1)
                self.assertEqual(told, [len(arm.told) for arm in self.arms])
                for call in (self.pair.needs_chunk, self.pair.commanded, self.pair.observe):
                    with self.assertRaises(Held):
                        call("job-1")
                self.assertFalse(self.pair.start("tray", "job-2", 1.8))

    def test_an_arm_at_rest_keeps_the_setpoint_that_carries_its_load(self):
        self.begin(path({1: 0.6, 6: 0.3}))
        self.go(1.5)
        self.arms[0].stiff, self.arms[0].q = 0, [0, 0.52, 0, 0, 0, 0, 0.45]  # it sags under what it holds
        self.closed = False
        self.go(0.01)
        for _ in range(3):
            self.assertTrue(self.pair.stop("job-1"))
            self.assertAlmostEqual(self.arms[0].told[-1][1], 0.6)
            self.assertAlmostEqual(self.arms[0].told[-1][6], 0.3)

    def test_a_reading_that_jumps_is_a_slipped_motor(self):
        self.begin(path({1: 0.6}))
        self.go(0.3)
        read = self.arms[1].get_joint_pos
        self.arms[1].get_joint_pos = lambda: [x + 0.26 * (k == 0) for k, x in enumerate(read())]  # less than `lag` allows
        self.go(0.02)
        self.assertIn("reading of the right arm jumped", self.pair.fault)

    def test_an_arm_that_presses_on_something_is_noticed_long_before_it_is_far_behind(self):
        self.begin(path({1: 0.6}))
        self.go(0.2)
        self.arms[0].stiff, self.arms[0].q[1] = 0, 0.4  # 0.2 short of the last setpoint, which `lag` allows
        self.go(0.9)
        self.assertIn("does not follow", self.pair.fault)
        # Trailing as much while it moves on is normal, and so is a little at rest.
        self.setUp()
        self.begin(path({1: 0.6}))
        self.arms[0].stiff = 0.06
        self.go(3)
        self.assertIsNone(self.pair.fault)

    def test_the_person_learns_why_it_stopped(self):
        def motor():
            self.arms[1].motor_chain.rows[2].error_code = "0xB"

        def away():
            self.arms[0].goal = [0, 1, 0, 0, 0, 0, 1]
            self.go(0.1)

        def guard():
            self.closed = False

        for trouble, words in ((motor, "right arm reports a fault"), (away, "start pose"), (guard, "guard is open")):
            with self.subTest(trouble.__name__):
                self.setUp()
                trouble()
                self.assertFalse(self.pair.start("tray", "job-1", 1.8))
                self.pair.stop("job-1")
                self.assertIn(words, self.pair.fault)
                self.assertEqual(self.arms[1].told, [])

    def test_a_guard_that_opens_between_two_looks_is_the_reason_and_not_the_silent_arm(self):
        self.pair.start("tray", "job-1", 1.8)
        asked = iter([True])  # the loop has just asked, and then the power goes
        self.pair.interlock = lambda: next(asked, False)
        self.arms[0].get_joint_pos = lambda: 1 / 0
        self.pair.beat()
        self.assertEqual((self.pair.cause["code"], self.pair.fault), ("guard", "The guard is open or the stop is pressed."))

    def test_an_arm_that_leaves_again_has_not_finished(self):
        for arm in self.arms:
            arm.stiff = 0.05
        rest = [HOME] * 25
        self.begin(path({1: 0.6}, {}) + rest + [[0, 0.08 * n] + HOME[2:] for n in range(1, 11)])
        for _ in range(230):
            self.go(0.01)
        self.assertIsNone(self.pair.finished)

    def test_a_finished_job_waits_for_the_person_who_looks_at_it(self):
        self.begin(path({1: 0.6}, {}) + [HOME] * 36)
        self.go(3)
        self.now += 60
        self.assertEqual(self.pair.report(keep=True)["phase"], "completed")
        self.assertEqual(self.pair.report()["phase"], "ready")

    def test_a_time_by_another_clock_never_looks_fresh(self):
        self.begin()
        self.pair.cameras = lambda: (time.time(), {"above": picture()})
        self.assertGreater(self.pair.observe("job-1")[0], self.now + 1000)

    def test_a_camera_that_sticks_is_not_believed(self):
        self.begin()
        self.pair.observe("job-1")
        self.pair.observe("job-1")
        self.pair.cameras = lambda: (self.now, dict(self.pair.seen, side=picture()))
        with self.assertRaises(Held):
            self.pair.observe("job-1")
        self.assertEqual(self.pair.fault, "No new picture from the camera above. Look at its plug.")

    def test_a_hold_is_measured_once(self):
        self.begin(path({1: 1.6}))
        self.go(0.4)
        self.pair.stop("job-1")
        held = self.arms[0].told[-1]
        self.arms[0].q = [x + 0.1 for x in held]  # still coasting
        self.pair.stop("job-1")
        self.pair.close()
        self.assertEqual(self.arms[0].told[-1], held)

    def test_a_first_start_that_is_refused_moves_no_gripper_and_a_later_one_does_not_let_go(self):
        self.arms[0].q[6] = self.arms[0].goal[6] = 0.2  # opened or closed by hand since the program started
        self.closed = False
        self.assertFalse(self.pair.start("tray", "job-1", 1.8))
        self.pair.stop("job-1")
        self.assertEqual([arm.told for arm in self.arms], [[], []])
        self.setUp()
        shut = [row[:6] + [max(0, 1 - 0.1 * n)] + row[7:] for n, row in enumerate(path({1: 0.6}, {}) + [HOME] * 20, 1)]
        self.begin(shut)
        self.go(3)
        self.assertEqual(self.pair.report()["phase"], "completed")
        self.now += 2.1
        self.pair.report()
        self.pair.beat()
        self.arms[0].stiff, self.arms[0].q[6] = 0, 0.4  # stopped by the part between its fingers
        self.assertTrue(self.pair.start("tray", "job-2", 1.8))
        self.assertAlmostEqual(self.arms[0].told[-1][6], 0)

    def test_the_way_out_of_a_hold_is_by_hand(self):
        self.begin(path({1: 0.6}))
        self.go(0.3)
        self.pair.stop("job-1")
        with self.assertRaises(ValueError):
            self.pair.free(confirmed=False)
        self.pair.free(confirmed=True)
        self.assertEqual([arm.told[-1] for arm in self.arms], ["free", "free"])
        self.assertTrue(self.pair.stop("job-1"))  # Station closes its side later. Nothing stiffens in their hands
        self.pair.close()
        self.assertEqual(self.arms[0].told[-1], "free")
        self.assertFalse(self.pair.protected() or self.pair.start("tray", "job-2", 1.8))
        for arm in self.arms:
            arm.goal = HOME[:7]
        self.go(0.5)
        self.assertTrue(self.make().start("tray", "job-3", 1.8))

    def test_an_arm_that_cannot_take_the_hold_does_not_keep_the_other_moving(self):
        self.begin(path({1: 1.6, 8: 1.6}))
        self.go(0.4)
        self.arms[0].command_joint_pos = MagicMock(side_effect=RuntimeError("gone"))
        self.assertFalse(self.pair.stop("job-1"))
        self.assertEqual(self.arms[1].told[-1][:6], self.arms[1].q[:6])

    def test_refuses_movement_that_was_not_checked(self):
        good = path({1: 0.6})
        far = [list(row) for row in good]
        far[3][8] = 2.6
        jump = [list(row) for row in good]
        jump[5][0] += 0.2
        broken = [list(row) for row in good]
        broken[2][4] = float("nan")
        for name, arguments in dict(
            order=(1, 0, 30, good), late=(0, 0.7, 30, good), ahead=(0, -0.1, 30, good), long=(0, 0, 30, good * 6),
            range=(0, 0, 30, far), jump=(0, 0, 30, jump), broken=(0, 0, 30, broken), one=(0, 0, 30, [r[:7] for r in good]),
            none=(0, 0, 30, []), pace=(0, 0, 0, good), quick=(0, 0, 101, good),
        ).items():
            with self.subTest(name):
                self.setUp()
                self.begin()
                sequence, age, hz, rows = arguments
                self.assertIs(self.pair.submit("job-1", sequence, self.now - age, hz, rows), False)
                self.assertEqual("pictures are too old" in self.pair.fault, age > 0.6)
                self.assertTrue(self.pair.fault)

    def test_refuses_a_way_past_the_other_arm_even_when_it_starts_and_ends_well(self):
        self.near.side_effect = lambda pose, share: not 0.30 < pose[1] < 0.36
        self.begin()
        self.assertFalse(self.pair.submit("job-1", 0, self.now, 30, [HOME[:1] + [0.14 * n] + HOME[2:] for n in range(1, 6)]))
        self.assertIn("too close", self.pair.fault)

    def test_a_job_ends_when_both_arms_are_back_at_rest(self):
        rows = path({1: 0.6}, {}, {8: 0.6}, {})
        self.begin(rows)
        self.go(0.2)
        self.assertEqual(self.pair.report()["phase"], "running")
        self.go(len(rows) / 30)
        self.assertIsNone(self.pair.finished)  # the pause between the two arms is not the end
        self.go(1)
        self.assertEqual((self.pair.report()["phase"], self.pair.report()["attempt"]), ("completed", "job-1"))
        self.assertFalse(self.pair.needs_chunk("job-1"))
        self.assertTrue(self.pair.renew("job-1", 1.8))
        self.now += 2.1
        self.assertEqual(self.pair.report()["phase"], "ready")
        self.pair.beat()
        self.assertFalse(self.pair.start("tray", "job-1", 1.8))
        self.assertTrue(self.pair.start("tray", "job-2", 1.8))

    def test_a_job_does_not_end_while_the_model_still_owes_an_answer(self):
        self.begin(path({1: 0.6}, {}))
        self.go(1.5)
        self.assertTrue(self.pair.needs_chunk("job-1"))
        self.pair.observe("job-1")
        self.go(2)
        self.assertEqual(self.pair.report()["phase"], "running")
        self.assertTrue(self.pair.submit("job-1", 1, self.now, 30, [HOME] * 30))
        self.go(0.1)
        self.assertEqual(self.pair.report()["phase"], "completed")

    def test_starts_only_at_rest_behind_a_closed_guard(self):
        self.closed = False
        self.assertFalse(self.pair.start("tray", "job-1", 1.8))
        self.closed = True
        self.arms[1].goal = [0, 1, 0, 0, 0, 0, 1]
        self.go(0.1)
        self.assertFalse(self.pair.start("tray", "job-1", 1.8))
        with self.assertRaises(ValueError):
            self.make()
        with self.assertRaises(ValueError):
            self.make([self.arms[0]] * 2)
        for change in (dict(step=[0.1] * 7), dict(limits=LIMITS), dict(near=0), dict(rest=0), dict(interlock=None)):
            with self.assertRaises(ValueError):
                self.make([yam(), yam()], **change)

    def test_the_loop_runs_by_itself_and_ends_with_a_hold(self):
        pair = Pair(*map(Yam, self.arms), cameras=lambda: (time.monotonic(), {}), interlock=lambda: True, apart=lambda *_: True,
                    home=HOME, limits=LIMITS * 2, step=[0.15] * 14, max_age=0.6).run()
        self.addCleanup(pair.close)
        time.sleep(0.05)
        self.assertTrue(pair.protected() and pair.start("tray", "job-1", 1.8))
        self.assertTrue(pair.submit("job-1", 0, time.monotonic(), 30, path({1: 0.3})))
        time.sleep(0.1)
        pair.close()
        self.assertTrue(pair.fault and self.arms[0].told)
        with self.assertRaises(ValueError):
            pair.run()

    def test_a_hair_outside_the_makers_range_is_a_healthy_arm(self):
        arm = yam()
        arm.info["joint_limits"] = [(0, 1)] * 6
        arm.goal = [-0.009] * 6 + [1]
        arm.stiff = 1
        self.assertEqual(manufacturer.state(arm), "responding")
        arm.goal = [-0.03] * 6 + [1]
        self.assertEqual(manufacturer.state(arm), "limits")


    def test_a_planned_way_ends_exactly_where_it_should(self):
        """A rounding error beyond the last corner is outside a joint's range when that corner is its stop, and then both arms hold."""
        from station.yam import Reach

        chance = random.Random(1)
        for _ in range(3000):
            start, low = chance.uniform(0, 0.01), chance.choice((0.0, -8.88178419700125e-16, -chance.random()))
            rows = Reach.timed([start], [[low]], 0.4, 30, 0.08)
            self.assertEqual(rows[-1], [low])
            self.assertGreaterEqual(min(row[0] for row in rows), low)


class Prediction(unittest.TestCase):
    limits, step = LIMITS * 2, [0.15] * 14

    def paced(self, rows, sent=HOME):
        return intelligence.paced(rows, tuple(sent), self.limits, self.step, len(rows))

    def test_a_gripper_is_slowed_and_a_joint_is_refused(self):
        shut = [HOME[:6] + [-0.02] + HOME[7:] for _ in range(8)]
        rows = self.paced(shut)
        self.assertEqual([round(row[6], 2) for row in rows], [0.85, 0.7, 0.55, 0.4, 0.25, 0.1, 0.0, 0.0])
        self.assertEqual(intelligence.bounded(rows, tuple(HOME), self.limits, [0.1501] * 14, 8), rows)
        for place, value in ((1, 0.31), (8, 2.6), (3, float("inf"))):
            row = list(HOME)
            row[place] = value
            with self.assertRaises(ValueError):
                self.paced([row])
        for bad in (None, [], [[0] * 7], [HOME] * 257):
            with self.assertRaises(ValueError):
                intelligence.paced(bad, tuple(HOME), self.limits, self.step, 1)

    def test_a_quick_joint_is_slowed_and_catches_up(self):
        rows = self.paced([[0.2] + HOME[1:], [0.3] + HOME[1:], [0.3] + HOME[1:]])
        self.assertEqual([round(row[0], 2) for row in rows], [0.15, 0.3, 0.3])


class Slow(Exception):
    """The computer that runs the test paused, and the arms were rightly held. That says nothing about the job."""


class Station(test_dream_control.Rented):
    """A pair on the paired Station of the other tests, with its own reader, driver and approval."""

    def setUp(self):
        super().setUp()
        self.single = self.p["workcell"]
        self.assign(driver="i2rt", armCount=2, views=["above", "robot", "wrist2"],
                    workcell=dict(self.single, tool="linear_4310"))
        self.controller = manufacturer.Controller(self.s.facts["name"], self.p["id"], folder=self.home)
        self.arms = [yam(), yam()]

    def measure_pair(self, revision, asset):
        now = time.time()
        record, self.sample = example("tray", now)
        record["observed"].update(controller=revision, owner=asset, hardware=self.runner.setup,
                                  job=self.runner.job, rules=field.fingerprint(self.runner.plan))
        key = self.sample["configuration"] = field.binding(record)
        for test in record["tested"].values():
            test.update(configuration=key, expires=now+60)
        write_json(self.runner.folder / "installation.json",record)
        return key

    def prepare(self, single=False):
        self.sample = None
        if self.runner.profile["driver"] == "i2rt" and self.runner.profile["armCount"] == 2:
            self.measure_pair("v2", "Workcell-A")
        super().prepare(single)

    def publish(self, phase="ready", attempt=None):
        self.runner.tick(lambda: dict(
            workcell_facts(self.p), phase=phase, attempt=attempt, at=time.time(), simulated=False))
        if getattr(self, "sample", None):
            from .field_fixtures import refresh
            self.sample["scene"] = "target-1"
            refresh(self.runner,self.sample,phase,attempt)

    def check(self):
        self.do("hardware.check", id=self.p["id"])
        self.controller.tick(self.arms, results=lambda: [True, True])
        return hardware.report(self.station)

    def prepare_pair(self):
        self.prepare_policy()
        shared = dict(limits=LIMITS * 2, step=[0.15] * 14, max_age=0.8)
        self.pair = Pair(*map(Yam, self.arms), cameras=lambda: (time.monotonic(), {"above": picture()}), interlock=lambda: True,
                         apart=lambda *_: True, home=HOME, rest=0.5, **shared).run()
        self.addCleanup(self.pair.close)
        for name in ("key", "consent", "checkpoint", "estimate_micro_usd"):
            self.options.pop(name)
        self.options.update(shared, guard=self.pair, server="wss://model.example", model="pi05/yam-tray",
                            model_version="tray-1", camera="above", views={"cam_high": "above"}, hz=30, horizon=30, calls=20)
        # The base fixture exercised the v2 controller. This policy needs its own survey.
        (self.runner.folder / "installation.json").unlink()
        with self.assertRaises(engine.MeasurementRequired) as missing:
            open_model.OpenRun.describe(self.runner, **self.options)
        key = self.measure_pair(missing.exception.revision, self.options["asset"])
        profile = open_model.OpenRun.describe(self.runner, **self.options)
        self.assertEqual(profile["measuredInstallation"],key)
        self.assertNotEqual(profile["installation"],key)
        return profile

    def test_tray_assignment_cannot_borrow_another_installations_survey(self):
        self.prepare_pair()
        path = self.home / "installation.json"
        record = read_json(path)
        record["observed"]["hardware"] = "HW-000000000002"
        write_json(path, record)
        with self.assertRaisesRegex(Trouble, "hardware"):
            open_model.OpenRun.describe(self.runner, **self.options)

    def test_a_whole_job_with_two_arms(self):
        for again in (True, True, False):
            try:
                return self.whole_job()
            except Slow:
                if not again:
                    raise
                self.doCleanups()
                self.setUp()

    def whole_job(self):
        profile = self.prepare_pair()
        self.assertEqual(profile["intelligence"]["arms"], 2)
        self.assertEqual(profile["intelligence"]["receiver"], "model.example")
        looser = Pair(*map(Yam, self.arms), cameras=self.pair.cameras, interlock=self.pair.interlock, apart=lambda *_: True,
                      home=HOME, rest=2, limits=LIMITS * 2, step=[0.15] * 14, max_age=0.8)
        with self.assertRaisesRegex(Trouble,"controller"):
            open_model.OpenRun.describe(self.runner, **{**self.options, "guard": looser})
        self.select(deployments.register(self.s, profile, **self.approvals))
        self.s.memory["shift_end"] = self.policy["end"] / 1000
        plan = path({1: 0.6, 6: 0.0}, {8: 0.6}, {}, step=0.04)
        plan += [HOME] * 120
        asked, left = [], []

        class Model:
            def predict(self, sample):
                asked.append(sample)
                time.sleep(0.25)  # a job can end while the model is answering
                rows = plan[30 * (len(asked) - 1):][:30]
                return intelligence.Prediction([list(row) for row in rows])

            def close(self):
                left.append(1)

        with patch.object(open_model, "OpenProvider", return_value=Model()) as access:
            run = open_model.OpenRun(self.runner, consent=True, key="test-only", **self.options)
        access.assert_called_once_with("wss://model.example", "test-only", "tray-1", 0.8, ("cam_high",))
        self.addCleanup(run.close)
        self.engine = run.engine

        def turn():
            told = self.pair.report()
            self.publish(told["phase"], told["attempt"])
            run.tick()

        turn()
        self.policy["key"] = self.engine.key
        engine.receive(self.s, {"id": "local"}, {"execution": self.policy})
        self.token = self.do("production.start", tab="main", confirm=True)["token"]
        until, longest = time.monotonic() + 15, 0
        while not self.engine.count and not run.closed and time.monotonic() < until:
            began = time.monotonic()
            self.pulse()
            turn()
            time.sleep(0.04)
            longest = max(longest, time.monotonic() - began)
        waited = time.monotonic() - run.stamp if run.pending else 0
        # A control program that stands still for 0.9 seconds is stopped, and an answer to pictures older than
        # `max_age` is not used. Both hold the arms, and rightly.
        if run.closed and (longest > 0.8 or waited > run.age):
            self.assertIn("permit", self.pair.fault)
            raise Slow(f"This computer stood still for {longest:.1f} seconds, or an answer took {waited:.1f}. The arms were held.")
        self.assertEqual((self.engine.count, run.closed, self.pair.fault), (1, False, None))
        self.assertEqual([len(s.state) for s in asked], [14] * len(asked))
        self.assertGreaterEqual(len(asked), 2)
        self.assertEqual((asked[0].first, asked[1].first), (True, False))
        self.assertAlmostEqual(min(told[6] for told in self.arms[0].told), 0, places=1)
        self.assertGreater(max(told[1] for told in self.arms[1].told), 0.55)
        saved = equipment.identity(self.s, self.s.facts)["intelligence"]
        self.assertEqual((len(saved["maxStep"]), len(saved["bounds"]), saved["arms"]), (14, 14, 2))
        for private in ("test-only", "Sort the red piece", "model.example"):
            self.assertNotIn(private, str(saved))
        # Its computer costs the same all hour and starts slowly, so the connection stays open between two jobs.
        turn()
        self.assertEqual((run.active, run.disconnecting, left), (self.engine.active, None, []))
        # A guard that opens in the next job ends the run for good.
        self.pair.interlock = lambda: False
        turn()
        self.assertTrue(run.closed and self.engine.held)
        self.assertEqual(read_json(self.home / engine.REPORT)["state"], "held")
        run.worker.shutdown(wait=True)
        self.assertEqual(left, [1])

    def test_a_model_for_two_arms_never_runs_one_and_the_other_way_round(self):
        self.prepare_pair()
        with patch.object(open_model, "OpenProvider") as access:
            for change in (dict(horizon=61), dict(limits=LIMITS), dict(step=[0.1] * 7), dict(server="ws://model.example"),
                           dict(server="wss://a:b@model.example"), dict(server="https://model.example"), dict(server=None)):
                with self.assertRaises(ValueError):
                    open_model.OpenRun.describe(self.runner, **{**self.options, **change})
            self.assign(armCount=1)
            with self.assertRaises(ValueError):
                open_model.OpenRun.describe(self.runner, **self.options)
            access.assert_not_called()
        self.assign(armCount=2)
        self.setUp()
        self.prepare_policy()
        self.runner.profile["armCount"] = 2
        with self.assertRaises(ValueError):
            self.profile()

    def test_an_approval_of_one_arm_keeps_its_fingerprint(self):
        self.assign(driver="ur5e", armCount=1, views=["main"], workcell=self.single)
        self.publish = lambda *a, **k: test_dream_control.Rented.publish(self, *a, **k)
        self.check = lambda: test_dream_control.Rented.check(self)
        self.prepare_policy()
        self.assertEqual(self.profile()["revision"], ONE_ARM)


def workcell_facts(profile):
    plan = profile["workcell"]
    return dict({k: plan[k] for k in workcell.LABELS}, asset="Workcell-A", kg=plan["grams"] / 1000, tcp=plan["tcp"])


ONE_ARM = "Policy-f288c2f95ada8317fcfde4c3aa4e00fc6f79840213108e9fa738e58b33141c81"  # from before two arms were possible
# The tests of one arm run in their own file.
for name in dir(test_dream_control.Rented):
    if name.startswith("test_"):
        setattr(Station, name, None)
del name
