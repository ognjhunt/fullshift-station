"""Checking each unit by itself: the right pictures, one answer, and no answer when nobody can know."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import judging
from common import stamp

BEGIN = datetime(2026, 3, 3, 22, tzinfo=timezone.utc)
ANSWER = {"verdict": "delivered", "because": ["E2 shows the cup in the rack."], "facts": {}, "ask": None}


class Judging(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root, self.now = Path(self.folder.name), BEGIN
        self.memory, self.attempts, self.saved, self.asked, self.side = {}, {}, [], [], []
        self.answer, self.job, self.on, self.answered = ANSWER, {"id": "cups"}, True, []
        self.chosen = {"agent": "claude", "checks_units": True, "units_a_day": 200, "minutes": 4}
        self.save = lambda _, one: self.saved.append(one)
        self.taken = lambda: stamp(self.now)
        taking = patch.object(judging.cameras, "take", lambda *_: {"data": b"\xff\xd8 picture", "taken": self.taken(), "from": "file"})
        taking.start()
        self.addCleanup(taking.stop)
        self.io = SimpleNamespace(ready=lambda _: self.job, later=self.later, judge=self.judge, stills=lambda *given: judging.stills(*given, now=lambda: self.now))

    def later(self, key, do, *given):
        try:
            self.side.append((key, do(*given), None))
        except ValueError as problem:
            self.side.append((key, None, str(problem)))
        return True

    def judge(self, job, pictures, chosen):
        self.asked.append(pictures)
        if not self.answer:
            raise ValueError("Its plan is used up.")
        return self.answer

    def go(self, seconds, turns=1):
        said = []
        for _ in range(turns):
            self.now += timedelta(seconds=seconds)
            while self.side:
                key, answer, problem = self.side.pop(0)
                what, _, name = key.partition(" ")
                said.append(judging.take_in(self.root, self.memory, what, name, answer, problem, self.save, "claude"))
            judging.turn(self.root, self.now, self.io, self.memory, self.attempts, [{"id": "above", "view": "overhead"}], self.chosen, self.on, self.answered)
        return [one for one in said if one]

    def attempt(self, name="a1", lasts=60, **more):
        self.attempts[name] = {"started": stamp(self.now), "ended": None, **more}
        self.go(5)
        self.go(10, lasts // 10 - 1)
        self.attempts[name]["ended"] = stamp(self.now)

    def test_a_unit_is_answered_once_from_its_own_two_pictures(self):
        self.attempt(order="A-7", claim="done")
        self.go(10, 6)
        self.assertEqual(len(self.saved), 1)
        one = self.saved[0]
        self.assertEqual((one["attempt"], one["verdict"], one["kind"], one["claimed"], one["facts"]["order"]), ("a1", "delivered", "work", "done", "A-7"))
        self.assertEqual([picture["when"] for picture in one["pictures"]], ["start", "end"])
        self.assertIn("after it ended", self.asked[0][1][0])

    def test_nothing_is_asked_before_the_station_is_ready_or_when_it_is_switched_off(self):
        for wrong in ({"job": None}, {"chosen": None}, {"chosen": dict(self.chosen, checks_units=False)}, {"on": False}):
            with self.subTest(wrong):
                self.setUp()
                for name, value in wrong.items():
                    setattr(self, name, value)
                self.attempt()
                self.go(10, 6)
                self.assertEqual((self.saved, self.asked), ([], []))

    def test_without_a_picture_of_the_end_there_is_no_answer(self):
        self.attempts["a1"] = {"started": stamp(self.now), "ended": stamp(self.now + timedelta(seconds=30))}
        self.go(300, 3)                                      # the watch was busy or asleep when it ended
        self.assertEqual((self.saved, self.asked), ([], []))

    def test_a_picture_from_before_the_end_does_not_show_the_end(self):
        old = stamp(self.now)
        self.taken = lambda: old                             # the file that the robot's software writes stands still
        self.attempt()
        self.go(10, 12)
        self.assertEqual((self.saved, self.asked), ([], []))

    def test_a_unit_that_somebody_answered_is_left_alone(self):
        self.answered = ["a1"]
        self.attempt()
        self.go(10, 6)
        self.assertEqual(self.asked, [])

    def test_an_agent_that_cannot_answer_is_asked_twice_and_the_unit_stays_open(self):
        self.answer = None
        self.attempt()
        said = self.go(10, 8)
        self.assertEqual((len(self.asked), self.saved, set(said)), (2, [], {"Its plan is used up."}))

    def test_no_more_than_so_many_a_day(self):
        self.chosen["units_a_day"] = 2
        for name in ("a1", "a2", "a3", "a4"):
            self.attempt(name)
            self.go(10, 4)
        self.assertEqual([one["attempt"] for one in self.saved], ["a1", "a2"])

    def test_an_answer_that_cannot_be_saved_holds_up_no_other_unit(self):
        def refuse(_, one):
            if one["attempt"] == "a1":
                raise ValueError("The disk is full.")
            self.saved.append(one)
        self.save = refuse
        self.attempt("a1")
        said = self.go(10, 8)
        self.assertEqual((len(said), len(self.asked)), (2, 2))
        self.assertIn("The disk is full.", said[0])
        self.attempt("a2")
        self.go(10, 6)
        self.assertEqual([one["attempt"] for one in self.saved], ["a2"])

    def test_a_watch_that_was_started_again_asks_once_more(self):
        self.attempt("a1")
        while not self.asked:
            self.go(10)
        self.side.clear()                                    # the program ended, and what the agent said is lost
        self.attempt("a2")
        self.go(10)
        self.go(60, 12)
        self.assertEqual([one["attempt"] for one in self.saved], ["a1", "a2"])

    def test_the_last_units_of_a_shift_are_still_answered(self):
        self.attempt("a1")
        self.on = False                                      # it ended in the last seconds
        self.attempts["later"] = {"started": stamp(self.now), "ended": None}
        self.go(10, 12)
        self.assertEqual([one["attempt"] for one in self.saved], ["a1"])
        self.assertEqual(self.memory["judging"]["open"], {})

    def test_names_become_plain_folders(self):
        for name in ("../../etc/passwd", "a/b\\c", "..", "", "x" * 300, "unit 7: ö"):
            with self.subTest(name):
                self.assertRegex(judging.folder_for(name), r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,79}$")
        self.assertNotEqual(judging.folder_for("a/b"), judging.folder_for("a-b"))


if __name__ == "__main__":
    unittest.main()
