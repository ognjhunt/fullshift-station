"""Whole nights with a pretend cell and the real watch, and everything that may go wrong around it at 3 AM.

    python3 -m unittest test_watch                            a handful of the nights in scenarios/, and everything below
    FULLSHIFT_ALL_NIGHTS=1 python3 -m unittest test_watch     every one of them: more than a minute of processor time
"""
import json
import multiprocessing
import os
import tempfile
import threading
import time
import unittest
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import cameras
import common
import incidents
import kinds
import practice
import watch
from common import moment, stamp

HERE = Path(__file__).resolve().parent
START = datetime(2026, 3, 3, 22, 0).astimezone(timezone.utc)      # as in practice.py: a Tuesday, no change of clocks near it
HANDFUL = ("camera-moved", "protective-stop", "power-cut", "smoke-by-day-off-shift")


def play(path):
    """One night, in a process of its own. Returns what did not come out as it should."""
    scenario = json.loads(Path(path).read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as root:
        night = practice.play(scenario, root)
        signed_out = [one for one in scenario.get("then", []) if one.get("agent") is False]      # that night is about a problem being said
        return practice.expect(scenario, night) + ([] if signed_out else sorted({one.split(": ", 1)[1] for one in night["problems"]}))


class Scenarios(unittest.TestCase):
    def test_every_night_goes_as_its_file_says(self):
        every = sorted((HERE / "scenarios").glob("*.json"))
        nights = every if os.environ.get("FULLSHIFT_ALL_NIGHTS") == "1" else [path for path in every if path.stem in HANDFUL]
        self.assertGreaterEqual(len(nights), len(HANDFUL))
        with ProcessPoolExecutor(min(4, os.cpu_count() or 1), mp_context=multiprocessing.get_context("spawn")) as pool:
            for path, wrong in zip(nights, pool.map(play, map(str, nights))):
                with self.subTest(path.stem):
                    self.assertEqual(wrong, [])


class Night(unittest.TestCase):
    """A pretend cell with one fixed camera and a unit a minute, turned for as long as a test needs it."""

    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.root = Path(place.name)

    def begin(self, start=START, site=practice.SITE, book=practice.PEOPLE, agent=None, **scenario):
        self.now, self.memory, self.said = start, {}, []
        self.world = practice.World(self.root, dict({"cameras": {"side": "fixed"}, "units": 60}, **scenario), start)
        for name, value in (("site", site), ("people", book and {"people": book}), ("agent", agent)):
            if value is not None:
                common.write(self.root / "watch" / f"{name}.json", value)

    def turn(self, minutes, **parts):
        """Turns every half minute. `parts` take the place of what the watch reaches outside itself. Returns the last summary."""
        until = self.now + timedelta(minutes=minutes)
        while self.now < until:
            self.world.turn(self.now)
            io = self.world.io(self.now)
            vars(io).update(parts)
            last = watch.tick(self.root, self.now, io, self.memory)
            self.said += last["problems"]
            self.now += timedelta(seconds=30)
        return last

    def report(self, kind="someone_hurt", **more):
        return incidents.open_incident(self.root, kind, self.now, "Somebody at the cell says so.", who="person", by="Ana", **more)

    def open(self):
        return sorted(one["kind"] for one in incidents.every(self.root, still_open=True))

    def told(self):
        """Whom the last messages went to, and then none are left."""
        out, self.world.sent = sorted({one["person"] for one in self.world.sent}), []
        return out

    def sam_heard_of(self, kind):
        return any(kinds.KINDS[kind]["title"] in one["title"] for one in self.world.sent if one["person"] == "sam")

    def sheets(self):
        return sorted(path.parent.name for path in (self.root / "shifts").glob("*/sheet-1.json"))


class NothingStopsIt(Night):
    """A turn that fails is a night that nobody watches. Whatever is broken, danger is told, and what is broken is said."""

    def test_a_station_with_no_settings_at_all_is_watched(self):
        self.begin(site=None, book=None, cameras={}, robot=False, units=0)
        now = self.turn(2)
        self.assertEqual((now["shift"]["state"], now["incidents"], now["problems"], self.said), ("on", [], [], []))
        lines = []
        # And now with the real outside world, of which nothing is set up here.
        watch.run(self.root / "new", turns=1, say=lines.append)
        self.assertEqual([line.split("  ", 1)[1] for line in lines], ["nothing is open"])

    def test_a_damaged_file_silences_nobody_and_is_said(self):
        site = lambda **wrong: ("site", json.dumps(dict(practice.SITE, **wrong)))
        damaged = [("site", "{"), ("site", '["x"]'), site(hours="Mon-Fri 8-18"), site(hours=22), site(ready_min="45"), site(visits="mornings"),
                   site(breaks="at two"), site(travel_min="half an hour"),
                   ("people", "{"), ("agent", "{"), ("agent", '["x"]'), ("cameras", "{"), ("sources", "{"), ("secrets", "{")]
        for name, text in damaged:
            with self.subTest(name, text=text):
                self.setUp()
                self.begin()
                self.turn(1.5)
                (self.root / "watch" / f"{name}.json").write_text(text, encoding="utf-8")
                self.report()
                self.world.sent = []
                # As the real watch does it: the pretend cell has no cameras.json of its own.
                self.turn(1.5, **({"cameras": lambda: cameras.load(self.root)} if name == "cameras" else {}))
                self.assertIn("sam", self.told())
                if not self.said:                                                   # damaged sources are an incident after a while
                    self.turn(8)
                self.assertTrue(self.said or "source_broken" in self.open(), "nobody is told that this file is damaged")

    def test_a_bad_line_in_a_record_silences_nobody(self):
        for name, line in (("planned.jsonl", {"at": "x", "from": "y", "until": "z"}), ("checks.jsonl", {"round": "by hand"}), ("help.jsonl", {"on": True}),
                           ("setups.jsonl", {"id": "s1"})):
            with self.subTest(name):
                self.setUp()
                self.begin()
                common.append(self.root / "watch" / name, line)
                self.report()
                self.turn(1.5)
                self.assertIn("sam", self.told())

    def test_a_damaged_memory_starts_again_and_is_said(self):
        self.begin()
        self.turn(1)
        name = self.report()
        (self.root / "watch" / "state.json").write_text('{"looked": {"side": "2026-', encoding="utf-8")
        watch.run(self.root, turns=1, say=lambda _: None, io=self.world.io(self.now))
        now = common.read(self.root / "watch" / "now.json")
        self.assertEqual([one["id"] for one in now["incidents"]], [name])
        self.assertIn("state.json", " ".join(now["problems"]))

    def test_no_part_that_fails_takes_the_turn_with_it(self):
        def broken(*_, **__):
            raise RuntimeError("it broke")
        for part in ("cameras", "look", "poll", "signals", "attempts", "records", "receipts", "review", "online", "free", "later", "done",
                     "ask", "health", "answers", "alive", "share"):
            with self.subTest(part):
                self.setUp()
                self.begin(agent={"agent": "claude"})
                self.report()
                now = self.turn(1.5, **{part: broken})
                self.assertIn("sam", self.told())
                self.assertIn("it broke", " ".join([*self.said, str(now["agent"]["says"])]))

    def test_a_camera_that_never_answers_holds_nobody_up(self):
        never = threading.Event()
        self.addCleanup(never.set)
        cameras.save(self.root, [{"id": "side", "view": "side", "mount": "fixed", "picture": {"from": "file", "path": "side.jpg"}}])
        self.begin()
        self.report()
        began = time.monotonic()
        with mock.patch("cameras._file", lambda _: never.wait(20)), mock.patch("cameras.QUICK", 0.05):
            now = self.turn(3, cameras=lambda: cameras.load(self.root), look=cameras.look)
        self.assertLess(time.monotonic() - began, 5)
        self.assertIn("sam", self.told())
        self.assertIn("camera_missing", [one["kind"] for one in now["incidents"]])

    def test_danger_is_called_before_any_camera_is_waited_for(self):
        self.begin(cameras={"side": "fixed", "top": "fixed"})
        self.turn(2)
        order, told = [], self.world.io(self.now).tell
        incidents.open_incident(self.root, "someone_hurt", self.now, "Somebody is on the floor.", who="person", by="Ana")
        self.turn(1, look=lambda *_, **__: order.append("camera"), tell=lambda root, one, *rest: order.append(one["kind"]) or told(root, one, *rest))
        self.assertEqual(order[0], "someone_hurt")
        self.assertIn("camera", order)

    def test_real_cameras_are_looked_at_side_by_side(self):
        together = threading.Barrier(3, timeout=20)          # opens only when all three are being looked at at once

        def look(root, camera, now, robot=None):
            together.wait()
            if camera["id"] == "b":
                raise ValueError("no picture")
            return {"camera": camera["id"]}
        got = watch.look_at(self.root, [{"id": name} for name in "abc"], START, None, SimpleNamespace(beside=True, look=look))
        self.assertEqual([(camera["id"], bool(seen), problem) for camera, seen, problem in got], [("a", True, None), ("b", False, "no picture"), ("c", True, None)])

    def test_a_full_disk_does_not_stop_a_call_for_help(self):
        self.begin()
        self.turn(2)
        incidents.open_incident(self.root, "smoke_or_fire", self.now, "Smoke.", who="person", by="Ana")
        before = len(self.world.sent)
        self.world.quiet = True                              # the pretend robot's own recorder has no room either
        with mock.patch.object(common, "append", side_effect=OSError(28, "full")), mock.patch.object(common, "write", side_effect=OSError(28, "full")):
            self.turn(3)
        rang = self.world.sent[before:]
        self.assertTrue(rang)
        self.assertLess(len(rang), 12)                       # and not everybody again on every turn
        self.turn(1)
        self.assertEqual(incidents._unwritten, {})

    def test_a_unit_from_a_clock_that_runs_ahead_stops_nothing(self):
        self.begin(units=0)
        ahead = lambda n, result: {"id": f"r{n}", "attempt": f"a{n}", "kind": "work", "result": result, "person": False, "by_person": False,
                                   "ended": self.now + timedelta(minutes=30 + n), "answered": self.now, "job": "x"}
        self.world.units = [ahead(n, "not delivered" if n else "delivered") for n in range(5)]
        self.report()
        self.turn(3)
        self.assertIn("sam", self.told())

    def test_what_a_source_could_not_read_is_said(self):
        """A line that nobody can read may have been a unit, and units are what people are paid by."""
        self.begin()
        self.turn(1)
        with (self.root / "outbox" / "practice.jsonl").open("a", encoding="utf-8") as file:
            file.write('{"at": "yesterday", "event": "end", "attempt": "u1"}\n')
        self.turn(1)
        self.assertIn("practice", " ".join(self.said))

    def test_a_turn_that_fails_is_written_down_and_the_next_one_comes(self):
        self.begin()
        stop, lines, real = mock.Mock(**{"wait.return_value": False}), [], watch.tick
        with mock.patch("watch.tick", side_effect=[RuntimeError("something new"), RuntimeError("again")] + [mock.DEFAULT], wraps=real):
            watch.run(self.root, turns=3, say=lines.append, io=self.world.io(self.now), stop=stop)
        self.assertEqual([one["problem"] for one in common.lines(self.root / "watch" / "failures.jsonl")], ["something new", "again"])
        self.assertIn("nothing is open", lines[-1])

    def test_two_watches_cannot_run_on_one_folder(self):
        with watch.only_one(self.root):
            with self.assertRaisesRegex(ValueError, "already running"):
                watch.run(self.root, turns=1, say=self.fail)
            with watch.only_one(self.root / "another"):
                pass
        with watch.only_one(self.root):                                             # and it is free again afterwards
            pass

    def test_a_slow_thing_runs_beside_the_watch_and_once_at_a_time(self):
        later, gate, out = watch.Later(), threading.Event(), []
        self.assertTrue(later.start("look one", gate.wait, 5))
        self.assertFalse(later.start("look one", gate.wait, 5))
        self.assertTrue(later.start("health", lambda: 1 / 0))
        gate.set()
        for _ in range(200):
            out += later.done()
            if len(out) == 2:
                break
            time.sleep(0.01)
        self.assertEqual(sorted(out), [("health", None, "division by zero"), ("look one", True, None)])
        self.assertTrue(later.start("health", int))


class Clocks(Night):
    def test_a_computer_that_was_away_says_so(self):
        self.begin()
        self.turn(3)
        self.now += timedelta(minutes=4)
        self.turn(1)
        self.assertEqual(self.open(), [])                                           # a restart for an update is nobody's trouble
        self.now += timedelta(minutes=40)
        self.turn(1)
        one, = incidents.every(self.root)
        self.assertEqual((one["kind"], one["step"]), ("station_was_off", "checking"))
        self.assertLess(moment(one["last_good"]), self.now - timedelta(minutes=40))
        self.assertIn("off or asleep for 40 min", one["seen"])

    def test_a_computer_that_sleeps_twice_does_not_hold_all_later_work(self):
        self.begin()
        for minutes in (3, 3, 12):
            self.turn(minutes)
            if minutes == 3:
                self.now += timedelta(minutes=10)
        self.assertEqual([one["step"] for one in incidents.every(self.root)], ["closed"])
        self.assertIsNone(incidents.is_held(incidents.held(self.root), self.now))

    def test_a_computer_that_is_off_by_day_was_not_away(self):
        """Switched off after the night, and on again in time for the next one."""
        self.begin(START + timedelta(hours=8, minutes=10))
        self.turn(1)
        self.now = START + timedelta(hours=23, minutes=30)                          # 21:30: the station is being looked over
        self.assertEqual(self.turn(1)["shift"]["state"], "before")
        self.assertEqual(self.open(), [])

    def test_a_clock_that_is_set_back_blinds_nobody(self):
        self.begin(site={"hours": "always", "visits": "always"})
        self.turn(3)
        self.now -= timedelta(hours=1)
        self.world.cameras["side"]["state"] = "moved"
        self.world.quiet = True                                                     # the robot's lines are another story, see sources.py
        self.turn(6)
        self.assertIn("camera_moved", self.open())

    def test_the_first_second_of_a_shift_is_no_problem(self):
        self.begin()
        self.turn(0.5)
        self.assertEqual(self.said, [])

    def test_every_shift_gets_its_sheet(self):
        for name, site, start, minutes, sheets in (
                ("a shift that ends", {"hours": "22:00-22:10"}, START, 17, ["2026-03-03-2200"]),
                ("one right after another", {"hours": "22:00-22:10, 22:10-22:30"}, START, 17, ["2026-03-03-2200"]),
                ("a station that never stops", {"hours": "always"}, START + timedelta(minutes=110), 17, ["2026-03-03-0000"])):
            with self.subTest(name):
                self.setUp()
                self.begin(start, site)
                self.turn(minutes)
                self.assertEqual(self.sheets(), sheets)

    def test_a_computer_that_was_off_at_the_end_of_a_shift_still_writes_its_sheet(self):
        self.begin(site={"hours": "22:00-22:30, 23:00-23:30"})
        self.turn(5)
        self.now = START + timedelta(minutes=70)
        self.turn(1)
        self.assertEqual(self.sheets(), ["2026-03-03-2200"])

    def test_a_sheet_that_could_not_be_written_is_tried_again(self):
        self.begin(site={"hours": "22:00-22:10"})
        self.turn(14.5)
        with mock.patch("rounds.sheet", side_effect=OSError(28, "No space left on device")):
            self.turn(2)
        self.assertIn("No space left", " ".join(self.said))
        self.turn(2)
        self.assertEqual(self.sheets(), ["2026-03-03-2200"])


class Units(Night):
    def test_the_sites_word_goes_before_a_persons_and_a_persons_before_the_agents(self):
        self.begin()
        after = lambda minutes: START + timedelta(minutes=minutes)
        record = lambda name, result, minute, person=False: {
            "id": name, "attempt": name, "kind": "work", "result": result, "ended": after(minute), "answered": after(minute), "person": person,
            "by_person": False, "job": "x"}
        self.world.units = [record("u1", "delivered", 1), record("u2", "delivered", 2), record("u3", "cannot tell", 3),
                            record("u4", "delivered", 4, person=True), record("u5", "delivered", -1)]
        incidents.open_incident(self.root, "camera_moved", after(5), "x", last_good=after(1.5))
        io = self.world.io(START)
        io.receipts = lambda: {"u2": "rejected", "u3": "accepted"}
        ended = {f"u{n}": {"started": stamp(after(n - 1)), "ended": stamp(after(n))} for n in (1, 2, 6)}
        units = watch.units_since(self.root, START, after(9), io, ended)
        self.assertEqual([(one["attempt"], one["result"], bool(one["held"])) for one in units],
                         [("u1", "delivered", False), ("u2", "not delivered", False), ("u3", "delivered", False), ("u4", "delivered", False),
                          ("u6", None, True)])
        self.assertEqual([one["started"] for one in units[:3]], [START, after(1), None])

    def test_stations_own_records_and_the_sites_own_list_are_read_as_they_are_written(self):
        jobs = self.root / "jobs"
        jobs.mkdir()
        (jobs / "stack-all-cubes.json").write_bytes((HERE / "jobs" / "stack-all-cubes.json").read_bytes())
        for when in ("start", "end"):
            (self.root / f"{when}.jpg").write_bytes(b"\xff\xd8\xff\xe0 a picture")
        now = common.utcnow()
        pictures = [{"when": when, "view": "side", "path": str(self.root / f"{when}.jpg")} for when in ("start", "end")]
        watch.save(self.root, {"job": "stack-all-cubes", "attempt": "u1", "kind": "work", "source": "live", "ended": stamp(now),
                               "verdict": "delivered", "because": ["One tower."], "pictures": pictures, "checked_by": "test"})
        one, = watch.records(self.root, now - timedelta(hours=1))
        self.assertEqual({key: one[key] for key in ("attempt", "kind", "result", "person", "by_person", "job")},
                         {"attempt": "u1", "kind": "work", "result": "delivered", "person": False, "by_person": False, "job": "stack-all-cubes"})
        self.assertLess(abs((one["ended"] - now).total_seconds()), 2)
        with self.assertRaisesRegex(ValueError, "no job called"):
            watch.save(self.root, {"job": "unheard-of"})
        self.assertEqual(watch.receipts(self.root), {})
        (self.root / "orders.csv").write_text("day,order,status,attempt\n2026-12-24,A1,accepted,u1\n2026-12-24,A2,open,\n", encoding="utf-8")
        self.assertEqual(watch.receipts(self.root), {"u1": "accepted"})


class People(Night):
    def test_a_word_from_a_phone_takes_it_or_starts_the_proof_and_never_ends_it(self):
        self.begin()
        self.turn(1)
        name = self.report("camera_moved", part="side")
        steps = []
        for word in ("mine", "fixed", "cannot"):
            self.world.replies.append({"person": "sam", "incident": name, "word": word, "text": "", "at": stamp(self.now)})
            self.turn(0.5)
            steps.append(incidents.load(self.root, name)["step"])
        self.assertEqual(steps, ["someone has it", "checking", "checking"])
        # An answer to something long gone, and a word that nobody knows.
        for word, name_ in (("mine", "20260101-0000-jam"), ("release", name)):
            watch.take_answer(self.root, {"person": "sam", "incident": name_, "word": word, "text": ""}, self.now, self.memory)
        self.assertEqual(incidents.load(self.root, name)["step"], "checking")

    def test_an_answer_proves_that_somebody_can_be_reached(self):
        self.begin()
        self.turn(1)
        name = self.report("person_unreachable")
        incidents.add(self.root, name, "fixed", self.now, who="person", by="sam", what="turned the sound on")
        self.turn(1)
        self.assertIn("person answered", incidents.load(self.root, name)["missing"])
        self.world.replies.append({"person": "sam", "incident": "drill", "word": "mine", "text": "", "at": stamp(self.now)})
        self.turn(1)
        self.assertNotIn("person answered", incidents.load(self.root, name)["missing"])

    def test_a_planned_stop_mutes_everything_but_danger(self):
        self.begin(site=dict(practice.SITE, breaks="22:00-22:12"))
        self.turn(1)
        self.report("camera_moved", part="side")
        self.turn(5)
        self.assertEqual(self.told(), [])
        self.report("smoke_or_fire")
        self.turn(1)
        self.assertEqual((self.sam_heard_of("smoke_or_fire"), self.sam_heard_of("camera_moved")), (True, False))
        self.turn(9)
        self.assertTrue(self.sam_heard_of("camera_moved"))                          # it is said once the stop is over

    def test_a_wrong_count_is_told_in_the_same_night(self):
        """The robot's software says that it packed the wrong number. That unit is on its way to somebody."""
        for internet in (True, False):
            with self.subTest("the internet is " + ("there" if internet else "back after five minutes")):
                self.setUp()
                self.begin()
                self.turn(1)
                self.world.net = internet
                self.world.write({"at": stamp(self.now), "event": "problem", "kind": "wrong_count", "text": "Three are in a bag for two."})
                self.turn(5)
                self.world.net = True
                self.turn(10)
                self.assertIn("wrong_count", self.open())
                self.assertNotEqual([one for one in self.told() if one != "station"], [])

    def test_the_same_thing_happening_again_later_is_told_again(self):
        """The robot's software says "jam" when it jams, and nothing ever says that a jam is over but a person."""
        self.begin()
        for number, minutes in ((1, 20), (2, 7), (3, 1)):
            self.world.write({"at": stamp(self.now), "event": "problem", "kind": "jam", "text": "A box is stuck."})
            self.turn(3)
            self.assertIn("jam", self.open(), f"jam number {number}")
            name = next(one["id"] for one in incidents.every(self.root, still_open=True) if one["kind"] == "jam")
            incidents.add(self.root, name, "false alarm", self.now, who="person", by="sam", person="sam", why="cleared at once")
            self.turn(minutes)


class Agent(Night):
    MOVED = {"cameras": {"side": "fixed"}, "agent": {"agent": "claude", "a_day": 2}}

    def test_a_message_waits_a_minute_for_the_agent_and_danger_never_does(self):
        self.begin(**self.MOVED)
        never = {"later": lambda *_: True, "done": lambda: []}                       # an agent that does not come back
        self.turn(1, **never)
        self.world.cameras["side"]["state"] = "moved"
        for _ in range(12):
            if "camera_moved" not in self.open():
                self.turn(0.5, **never)
        self.report()
        self.turn(0.5, **never)
        self.assertEqual((self.sam_heard_of("someone_hurt"), self.sam_heard_of("camera_moved")), (True, False))
        self.turn(1.5, **never)
        self.assertTrue(self.sam_heard_of("camera_moved"))

    def test_the_agent_is_started_only_so_often_in_a_day(self):
        self.begin(**self.MOVED)
        self.turn(1)
        asked = []
        real = self.world.io(self.now).later
        def later(key, work_, *args):
            asked.append(key)
            return real(key, work_, *args)
        for number, name in enumerate(("top", "wrist", "left", "right")):
            self.world.cameras[name] = {"mount": "arm", "state": "missing", "approved": None}
            self.turn(4, later=later)
        self.assertEqual(len([key for key in asked if key.startswith("look ")]), 2)
        self.assertEqual(len(self.open()), 4)                                       # the rules go on without it

    def test_an_agent_that_does_not_answer_is_said_and_the_rules_carry_on(self):
        self.begin(**self.MOVED)
        self.world.agent_well = False
        self.world.cameras["side"]["state"] = "moved"
        self.turn(12)
        self.assertEqual(self.open(), ["agent_cannot_run", "camera_moved"])
        self.assertIn("sam", self.told())
        self.assertIn("It is not signed in.", " ".join(self.said))


if __name__ == "__main__":
    unittest.main()
