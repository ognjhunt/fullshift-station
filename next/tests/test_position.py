"""Closed-loop tests, independent samples and synthetic optical travel. Never connect to a bench."""
import threading
import unittest
from dataclasses import replace

from station.nexarm_position import Approach, Hold, Observation, plan, preview


STARTING = dict(x=188, y=-1, z=190, pitch=-3.7, roll=0, claw=-49)
END = dict(STARTING, x=200, z=200, pitch=0)


class SimulatedBench:
    def __init__(self):
        self.pose = dict(STARTING)
        self.moves = []
        self.now = 1
        self.frames = 0
        self.feedback = {}
        self.travel = dict(x=12, z=10, pitch=3.7)
        self.change = {}

    def sample(self):
        self.now += .1
        self.frames += 1
        status = dict(arm=dict(connected=True, feedback_age_s=.1, pose=self.pose),
                      station_check=dict(phase="idle", reserved=False))
        sample = Observation(self.now, "link", "assigned", status, tuple((k, self.frames) for k in "abc"),
                             (True, True, True), True, True)
        return replace(sample, **self.change.get(self.frames, {}))

    def position_once(self, goal, approach, stop, deadline):
        before = self.pose
        wire = approach.command(before, goal)
        self.moves.append(wire)
        self.pose = END.copy()
        answer = dict(sent=True, outcome="reached", target=goal, wire_target=wire, before=before,
                      pose=self.pose, before_servos=[2000]*6, servos=[2000,2040,2000,2000,2000,2000])
        answer.update(self.feedback)
        approach.observe(answer)

    def optical_travel(self, first, second):
        assert first != second
        return self.travel


class Positioning(unittest.TestCase):
    def try_once(self, b, stopped=False):
        stop = threading.Event()
        if stopped:
            stop.set()
        a = Approach(lambda: b.now)
        try:
            return a.run(b, stop)
        finally:
            with self.assertRaises(Hold):
                a.run(b, stop)
            with self.assertRaises(Hold):
                a.command(STARTING, END)
            self.assertLessEqual(len(b.moves), 1)

    def test_raised_approach_preserves_other_axes(self):
        b = SimulatedBench()
        self.assertEqual(self.try_once(b), "positioned")
        self.assertEqual(b.moves, [END])
        self.assertEqual(b.frames, 4)
        b = SimulatedBench()
        b.pose = END.copy()
        self.assertEqual(self.try_once(b), "already_at_start")
        self.assertFalse(b.moves)

    def test_range_rejects_sweep_descent_and_unknowns(self):
        for change in (dict(x=160),dict(y=18),dict(z=175),dict(z=205),dict(z=198),dict(claw=0),
                       dict(pitch=11),dict(roll=9),dict(x=float('nan')),dict(pitch=True)):
            pose = dict(STARTING, **change)
            with self.subTest(change=change), self.assertRaises(Hold):
                plan(pose)
            self.assertNotEqual(preview(pose)["state"], "planned")

    def test_stops_before_dispatch(self):
        for values in (dict(matches=(True,True,False)),dict(clear=False),dict(empty=False),
                       dict(at=0),dict(connection='restarted'),dict(setup='other'),
                       dict(cameras=(("a",1),("b",2),("c",2))),
                       dict(cameras=(("a",2),("b",2),("b",2)))):
            b = SimulatedBench()
            b.change[2] = values
            with self.subTest(values=values), self.assertRaises(Hold):
                self.try_once(b)
            self.assertFalse(b.moves)
        b = SimulatedBench()
        with self.assertRaises(Hold):
            self.try_once(b, stopped=True)
        self.assertFalse(b.moves)

    def test_no_second_command_after_inconclusive_motion(self):
        for bad in (dict(servos=[2000]*6),dict(pose=dict(END,z=186)),dict(sent=None),
                    dict(outcome="short"),dict(outcome="unknown"),dict(outcome="stopped"),
                    dict(correction=dict(gained=1)),dict(wire_target=dict(END,z=208))):
            b = SimulatedBench()
            b.feedback = bad
            with self.subTest(bad=bad), self.assertRaises(Hold):
                self.try_once(b)
            self.assertEqual(len(b.moves), 1)
        for travel in (None,{},dict(x=12,z=-10,pitch=3.7),dict(x=12,z=20,pitch=3.7)):
            b = SimulatedBench()
            b.travel = travel
            with self.subTest(travel=travel), self.assertRaises(Hold):
                self.try_once(b)
        for index in (3,4):
            b = SimulatedBench()
            b.change[index] = dict(matches=(True,False,True))
            with self.assertRaises(Hold):
                self.try_once(b)
            self.assertEqual(len(b.moves), 1)

    def test_delayed_or_expired_dispatch(self):
        b = SimulatedBench()
        def late(goal, approach, stop, deadline):
            b.now = deadline
            approach.command(b.pose, goal)
        b.position_once = late
        with self.assertRaises(Hold):
            self.try_once(b)
        self.assertFalse(b.moves)
