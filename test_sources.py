import json
import os
import sqlite3
import struct
import tempfile
import threading
import time
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import common
import outbox
import sources
from controller import Controller

NOW = datetime(2026, 12, 24, 2, 0, tzinfo=timezone.utc)


class Silent(Exception):
    pass


class Sources(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.root, self.memory, self.now = Path(place.name), {}, NOW
        self.reading, self.asked = {"state": "idle", "says": "No program is running."}, []

        def check(source):
            if "host" not in source:
                raise ValueError('ur also needs "host".')

        def reading(source, now, secrets=None):
            self.asked.append((source["id"], secrets))
            if isinstance(self.reading, Exception):
                raise self.reading
            return self.reading
        fake = types.SimpleNamespace(READERS={"ur": {}}, OTHERS={}, Silent=Silent, check=check, reading=reading)
        fixed = patch("sources._robots", lambda: fake)
        fixed.start()
        self.addCleanup(fixed.stop)

    # ---- helpers

    def poll(self, seconds=5):
        """Move on, look, and pass the memory through JSON as state.json does. Every signal must fit the contract."""
        self.now += timedelta(seconds=seconds)
        found = sources.poll(self.root, self.now, self.memory)
        self.memory = json.loads(json.dumps(self.memory))
        for one in self.signals():
            self.assertEqual(set(one) - {"happened"}, {"kind", "part", "on", "seen", "at", "last_good", "evidence", "numbers"})
            self.assertIn(one["kind"], sources.KINDS)
            common.moment(one["at"])
        return found

    def signals(self, pace=None):
        return sources.signals(self.memory, self.now, pace)

    def on(self, kind, part=None, pace=None):
        """Whether a signal is on. "absent" when nothing was looked at."""
        found = [one for one in self.signals(pace) if one["kind"] == kind and part in (None, one["part"])]
        return found[0]["on"] if found else "absent"

    def say(self, event, writer="robot", ago=0, **more):
        outbox.say(self.root, writer, {"event": event, **more}, self.now - timedelta(seconds=ago))

    def connect(self, *listed):
        return sources.save(self.root, list(listed), self.now)

    def arm(self):
        self.connect({"id": "arm", "from": "ur", "host": "192.168.0.10"})

    def table(self):
        return (self.root / "watch" / "robot.csv").read_text().splitlines()

    def old(self, path, ago):
        at = (self.now - timedelta(seconds=ago)).timestamp()
        os.utime(path, (at, at))

    def put(self, path, text="", ago=0):
        path = self.root / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text if isinstance(text, str) else json.dumps(text), encoding="utf-8")
        self.old(path, ago)
        return path

    # ---- the robot's state, and robot.csv as controller.py reads it

    def test_a_controller_is_read_and_controller_py_understands_the_file(self):
        self.arm()
        self.reading = {"state": "running", "says": "It is working."}
        for _ in range(24):
            self.poll()
        self.assertEqual(self.on("robot_stopped"), False)
        self.reading = {"state": "fault", "reason": "protective_stop", "code": "C153A0", "says": "A protective stop."}
        stopped = self.now + timedelta(seconds=5)
        for _ in range(4):
            found = self.poll()
        self.assertEqual((found["robot"]["state"], found["robot"]["reason"], found["robot"]["since"], found["robot"]["by"]),
                         ("fault", "protective_stop", common.stamp(stopped), "arm"))
        one = [one for one in self.signals() if one["kind"] == "robot_stopped"][0]
        self.assertEqual((one["on"], one["numbers"], one["at"], one["last_good"]),
                         (True, {"reason": "protective_stop", "code": "C153A0"}, common.stamp(self.now),
                          common.stamp(stopped - timedelta(seconds=5))))
        self.say("help", on=True, where="at the robot")
        self.reading = {"state": "by hand", "says": "Somebody has it."}
        self.poll()
        self.say("help", on=False, ago=-1)                                         # a second after that look
        self.reading = {"state": "running", "says": "It is working."}
        self.poll()
        self.assertEqual([row.split(",", 1)[1] for row in self.table()],
                         ["state,down,assisted"] + ["running,0,0"] * 4 + ["fault,1,0", "fault,1,1", "calibration,0,1", "calibration,0,0", "running,0,0"])
        facts = Controller(self.root / "watch" / "robot.csv", self.now)
        self.assertEqual(facts.state, "running")
        self.assertEqual(facts.totals(NOW + timedelta(seconds=5), self.now), {"seconds": 20, "fault": 1, "intervention": 1, "human_s": 6,
                                                                              "offline_s": None, "unknown_s": 0, "whole": True})

    def test_silence_is_a_gap_and_never_a_state(self):
        self.arm()
        self.reading = {"state": "running", "says": "It is working."}
        self.poll()
        before = self.table()
        self.reading = Silent("Nothing answers at 192.168.0.10.")
        self.poll()
        self.assertEqual((self.on("robot_silent"), self.on("source_broken", "arm")), (False, None))
        for _ in range(20):
            found = self.poll()
        self.assertEqual(self.table(), before)
        self.assertEqual((found["robot"]["state"], found["robot"]["fresh"]), ("unknown", False))
        self.assertIn("The last was that it is working", found["robot"]["says"])
        self.assertEqual((self.on("robot_silent"), self.on("robot_stopped"), self.on("no_work_done")), (True, None, None))
        self.assertIn("Nothing answers at 192.168.0.10.", [one["seen"] for one in self.signals() if one["kind"] == "robot_silent"][0])
        self.reading = {"state": "running", "says": "It is working."}
        found = self.poll()
        self.assertEqual((self.on("robot_silent"), found["robot"]["since"]), (False, common.stamp(self.now)))
        self.assertIsNone(Controller(self.root / "watch" / "robot.csv", self.now).totals(NOW + timedelta(seconds=5), self.now))

    def test_a_controller_is_asked_at_most_every_five_seconds_with_its_keys(self):
        self.arm()
        common.write(self.root / "watch" / "secrets.json", {"arm key": "x"})
        for _ in range(10):
            self.poll(1)
        self.assertEqual(self.asked, [("arm", {"arm key": "x"})] * 2)
        self.poll(-3600)                                                           # the clock was put right: do not wait an hour
        self.assertEqual(len(self.asked), 3)

    def test_an_answer_nobody_understands_is_a_broken_source_and_not_a_quiet_night(self):
        self.arm()
        self.reading = {"state": "unknown", "says": "Something answers, but not the way a robot does."}
        said = [one for _ in range(4) for one in self.poll()["problems"]]
        self.assertEqual((self.on("source_broken", "arm"), self.on("robot_silent"), self.on("robot_stopped")), (True, False, None))
        self.assertEqual(len(said), 1)
        self.assertFalse((self.root / "watch" / "robot.csv").exists())

    def test_a_robot_that_is_dead_behind_a_page_that_still_answers_has_gone_quiet(self):
        self.arm()
        self.reading = {"state": "running", "says": "It is working."}
        self.poll()
        self.reading = {"state": "unknown", "says": "The last word is 2 min old, so what the robot is doing now is unknown."}
        self.poll(60)
        self.assertEqual(self.on("robot_silent"), False)
        self.poll(60)
        one, = [one for one in self.signals() if one["kind"] == "robot_silent"]
        self.assertEqual((one["on"], one["last_good"]), (True, common.stamp(NOW + timedelta(seconds=5))))
        self.assertIn("The last word is 2 min old", one["seen"])
        self.reading = {"state": "idle", "says": "No program is running."}
        self.poll()
        self.assertEqual(self.on("robot_silent"), False)

    def test_silence_counts_from_the_moment_a_fast_clock_is_set_right(self):
        self.arm()
        self.reading = {"state": "running", "says": "It works."}
        self.say("alive")
        self.poll()
        self.say("alive")
        self.say("start", attempt="a1")
        self.poll()
        self.reading = Silent("Nothing answers.")
        self.poll(-7200)
        self.assertEqual((sources.robot(self.memory, self.now)["state"], self.on("robot_silent", "arm")), ("unknown", None))
        self.assertEqual(self.on("no_work_done", pace=30), None)
        self.poll(100)
        self.assertEqual((self.on("robot_silent", "arm"), self.on("robot_silent", "outbox/robot")), (True, True))

    def test_the_most_serious_voice_is_heard(self):
        self.connect({"id": "left", "from": "ur", "host": "192.168.0.10"})
        self.reading = {"state": "running", "says": "It is working."}
        self.say("state", state="fault", reason="gripper lost its air", code="G7", pose="home")
        robot = self.poll(1)["robot"]
        self.assertEqual((robot["state"], robot["by"], robot["pose"], robot["code"]), ("fault", "outbox/robot", "home", "G7"))
        self.assertIn("gripper lost its air", robot["says"])
        self.assertEqual((self.on("robot_stopped", "outbox/robot"), self.on("robot_stopped", "left")), (True, False))

    def test_how_long_a_robot_has_been_at_a_pose(self):
        self.say("state", state="running", pose="home")
        first = common.stamp(self.now)
        self.assertEqual(self.poll(1)["robot"]["posed"], [first, first])
        self.say("alive")
        self.assertEqual(self.poll(20)["robot"]["posed"], [first, first])          # still running, and it may have gone on
        self.say("state", state="running", pose="home")
        again = common.stamp(self.now)
        self.assertEqual(self.poll(1)["robot"]["posed"], [first, again])
        self.say("state", state="running", pose="bin")
        self.assertNotIn(first, self.poll(1)["robot"]["posed"])
        self.say("state", state="running")
        self.assertIsNone(self.poll(1)["robot"]["posed"])
        for behind in (20, 42):                              # the robot's clock is behind, and when it stood there is said by this one
            self.setUp()
            for _ in range(12):
                self.say("state", state="running", pose="home", ago=behind)
                posed = self.poll(5)["robot"]["posed"]
            self.assertLess(common.since(posed[1], self.now), 10)

    def test_a_writer_is_only_missed_when_it_used_to_say_that_it_is_alive(self):
        self.say("state", state="running")
        self.poll(1)
        self.assertEqual(self.on("robot_silent"), False)
        self.poll(200)
        self.assertEqual(self.on("robot_silent"), None)
        self.say("alive")
        self.assertEqual(self.poll(1)["robot"]["state"], "running")                # still there, so its last word still stands
        self.poll(200)
        self.assertEqual(self.on("robot_silent"), True)
        (self.root / "outbox" / "robot.jsonl").unlink()
        self.poll()
        self.assertEqual(self.on("robot_silent"), "absent")

    def test_a_writer_that_repeats_its_state_every_minute_is_missed_too(self):
        for _ in range(3):                                                         # a start, and a restart or two: no habit yet
            self.say("state", state="idle")
            self.poll(60)
        self.poll(200)
        self.assertEqual(self.on("robot_silent"), None)
        for _ in range(5):                                                         # what robots.py asks of a FANUC, KUKA or ABB cell
            self.say("state", state="running")
            self.poll(60)
        self.assertEqual(self.on("robot_silent"), False)
        self.poll(100)
        self.assertEqual(self.on("robot_silent"), True)

    def test_what_happened_while_station_slept_is_written_with_its_own_times(self):
        self.now += timedelta(hours=1)
        for ago, state in ((600, "running"), (560, "fault"), (540, "running"), (500, "running"), (500, "idle")):
            self.say("state", state=state, ago=ago)
        self.say("state", state="idle", ago=20, writer="other")
        self.poll(0)
        self.assertEqual([row[11:19] + row[25:] for row in self.table()[1:]],
                         ["02:50:00,running,0,0", "02:50:40,fault,1,0", "02:51:00,running,0,0", "02:51:40,running,0,0", "02:59:40,idle,0,0"])
        Controller(self.root / "watch" / "robot.csv", self.now)

    def test_robot_csv_survives_a_power_cut_and_a_clock_that_ran_ahead(self):
        self.arm()
        self.poll()
        path = self.root / "watch" / "robot.csv"
        with path.open("a") as out:
            out.write("2026-12-24T02:00:2")
        self.poll(40)
        self.poll(7200)                                                            # wrong by two hours
        self.poll(-7200 + 60)                                                      # and put right
        Controller(path, self.now)
        self.assertEqual([row[11:19] for row in self.table()[1:]], ["02:00:05", "02:00:45", "02:01:45"])
        self.memory = {}                                                           # state.json lost: go on after the last line
        self.poll(0)
        self.poll(40)
        Controller(path, self.now)
        self.assertEqual(len(self.table()), 5)

    def test_a_restart_that_lost_the_last_look_writes_nothing_twice(self):
        self.say("state", state="running")
        self.poll(1)
        before = json.dumps(self.memory)
        self.say("state", state="fault")
        self.say("start", attempt="r1")
        self.poll(3)
        self.say("state", state="running")
        self.poll(3)
        rows, known = self.table(), sources.attempts(self.root, self.memory)
        self.memory = json.loads(before)                                           # killed before the memory was saved
        self.poll(1)
        self.assertEqual((self.table(), sources.attempts(self.root, self.memory)), (rows, known))
        Controller(self.root / "watch" / "robot.csv", self.now)

    def test_a_full_disk_leaves_a_gap_and_is_said(self):
        self.arm()
        self.poll()
        with patch("sources._add", side_effect=OSError(28, "No space left on device")):
            found = self.poll(40)
        self.assertIn("No space left", found["problems"][0]["seen"])
        self.poll(40)
        self.assertEqual(len(self.table()), 3)
        Controller(self.root / "watch" / "robot.csv", self.now)

    # ---- attempts and signals

    def test_an_attempt_that_never_ended_stays_visible(self):
        self.say("start", attempt="r1", order="A-1")
        self.say("start", attempt="r2", order="A-2")
        self.say("end", attempt="r2", claim="done")
        found = self.poll()
        self.assertEqual([one["event"] for one in found["events"]], ["start", "start", "end"])
        known = sources.attempts(self.root, self.memory)
        self.assertEqual(known["r1"], {"order": "A-1", "started": common.stamp(NOW), "ended": None, "claim": None, "from": "outbox/robot"})
        self.assertEqual((known["r2"]["ended"], known["r2"]["claim"]), (common.stamp(NOW), "done"))
        for one in found["events"]:                                                # as work.log keeps them
            common.append(self.root / "watch" / "log" / "2026-12-24.jsonl", one)
        self.assertEqual(sources.attempts(self.root, {}), known)

    def test_the_first_line_wins_and_lines_that_disagree_settle_nothing(self):
        for more in ({"claim": "done"}, {"claim": "done"}, {"claim": "failed"}, {"claim": "done"}):
            self.say("end", attempt="r1", ago=0, **more)
            self.poll()
        one = sources.attempts(self.root, self.memory)["r1"]
        self.assertEqual((one["claim"], one["unclear"], one["ended"]), (None, ["claim"], common.stamp(NOW)))
        self.say("start", attempt="r1")
        found = self.poll()
        self.assertEqual(found["events"], [])
        self.assertIn("used for two attempts", found["problems"][0]["seen"])

    def test_a_counter_that_begins_at_one_again_is_said(self):
        self.put("line.csv", "Cycle,Time\n")
        self.connect({"id": "line", "from": "table", "path": "line.csv", "columns": {"attempt": "Cycle", "ended": "Time"}})
        def shift(units):
            found = []
            for number in range(units):
                self.now += timedelta(seconds=60)
                with (self.root / "line.csv").open("a") as out:
                    out.write(f"{number},{common.stamp(self.now)}\n")
                said = self.poll()
                found += [one["seen"] for one in said["problems"]]
                for one in said["events"]:                   # as work.log keeps them
                    common.append(self.root / "watch" / "log" / f"{one['at'][:10]}.jsonl", one)
            return found
        self.assertEqual(shift(12), [])
        self.now += timedelta(hours=8)
        self.assertIn("The name 0 was used for two attempts, and only one of them is counted.", shift(3)[0])
        self.memory["attempts"], self.memory["said"] = {}, {}                       # long since only in the log
        self.assertIn("The name 0 was used for two attempts", shift(3)[0])
        self.assertTrue(self.on("source_broken", "line"))    # a robot that works well, and not one unit of it counts
        self.assertIn('"each_day": true', next(one["seen"] for one in self.signals() if one["part"] == "line" and one["on"]))
        self.assertIsNot(self.on("no_work_done"), True)
        self.connect({"id": "line", "from": "table", "path": "line.csv", "each_day": True, "columns": {"attempt": "Cycle", "ended": "Time"}})
        self.now += timedelta(days=1)
        self.assertEqual(shift(3), [])                       # with the date in front each name is its own
        self.assertFalse(self.on("source_broken", "line"))
        self.assertIn(f"{self.now.astimezone():%Y-%m-%d}-2", self.memory["attempts"])
        with self.assertRaisesRegex(ValueError, "a line for each finished attempt"):
            self.connect({"id": "line", "from": "table", "path": "line.csv", "each_day": True, "columns": {"attempt": "Cycle", "event": "What", "at": "Time"}})

    def cycle(self, name, took=30, rest=10):
        self.say("start", attempt=name)
        self.now += timedelta(seconds=took)
        self.say("end", attempt=name, claim="done")
        self.poll(rest)

    def test_an_attempt_is_stuck_when_it_takes_far_longer_than_usual_here(self):
        self.say("start", attempt="slow")
        self.poll(100)
        self.assertEqual((self.on("attempt_stuck"), self.on("attempt_stuck", pace=30)), (None, False))
        self.poll(100)
        self.assertEqual(self.on("attempt_stuck", pace=30), True)                  # over 150 s: a person said 30 s is usual
        for number in range(5):
            self.cycle(f"r{number}")
        self.assertEqual(self.on("attempt_stuck"), False)                          # the slow one was given up, not still running
        self.say("start", attempt="r9")
        self.poll(145)
        self.assertEqual(self.on("attempt_stuck"), False)
        self.poll(10)
        one = [one for one in self.signals() if one["kind"] == "attempt_stuck"][0]
        self.assertEqual((one["on"], one["numbers"]["attempt"]), (True, "r9"))
        self.say("alive")
        self.poll()
        self.assertEqual(self.on("attempt_stuck"), True)
        self.poll(300)
        self.assertEqual((self.on("attempt_stuck"), self.on("robot_silent")), (None, True))
        self.poll(sources.DAY)
        self.assertEqual(self.on("attempt_stuck"), None)

    def test_no_work_done_needs_the_robot_to_say_it_is_working(self):
        self.arm()
        self.reading = {"state": "running", "says": "It is working."}
        for number in range(6):
            self.cycle(f"r{number}")                                               # one every 40 s
        self.assertEqual(self.on("no_work_done"), False)
        for _ in range(33):
            self.poll()
        self.assertEqual(self.on("no_work_done"), True)
        self.reading = {"state": "idle", "says": "No program is running."}
        for _ in range(13):
            self.poll()
        self.assertEqual(self.on("no_work_done"), False)
        for _ in range(130):
            self.poll()
        self.reading = {"state": "running", "says": "It is working."}
        self.poll()
        self.assertEqual(self.on("no_work_done"), False)                           # the break before does not count against it

    def test_trouble_that_goes_on_is_seen_again_and_not_only_when_it_began(self):
        """Or it would never lie after a fix that somebody reported, and nobody would be called again."""
        for number in range(6):
            self.cycle(f"r{number}")
        self.say("start", attempt="r9")
        self.say("state", state="running")
        for _ in range(8):
            self.poll(60)
            self.say("state", state="running")
        said = self.now
        for _ in range(5):
            self.poll(60)
            self.say("state", state="running")
        for kind in ("attempt_stuck", "no_work_done"):
            one, = [one for one in self.signals() if one["kind"] == kind]
            self.assertTrue(one["on"] and one["at"] > common.stamp(said), one)

    def test_happenings_are_repeated_for_a_while_and_never_taken_back(self):
        self.arm()
        self.reading = {"state": "running", "program": "pack-v1", "says": "It is working."}
        self.poll()
        self.say("change", what="policy", to="v42", **{"from": "v41"})
        self.say("problem", kind="collision", seen="The arm touched the shelf.")
        self.say("problem", kind="jam", seen="three weeks ago", ago=21 * sources.DAY)
        self.reading = {"state": "running", "program": "pack-v2", "says": "It is working."}
        self.poll()
        self.assertEqual((self.on("changed", "policy"), self.on("changed", "program"), self.on("collision"), self.on("jam")),
                         (True, True, True, "absent"))
        when = lambda: [one["at"] for one in self.signals() if one["kind"] == "collision"]
        first = when()
        for _ in range(4):                                   # software that repeats its alarm says one thing, not four
            self.poll(100)
            self.say("problem", kind="collision", seen="The arm touched the shelf.")
            self.poll()
        self.assertEqual(when(), first)
        self.poll(300)
        self.assertEqual(when(), first)
        self.say("problem", kind="collision", seen="The arm touched the shelf.")
        self.poll()
        self.assertNotEqual(when(), first)                   # after five quiet minutes it has happened again
        self.poll(1000)
        self.assertEqual((self.on("changed"), self.on("collision")), ("absent", "absent"))

    def test_the_robots_own_alignment_check_counts_the_first_time(self):
        self.say("measure", name="calibration error", camera="side", value=0.4, limit=1, unit="mm")
        self.poll()
        self.assertEqual(self.on("camera_moved"), False)
        self.say("measure", name="calibration error", camera="side", value=-3.1, limit=1, unit="mm")
        self.poll()
        self.assertEqual(self.on("camera_moved"), True)

    def test_a_measure_over_its_limit_three_times_running(self):
        for value in (300, 310, 100, 300, 310):
            self.say("measure", name="policy answer", value=value, limit=250, unit="ms")
        self.say("measure", name="motor", value=90, limit=70, unit="degrees")
        self.poll()
        self.assertEqual((self.on("slow_answer"), self.on("other")), (False, False))
        self.say("measure", name="policy answer", value=400, limit=250, unit="ms")
        self.poll()
        self.assertEqual(self.on("slow_answer"), True)
        self.poll(700)
        self.assertEqual(self.on("slow_answer"), None)

    def test_a_writer_whose_clock_is_wrong(self):
        self.say("alive")
        self.poll()
        self.say("start", attempt="r1", ago=-5 * 3600)
        event = self.poll()["events"][0]
        self.assertEqual((event["at"], event["clock"]), (common.stamp(self.now), "station"))
        self.assertEqual(self.on("clock_wrong"), True)
        self.say("start", attempt="r2")
        self.poll()
        self.assertEqual(self.on("clock_wrong"), "absent")
        self.say("alive", ago=3600)
        self.poll()
        self.assertEqual(self.on("clock_wrong"), True)

    def test_a_robot_whose_clock_is_behind_is_still_heard(self):
        for ago in (45, 120, 26 * 3600):
            with self.subTest(ago):
                self.setUp()
                self.say("alive", ago=ago)
                self.poll()
                for _ in range(4):
                    self.say("state", state="fault", reason="protective_stop", ago=ago)
                    self.poll(30)
                self.assertEqual((self.on("robot_stopped"), self.on("clock_wrong")), (True, True if ago > 60 else "absent"))
                self.say("problem", kind="collision", ago=ago)
                self.poll()
                self.assertEqual(self.on("collision"), True)

    def test_a_file_that_is_replaced_is_no_news(self):
        self.say("state", state="fault", ago=9)
        self.poll()
        self.say("alive")
        self.poll()
        self.put("outbox/robot.jsonl", "".join(json.dumps(one) + "\n" for one in (
            {"at": common.stamp(self.now - timedelta(days=3)), "event": "problem", "kind": "collision"},
            {"at": common.stamp(self.now - timedelta(days=3)), "event": "state", "state": "fault"})))
        self.poll()
        self.assertEqual((self.on("collision"), self.on("robot_stopped"), self.on("clock_wrong")), ("absent", None, "absent"))

    def test_a_line_cannot_come_from_the_future(self):
        """A minute or two ahead is enough for a unit's pictures to be taken when the next one is on the bench."""
        self.say("alive", ago=-90)
        self.poll()
        self.say("end", attempt="r1", ago=-90)
        event, = self.poll()["events"]
        self.assertEqual((event["at"], self.on("clock_wrong")), (common.stamp(self.now), True))
        self.say("end", attempt="r2", ago=-9)
        event, = self.poll()["events"]
        self.assertEqual((event["at"], self.on("clock_wrong")), (common.stamp(self.now), "absent"))

    def test_a_writer_that_is_wrong_every_time_is_a_broken_source(self):
        self.put("outbox/robot.jsonl", "state=running\n" * 2)
        self.poll()
        self.assertEqual(self.on("source_broken", "outbox/robot"), None)
        with (self.root / "outbox" / "robot.jsonl").open("a") as out:
            out.write("state=running\n")
        self.poll()
        self.assertEqual(self.on("source_broken", "outbox/robot"), True)
        self.say("alive")
        self.poll()
        self.assertEqual(self.on("source_broken", "outbox/robot"), False)

    def test_a_stop_holds_no_work_from_before_the_last_sign_that_all_was_well(self):
        """Many programs write "running" once, when the shift begins, and from then on only that they are alive."""
        self.say("state", state="running")
        for _ in range(6):
            self.poll(60)
            self.say("alive")
        well = common.stamp(self.now)
        self.poll(20)
        self.say("state", state="fault", reason="protective_stop")
        self.poll()
        one = next(one for one in self.signals() if one["kind"] == "robot_stopped" and one["on"])
        self.assertEqual(one["last_good"], well)

    # ---- the list

    def test_a_robot_program_on_another_computer_is_read_from_a_shared_folder(self):
        shared = self.root / "elsewhere" / "robot.jsonl"
        shared.parent.mkdir()
        self.assertFalse(sources.test({"id": "cell", "from": "outbox", "path": str(shared)}, NOW, self.root)["ok"])
        common.append(shared, {"at": common.stamp(self.now), "event": "start", "attempt": "r1"})
        common.append(shared, {"at": common.stamp(self.now), "event": "alive"})
        self.connect({"id": "cell", "from": "outbox", "path": str(shared)})
        self.assertEqual([(event["by"], event["event"]) for event in sources.poll(self.root, self.now, self.memory)["events"]][:1], [("outbox/cell", "start")])
        self.now += timedelta(seconds=30)
        common.append(shared, {"at": common.stamp(self.now), "event": "alive"})
        sources.poll(self.root, self.now, self.memory)
        self.now += timedelta(minutes=5)                     # it used to write all the time: its silence means something
        sources.poll(self.root, self.now, self.memory)
        self.assertEqual([one["on"] for one in sources.signals(self.memory, self.now) if (one["kind"], one["part"]) == ("robot_silent", "outbox/cell")], [True])

    def test_a_pause_is_no_work_that_does_not_finish(self):
        def tell(event, **more):
            common.append(self.root / "outbox" / "robot.jsonl", {"at": common.stamp(self.now), "event": event, **more})
        for name in range(8):
            tell("state", state="running")
            tell("start", attempt=f"u{name}")
            self.now += timedelta(seconds=45)
            tell("end", attempt=f"u{name}", claim="done")
            sources.poll(self.root, self.now, self.memory)
        for _ in range(20):                                  # a coffee break of five minutes
            tell("state", state="idle")
            self.now += timedelta(seconds=15)
            sources.poll(self.root, self.now, self.memory)
        for seconds, expected in ((15, False), (15, False), (400, True)):
            for _ in range(0, seconds, 15):
                tell("state", state="running")
                self.now += timedelta(seconds=15)
                sources.poll(self.root, self.now, self.memory)
            on = [one["on"] for one in sources.signals(self.memory, self.now) if one["kind"] == "no_work_done"]
            self.assertEqual(bool(on and on[0]), expected, seconds)

    def two_robots(self, minutes, fast=True, slow=True):
        """One needs 10 seconds and says what it does, the other 6 minutes and says nothing. What was on in between."""
        on = set()
        for _ in range(minutes * 4):
            self.now += timedelta(seconds=15)
            count = int((self.now - NOW).total_seconds() / 15)
            self.say("state", writer="fast", state="running" if fast is not None else "idle")
            self.say("state", writer="other", state="running")
            if fast:
                self.say("start", writer="fast", attempt=f"f{count}", ago=12)
                self.say("end", writer="fast", attempt=f"f{count}", ago=2)
            if slow and count % 24 == 0:
                self.say("end", writer="slow", attempt=f"s{count - 24}")
                self.say("start", writer="slow", attempt=f"s{count}")
            self.poll(0)
            on |= {one["kind"] for one in self.signals() if one["on"]}
        return on

    def test_two_robots_are_measured_each_by_its_own_time(self):
        self.poll()
        self.assertEqual(self.two_robots(45), set())
        self.assertEqual(self.two_robots(20, fast=None), set())                    # one rests, and the other goes on
        self.assertEqual(self.two_robots(1), set())
        self.assertEqual(self.two_robots(5, fast=False), {"no_work_done"})         # it says that it works, and finishes nothing
        self.assertEqual(self.two_robots(20, slow=False), {"attempt_stuck"})

    def test_units_that_are_written_down_in_one_go_are_not_missed_before(self):
        self.arm()
        self.put("line.csv", "Cycle,Time\n")
        self.connect({"id": "arm", "from": "ur", "host": "192.168.0.10"},
                     {"id": "line", "from": "table", "path": "line.csv", "columns": {"attempt": "Cycle", "ended": "Time"}})
        self.reading = {"state": "running", "says": "It is working."}
        def shift(day, units=60):
            seen, rows = set(), []
            for number in range(units):
                self.poll(60)
                rows.append(f"{day}-{number},{common.stamp(self.now)}\n")
                seen.add(self.on("no_work_done"))
            with (self.root / "line.csv").open("a") as out:
                out.writelines(rows)
            self.assertEqual(len(self.poll()["events"]), units)
            return seen
        self.assertEqual(shift(1), {None})
        self.assertEqual(shift(2), {False, None})
        for _ in range(3):                                                         # and now each at once
            shift(self.now, 1)
        self.poll(400)
        self.assertEqual(self.on("no_work_done"), True)

    def test_a_log_in_the_time_of_another_country_is_said(self):
        self.put("line.csv", "Cycle,Time\n")
        self.connect({"id": "line", "from": "table", "path": "line.csv", "columns": {"attempt": "Cycle", "ended": "Time"}})
        self.now += timedelta(hours=3)
        for late, expected in ((3600, True), (5, "absent"), (900, "absent")):
            for number in range(5):
                self.poll(60)
                with (self.root / "line.csv").open("a") as out:
                    out.write(f"{late}-{number},{common.stamp(self.now - timedelta(seconds=late))}\n")
                self.poll()
            self.assertEqual(self.on("clock_wrong", "line"), expected, late)

    def test_the_list_is_checked_with_what_to_change(self):
        (self.root / "runs").mkdir()
        runs = {"id": "a", "from": "runs", "path": "runs"}
        table = {"id": "t", "from": "table", "path": "log.csv", "columns": {"attempt": "Cycle", "ended": "Time"}}
        for wrong, says in (({}, "list"), ([runs, runs], "own name"), ([{**runs, "path": "nowhere"}], "There is no folder"),
                            ([{**runs, "command": "rm"}], "means nothing here"), ([{**runs, "from": "magic"}], "lerobot"),
                            ([{"id": "arm", "from": "ur"}], "host"), ([{**table, "columns": {"ended": "Time"}}], "attempt"),
                            ([{**table, "columns": {**table["columns"], "state": "S"}}], "exactly one"),
                            ([{**table, "words": {"claim": {"OK": "delivered"}}}], "may only mean"), ([{**table, "time": "yyyy"}], '"time"'),
                            ([{**table, "words": {"claim": {"OK": ["done"]}}}], "may only mean"), ([{**runs, "path": 7}], "path"),
                            ([{**runs, "from": ["runs"]}], '"from" is one of'), ([{**runs, "from": {}}], '"from" is one of'),
                            ([{**runs, "since": "0001-01-01T00:00:00+14:00"}], '"since" is a time')):
            with self.subTest(says), self.assertRaisesRegex(ValueError, says):
                sources.save(self.root, wrong, NOW)
        self.assertEqual(self.connect(runs, {"id": "o", "from": "outbox"}), [{**runs, "since": common.stamp(NOW)}, {"id": "o", "from": "outbox"}])
        self.assertEqual(sources.load(self.root)[0]["since"], common.stamp(NOW))

    def test_a_damaged_list_leaves_the_last_good_one_in_use(self):
        self.arm()
        self.poll()
        self.put("watch/sources.json", '[{"id": "arm", ')
        found = self.poll()
        self.assertEqual((len(self.asked), self.on("source_broken", "sources.json")), (2, True))
        self.assertIn("not readable JSON", found["problems"][0]["seen"])
        self.assertEqual(self.poll()["problems"], [])
        (self.root / "watch" / "sources.json").unlink()                            # gone is not the same as empty
        self.poll()
        self.assertEqual((len(self.asked), self.on("source_broken", "sources.json")), (4, True))
        self.put("watch/sources.json", [{"id": "arm", "from": "ur"}, {"id": "press", "from": "ur", "host": "192.168.0.11"}])
        self.poll()                                          # one wrong entry stops no other, and the one from before is read in its place
        self.assertEqual(([one for one, _ in self.asked[4:]], self.on("source_broken", "sources.json")), (["arm", "press"], True))
        def newer(one):
            if one["id"] == "arm":
                raise ValueError("this page may move something")
        with patch.object(sources._robots(), "check", newer):          # what was right before and is refused by now is not read on
            self.poll()
        self.assertEqual([one for one, _ in self.asked[6:]], ["press"])
        self.connect()
        self.poll()
        self.assertEqual((self.on("source_broken", "sources.json"), self.on("robot_silent")), (False, "absent"))

    def test_a_list_that_crashed_the_check_does_not_stop_the_watch(self):
        for one in ({"id": "a", "from": ["runs"]}, {"id": "a", "from": "runs", "path": "x", "since": "0001-01-01T00:00:00+14:00"}):
            self.put("watch/sources.json", [one])
            self.poll()
            self.assertEqual(self.on("source_broken", "sources.json"), True)

    def test_a_source_that_would_never_be_read_says_so(self):
        (self.root / "runs").mkdir()
        self.connect({"id": "a", "from": "runs", "path": "runs", "since": "2099-01-01T00:00:00Z"})
        found = [self.poll()["problems"] for _ in range(3)]
        self.assertIn("still to come", found[2][0]["seen"])
        self.assertEqual(self.on("source_broken", "a"), True)

    def test_an_unplugged_disk_is_a_broken_source_after_three_looks_and_hides_nothing_else(self):
        folder = self.root / "disk"
        folder.mkdir()
        self.connect({"id": "a", "from": "runs", "path": "disk"}, {"id": "arm", "from": "ur", "host": "192.168.0.10"})
        folder.rename(self.root / "gone")
        self.poll()
        self.assertEqual(self.on("source_broken", "a"), None)
        self.poll()
        self.assertIn("is not there", self.poll()["problems"][0]["seen"])
        self.assertEqual((self.on("source_broken", "a"), self.on("robot_stopped")), (True, False))
        (self.root / "gone").rename(folder)
        self.poll()
        self.assertEqual(self.on("source_broken", "a"), False)

    def test_a_network_folder_that_never_answers_holds_nobody_up(self):
        (self.root / "runs").mkdir()
        source, stuck = self.connect({"id": "a", "from": "runs", "path": "runs"})[0], threading.Event()
        self.addCleanup(stuck.set)
        with patch.dict(sources.ADAPTERS, {"runs": (lambda *_: stuck.wait(5), True, ())}):
            for _ in range(2):                                                     # the second time it does not even wait
                with self.assertRaisesRegex(ValueError, "does not answer"):
                    sources._look(self.root, source, {}, self.now, patience=0.05)
        stuck.set()
        self.assertEqual(self.poll()["problems"], [])

    def test_a_network_folder_that_answers_late_is_read_all_the_same(self):
        self.poll()
        self.connect({"id": "a", "from": "runs", "path": "."})
        found, look, waits = [{"at": common.stamp(self.now), "event": "end", "attempt": "r1"}], sources._look, []
        def read(path, source, mine, after, now):
            time.sleep(0.3)
            mine["looks"] = mine.get("looks", 0) + 1
            return found, []
        def quick(*given):
            begun = time.monotonic()
            try:
                return look(*given, patience=0.2)
            finally:
                waits.append(time.monotonic() - begun > 0.1)
        with patch.dict(sources.ADAPTERS, {"runs": (read, True, ())}), patch("sources._look", quick):
            self.assertEqual((self.poll()["events"], self.memory["sources"]["a"]["failed"]), ([], 1))
            time.sleep(0.4)
            self.assertEqual(self.names(self.poll()), [("end", "r1", None)])
            self.assertEqual((self.memory["sources"]["a"]["read"], self.memory["sources"]["a"]["failed"]), ({"looks": 1}, 0))
            self.poll()
        self.assertEqual(waits, [True, False, False])        # and holds up the turn only the first time

    # ---- what robot software saves

    def names(self, found):
        return [(one["event"], one["attempt"], one.get("claim")) for one in found["events"]]

    def test_lerobot_counts_the_episodes_that_are_added(self):
        def info(name, count, frames, **more):
            self.put(f"data/{name}/meta/info.json", {"codebase_version": "v3.0", "fps": 30, "total_episodes": count, "total_frames": frames, **more})
        info("old", 50, 15000)
        self.connect({"id": "pick", "from": "lerobot", "path": "data"})
        self.assertEqual(self.poll()["events"], [])                                # what was there before is history
        self.now += timedelta(seconds=60)
        info("old", 51, 15300)
        found = self.poll()["events"]
        self.assertEqual([(one["event"], one["attempt"], one["at"][11:19], one["clock"], one["by"]) for one in found],
                         [("start", "pick-old-episode-50", "02:00:55", "station", "pick"),
                          ("end", "pick-old-episode-50", "02:01:05", "station", "pick")])
        info("new", 0, 0)
        self.poll()
        self.put("data/new/meta/info.json", '{"fps": 30, "total_epi')              # caught while it is being rewritten
        self.assertEqual((self.poll()["problems"], self.on("source_broken", "pick")), ([], None))
        info("new", 2, 600)
        self.assertEqual(self.names(self.poll()), [("end", "pick-new-episode-0", None), ("end", "pick-new-episode-1", None)])
        info("new", 1, 300)                                                        # the folder was wiped and recorded again
        self.assertEqual(self.names(self.poll())[-1], ("end", "pick-new-again-2-episode-0", None))
        info("new", 10**12, 10**15)                                                # a damaged number must not keep us busy all night
        self.assertEqual(self.poll()["events"], [])
        info("theirs", 206, 9000)
        (self.root / "data" / "theirs" / ".cache").mkdir()
        found = self.poll()
        self.assertEqual(found["events"], [])
        self.assertIn("was downloaded", found["problems"][0]["seen"])

    def test_an_edited_or_copied_lerobot_set_is_no_new_work(self):
        def info(name, count, ago=0):
            self.put(f"data/{name}/meta/info.json", {"fps": 30, "total_episodes": count, "total_frames": count * 900}, ago)
        info("pack", 50)
        self.connect({"id": "pick", "from": "lerobot", "path": "data"})
        self.poll()
        info("pack", 49)                                                           # its own tool took one out, and left the old set there
        info("pack_old", 50, ago=600)
        found = self.poll()
        self.assertEqual(found["events"], [])
        self.assertIn("pack was downloaded, copied or edited with its 49 episodes", found["problems"][0]["seen"])
        info("pack", 50)
        self.assertEqual(self.names(self.poll(30))[-1], ("end", "pick-pack-again-2-episode-49", None))         # a name of its own
        info("copied", 50, ago=600)                                                # while this computer was off
        self.assertEqual(self.poll(7200)["events"], [])
        info("tonight", 20)                                                        # recorded while this computer was off
        self.assertEqual(len(self.poll(7200)["events"]), 20)

    def test_runs_as_monitor_py_reads_them(self):
        (self.root / "runs").mkdir()
        self.connect({"id": "rec", "from": "runs", "path": "runs"})
        self.now += timedelta(seconds=100)
        self.put("runs/r1/run.json", {"run": "r1", "state": "running", "order": "A", "started": "2026-12-24T02:01:00Z"})
        self.put("runs/r2/run.json", {"run": "r2", "state": "finished", "kind": "rehearsal", "ended": "2026-12-24T02:01:00Z"})
        self.put("runs/r3/run.json", '{"run": "r3", "sta')
        found = self.poll()
        self.assertEqual((self.names(found), found["problems"]), ([("start", "r1", None)], []))
        self.now += timedelta(seconds=100)
        self.put("runs/r1/run.json", {"run": "r1", "state": "stopped", "order": "A", "started": "2026-12-24T02:01:00Z",
                                      "ended": "2026-12-24T02:03:00Z"})
        found = self.poll()
        self.assertEqual(self.names(found), [("end", "r1", "stopped")])
        self.assertIn("r3 could not be read", found["problems"][0]["seen"])
        self.assertEqual(self.poll()["events"], [])

    def test_success_and_failure_folders_wait_until_the_attempt_is_sorted(self):
        (self.root / "droid").mkdir()
        self.connect({"id": "droid", "from": "folders", "path": "droid"})
        self.now += timedelta(seconds=30)
        name = "Thu_Dec_24_02-00-30_2026"
        self.put(f"droid/failure/2026-12-24/{name}/trajectory.h5", "x")
        self.old(self.root / "droid/failure/2026-12-24" / name, 0)
        self.assertEqual(self.poll()["events"], [])                                # it is still being recorded
        (self.root / "droid" / "success" / "2026-12-24").mkdir(parents=True)
        (self.root / "droid/failure/2026-12-24" / name).rename(self.root / "droid/success/2026-12-24" / name)
        self.put("droid/failure/clip_7.mp4", "x")
        self.assertEqual(sorted(self.names(self.poll(70))), [("end", name, "done"), ("end", "clip_7", "failed")])
        self.assertEqual(self.poll()["events"], [])

    def bag(self, name, files=("x.mcap",), start=1766541600, custom=""):
        for file in files:
            self.put(f"bags/{name}/{file}", "")
        return self.put(f"bags/{name}/metadata.yaml", "rosbag2_bagfile_information:\n  version: 9\n  storage_identifier: mcap\n  duration:\n"
                        "    nanoseconds: 41000000000\n  starting_time:\n"
                        f"    nanoseconds_since_epoch: {start}000000000\n  topics_with_message_count:\n    - topic_metadata:\n"
                        f"        name: /stack/_action/status\n  relative_file_paths:\n    - x.mcap\n  custom_data: {custom or '~'}\n")

    def test_ros_bags(self):
        (self.root / "bags").mkdir()
        self.connect({"id": "ros", "from": "ros2-bag", "path": "bags"})
        self.put("bags/open/x_0.mcap", "", ago=-5)
        self.assertEqual(self.poll()["events"], [])                                # not closed yet
        self.bag("b1", custom="\n    order: A-1\n    attempt: r9")
        self.bag("sim", start=12)
        found = self.poll()["events"]
        self.assertEqual([(one["event"], one["attempt"], one.get("order"), one.get("clock")) for one in found],
                         [("start", "r9", "A-1", None), ("end", "r9", "A-1", None), ("end", "sim", None, "station")])
        self.assertIn("never closed", self.poll(700)["problems"][0]["seen"])
        magic = b"\x89MCAP0\r\n"
        body = b"\x0b" + struct.pack("<QQHIIIIQQI", 46, 2, 0, 1, 0, 0, 1, 1766541600 * 10**9, 1766541609 * 10**9, 0)
        (self.root / "bags" / "one.mcap").write_bytes(magic + body + b"\x02" + struct.pack("<QQQI", 20, len(magic), 0, 0) + magic)
        self.old(self.root / "bags" / "one.mcap", 0)
        self.assertEqual([one["at"][11:19] for one in self.poll()["events"]], ["02:00:00", "02:00:09"])

    def test_the_goals_of_a_ros_action(self):
        self.bag("b1", files=("b_0.db3",))
        path = self.root / "bags" / "b1" / "b_0.db3"
        path.unlink()
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE topics (id INTEGER, name TEXT, type TEXT)")
            db.execute("CREATE TABLE messages (id INTEGER, topic_id INTEGER, timestamp INTEGER, data BLOB)")
            db.execute("INSERT INTO topics VALUES (1, '/stack/_action/status', 'action_msgs/msg/GoalStatusArray')")
            for second, goals in enumerate(([(9, 4), (1, 1)], [(9, 4), (1, 2)], [(1, 6), (2, 2)])):
                data = b"\0\1\0\0" + struct.pack("<I", len(goals))
                for goal, status in goals:
                    data += bytes([goal]) * 16
                    data += b"\0" * (-(len(data) - 4) % 4) + struct.pack("<iIb", 1, 2, status)
                db.execute("INSERT INTO messages VALUES (?, 1, ?, ?)", (second, (1766541600 + second) * 10**9, data))
        db.close()
        found = sources.test({"id": "ros", "from": "ros2-bag", "path": "bags"}, self.now, self.root)
        self.assertIn('set "action" to one of: /stack.', found["says"])
        events, notes = sources._bags(self.root / "bags", {"action": "/stack"}, {}, 0, self.now)
        self.assertEqual([(one["event"], one["attempt"][:2], one.get("claim")) for one in events],
                         [("start", "01", None), ("end", "01", "failed"), ("start", "02", None)])
        self.assertEqual(notes, [])
        self.now += timedelta(seconds=100)
        self.assertIn("It has: /stack", sources._bags(self.root / "bags", {"action": "/stak"}, {}, 0, self.now)[1][0])

    def test_a_behaviour_tree_log_is_read_without_a_lock(self):
        path = self.root / "bt.db3"
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        db.execute("CREATE TABLE Transitions (timestamp INTEGER PRIMARY KEY NOT NULL, session_id INTEGER NOT NULL, node_uid INTEGER NOT NULL, "
                   "duration INTEGER, state INTEGER NOT NULL, extra_data VARCHAR)")
        db.execute("CREATE TABLE Nodes (session_id INTEGER NOT NULL, fullpath VARCHAR, node_uid INTEGER NOT NULL)")
        db.executemany("INSERT INTO Nodes VALUES (1, ?, ?)", (("root", 1), ("pick", 2)))

        def state(node, value, ago=0):
            at = int((self.now - timedelta(seconds=ago)).timestamp() * 1e6) + node
            db.execute("INSERT INTO Transitions VALUES (?, 1, ?, 0, ?, '')", (at, node, value))
            db.commit()
        state(1, 1, ago=60)
        state(1, 2, ago=50)
        self.connect({"id": "tree", "from": "behaviour-tree", "path": "bt.db3"})
        for seconds, node, value in ((0, 1, 1), (3, 2, 1), (3, 2, 3), (3, 1, 3), (3, 1, 0), (3, 1, 1), (3, 1, 0)):
            self.now += timedelta(seconds=seconds)
            state(node, value)
        found = self.poll()
        self.assertEqual([(one["event"], one.get("claim")) for one in found["events"]],
                         [("start", None), ("end", "failed"), ("start", None), ("end", "stopped")])
        self.assertEqual(found["events"][0]["attempt"], "tree-20261224-020000-000")
        path.write_bytes(path.read_bytes()[:5000])
        self.assertEqual((self.poll()["problems"], self.on("source_broken", "tree")), ([], None))

    def test_any_table(self):
        path = self.put("cycles.csv", "Zeit;Zyklus;Ergebnis;Auftrag\n24.12.2026 01:00:00;1;OK;A-1\n")
        local = lambda ago=0: (self.now - timedelta(seconds=ago)).astimezone().strftime("%d.%m.%Y %H:%M:%S")
        self.connect({"id": "line", "from": "table", "path": "cycles.csv", "time": "%d.%m.%Y %H:%M:%S",
                      "columns": {"attempt": "Zyklus", "ended": "Zeit", "claim": "Ergebnis", "order": "Auftrag"},
                      "words": {"claim": {"OK": "done", "NG": "failed"}}})
        self.poll(3600)
        with path.open("a") as out:
            out.write(f"{local()};2;NG;A-2\n{local()};3;??;\nnonsense;4;OK;\n{local()};5;O")
        found = self.poll()
        self.assertEqual(self.names(found), [("end", "2", "failed"), ("end", "3", None)])
        self.assertEqual(found["events"][0]["order"], "A-2")
        self.assertTrue(any('"??" is not in the table of words' in one["seen"] for one in found["problems"]))
        self.assertTrue(any("1 line could not be used" in one["seen"] for one in found["problems"]))
        with path.open("a") as out:
            out.write("K;\n")
        self.assertEqual(self.names(self.poll()), [("end", "5", "done")])
        with path.open("a") as out:
            out.writelines(f"{local()};{n};odd{n};\n" for n in range(100, 120))
        self.assertLessEqual(len(self.poll()["problems"]), 5)                      # twenty odd words do not become twenty messages

    def test_a_table_that_is_written_anew_loses_nothing_and_says_nothing_twice(self):
        """attempts.csv is replaced whole (MONITOR.md), and a row may be there before its attempt has an end."""
        rows, found, heads = [], [], ",".join(["attempt", "started", "ended"] + [f"torque_of_screw_{n}" for n in range(20)])
        self.poll()
        def look(seconds):
            self.put("attempts.csv", "\n".join([heads] + [",".join(row) for row in rows]) + "\n")
            self.now += timedelta(seconds=seconds - 5)
            events = self.poll()["events"]
            found.extend((one["event"], one["attempt"]) for one in events)
            for one in events:                                                     # as work.log keeps them
                common.append(self.root / "watch" / "log" / f"{one['at'][:10]}.jsonl", one)
        for number in range(12):
            rows.append([f"r{number}", common.stamp(self.now), ""])
            look(20)
            rows[-1][2] = common.stamp(self.now)
            look(40)
            self.memory["attempts"].pop(f"r{number - 7}", None)                    # long since only in the log
        self.assertEqual(found, [(event, f"r{number}") for number in range(12) for event in ("start", "end")])
        rows[:] = [[f"x{number}", common.stamp(self.now), common.stamp(self.now)] for number in range(40)]         # and longer than before
        look(600)
        self.assertEqual(len([one for one in found if one[0] == "end"]), 52)
        rows.append(["last", common.stamp(self.now), ""])
        look(20)
        look(1200)
        self.assertEqual(self.on("attempt_stuck", "attempts.csv"), True)

    def test_a_table_of_states_that_is_written_anew_does_not_fill_the_disk(self):
        """The end of a line is filled in when the next state begins, so the whole file is new each time, with all its old lines."""
        self.put("states.csv", "Start,End,State\n")
        self.connect({"id": "plc", "from": "table", "path": "states.csv", "columns": {"at": "Start", "state": "State"}})
        rows, taken = [], []
        for number in range(40):
            rows += [[common.stamp(self.now), "", "running" if number % 2 else "idle"]]
            rows[-2:-1] = [[one[0], common.stamp(self.now), one[2]] for one in rows[-2:-1]]
            self.put("states.csv", "Start,End,State\n" + "".join(",".join(row) + "\n" for row in rows))
            taken += [(one["at"], one["state"]) for one in self.poll(60)["events"]]
        self.assertEqual(taken, [(row[0], row[2]) for row in rows])
        rows += [[common.stamp(self.now), "", "running"], [common.stamp(self.now), "", "fault"]]           # two within one second
        for _ in range(3):
            self.put("states.csv", "Start,End,State\n" + "".join(",".join(row) + "\n" for row in rows))
            self.assertEqual(self.poll()["robot"]["state"], "fault")
            rows[-1][1] += "."

    def test_a_table_of_states_in_json_lines(self):
        self.put("state.jsonl", "")
        self.connect({"id": "plc", "from": "table", "path": "state.jsonl", "columns": {"at": "t", "state": "s", "code": "alarm"},
                      "words": {"state": {"1": "running", "4": "fault"}}})
        self.now += timedelta(seconds=10)
        ms = int(self.now.timestamp() * 1000)
        self.put("state.jsonl", f'{{"t":{ms - 4000},"s":1}}\nbroken\n{{"t":{ms},"s":4,"alarm":"E12"}}\n{{"t":{ms},"s":9}}\n')
        robot = self.poll(1)["robot"]
        self.assertEqual((robot["state"], robot["code"], robot["by"]), ("fault", "E12", "plc"))
        self.assertEqual(len(self.table()), 3)

    def test_what_a_person_sees_when_connecting(self):
        self.arm()
        arm = {"id": "arm", "from": "ur", "host": "192.168.0.10"}
        self.assertEqual(sources.test(arm, NOW, self.root)["says"], "No program is running.")
        self.reading = Silent("Nothing answers at 192.168.0.10.")
        self.assertEqual(sources.test(arm, NOW, self.root), {"ok": False, "says": "Nothing answers at 192.168.0.10.", "sample": None})
        self.assertEqual(sources.test({"id": "o", "from": "outbox"}, NOW, self.root)["says"], "Nothing in there yet.")
        self.put("cycles.csv", "Time,Cycle\n2026-12-24T01:00:00Z,7\n")
        table = {"id": "t", "from": "table", "path": "cycles.csv", "columns": {"attempt": "Cycle", "ended": "Time"}}
        found = sources.test(table, NOW, self.root)
        self.assertEqual((found["ok"], found["sample"]["attempt"]), (True, "7"))
        self.assertRegex(found["says"], r"^Found 1 finished attempt, the last one 7\. It ended 2\d December \d\d:00, 1 h ago\.$")
        self.assertIn("still to come", sources.test(table, NOW - timedelta(hours=2), self.root)["says"])
        found = sources.test({**table, "columns": {"attempt": "Number", "ended": "Time"}}, NOW, self.root)
        self.assertEqual((found["ok"], found["says"]), (False, "the log has no column called Number. It has: Time, Cycle"))

    def test_the_stations_own_record_of_attempts_is_read_without_being_set_up(self):
        """The count and the reports read runs/ and attempts.csv. The watch would otherwise say that no work was done."""
        self.poll()
        names = lambda: sorted(sources.attempts(self.root, self.memory))
        self.assertEqual(names(), [])
        self.now += timedelta(minutes=5)
        top, line = "attempt,order,ended,started\n", f"r1,A,{common.stamp(self.now)},{common.stamp(self.now - timedelta(seconds=40))}\n"
        self.put("attempts.csv", top + "old,A,2026-01-01T09:00:00Z,\n" + line)
        self.put("runs/r2/run.json", json.dumps({"run": "r2", "state": "finished", "ended": common.stamp(self.now), "order": "B"}))
        self.poll()
        self.now += timedelta(seconds=70)
        self.poll()
        self.now += timedelta(seconds=70)
        self.poll()
        self.assertEqual(names(), ["r1", "r2"])
        self.assertIsNotNone(sources.attempts(self.root, self.memory)["r1"]["started"])
        self.assertEqual([one for one in self.signals() if one["on"]], [])
        self.connect({"id": "mine", "from": "table", "path": "attempts.csv", "columns": {"attempt": "attempt", "ended": "ended"}})
        self.poll()
        self.assertNotIn("attempts.csv", self.memory["sources"])
        (self.root / "attempts.csv").unlink()
        self.connect()
        self.poll()
        self.assertEqual([one["seen"] for one in self.signals() if one["on"]], [])

    def test_a_whole_night(self):
        """Eight hours of a cell that says alive every 30 s, looked at every 10 s: nothing grows, nothing is raised."""
        with patch("sources.os.fsync"), patch("common.os.fsync"):
            for step in range(8 * 360):
                self.now += timedelta(seconds=10)
                if not step % 3:
                    self.say("state" if not step else "alive", **({"state": "running"} if not step else {}))
                if not step % 6:
                    self.say("start", attempt=f"n{step}")
                if step % 6 == 4:
                    self.say("end", attempt=f"n{step - 4}", claim="done")
                sources.poll(self.root, self.now, self.memory)
        self.assertEqual([one for one in self.signals() if one["on"] is not False], [])
        self.assertLess(len(json.dumps(self.memory)), 60_000)
        facts = Controller(self.root / "watch" / "robot.csv", self.now).totals(NOW + timedelta(seconds=10), self.now)
        self.assertEqual((facts["seconds"], facts["fault"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
