"""Whole nights with a pretend cell and the real watch, and everything that may go wrong around it at 3 AM.

    python3 -m unittest test_watch                            a handful of the nights in scenarios/, and everything below
    FULLSHIFT_ALL_NIGHTS=1 python3 -m unittest test_watch     every one of them: more than a minute of processor time
"""
import json
import multiprocessing
import os
import shutil
import tempfile
import threading
import time
import unittest
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import actions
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

    def test_the_website_hears_of_trouble_that_a_full_disk_did_not_let_be_written(self):
        self.begin()
        self.report()
        heard = []
        real, written = common.write, self.root / "watch" / "now.json"
        def full(path, *more, **how):
            if Path(path) == written:
                raise OSError(28, "No space left on device")
            return real(path, *more, **how)
        with mock.patch.object(common, "write", full):
            self.turn(1, share=lambda root, now, found: heard.append(found))
        self.assertFalse(written.exists())
        self.assertEqual([one["kind"] for one in heard[-1]["incidents"]], ["someone_hurt"])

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

    def test_unreadable_hold_still_allows_a_different_danger_to_be_reported(self):
        self.begin()
        self.turn(2)
        unreadable = self.root / "incidents" / self.report("camera_moved") / "events.jsonl"
        self.report("someone_hurt")
        called, inspect = [], os.stat
        tell = self.world.io(self.now).tell

        def broken(item, *args, **kwargs):
            if not isinstance(item, int) and Path(item) == unreadable:
                raise PermissionError("unreadable history")
            return inspect(item, *args, **kwargs)

        with mock.patch.object(os, "stat", side_effect=broken):
            self.turn(1, tell=lambda root, one, *rest: called.append(one["kind"]) or tell(root, one, *rest))
        self.assertIn("someone_hurt", called)
        self.assertTrue(any("unreadable history" in line for line in self.said), self.said)

    def test_a_failed_incident_listing_still_allows_a_buffered_danger_call(self):
        self.begin()
        self.turn(2)
        self.world.quiet = True
        base = self.root / "incidents"
        scan = os.scandir

        def broken(folder):
            if not isinstance(folder, int) and Path(folder) == base:
                raise PermissionError("cannot list incidents")
            return scan(folder)

        self.addCleanup(incidents.catch_up)
        with incidents.watching(self.root), mock.patch.object(os, "scandir", side_effect=broken), \
                mock.patch.object(common, "append", side_effect=OSError(28, "full")):
            name = self.report("someone_hurt")
            now = self.turn(.5)
            self.assertTrue(self.sam_heard_of("someone_hurt"))
            self.assertIn(name, [one["id"] for one in now["incidents"]])
            self.assertTrue(any("cannot list incidents" in line for line in now["problems"]))
        self.turn(.5)
        self.assertTrue(incidents.load(self.root, name)["told"])
        self.assertFalse(incidents._unwritten)

    def test_real_cameras_are_looked_at_side_by_side(self):
        together = threading.Barrier(3, timeout=20)          # opens only when all three are being looked at at once

        def look(root, camera, now, robot=None):
            together.wait()
            if camera["id"] == "b":
                raise ValueError("no picture")
            return {"camera": camera["id"]}
        got = watch.look_at(self.root, [{"id": name} for name in "abc"], START, None, SimpleNamespace(beside=True, look=look))
        self.assertEqual([(camera["id"], bool(seen), problem) for camera, seen, problem in got], [("a", True, None), ("b", False, "no picture"), ("c", True, None)])

    def test_only_a_running_watch_can_promise_an_in_memory_incident(self):
        self.begin()
        self.turn(1)
        with mock.patch.object(common, "append", side_effect=OSError(28, "full")):
            for other in (self.root, self.root / "other"):
                with self.assertRaises(OSError):
                    incidents.open_incident(other, "jam", self.now, "Cannot be saved.")
            with incidents.watching(self.root):
                with self.assertRaises(OSError):
                    incidents.open_incident(self.root / "other", "jam", self.now, "Different folder.")
                name = incidents.open_incident(self.root, "jam", self.now, "This one waits for space.")
                self.assertEqual(incidents.load(self.root, name)["kind"], "jam")
            with self.assertRaises(OSError):
                incidents.open_incident(self.root, "jam", self.now, "No watch is running now.")
        self.turn(1)
        self.assertFalse(incidents._unwritten)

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

    def test_work_is_held_after_the_clock_is_set_back_too(self):
        """The camera moved while this computer's clock was an hour ahead. The clock was put right and the camera is still moved."""
        self.begin(site={"hours": "always", "visits": "always"})
        self.turn(3)
        self.world.cameras["side"]["state"] = "moved"
        self.turn(6)
        self.assertEqual(self.open(), ["camera_moved"])
        self.now -= timedelta(hours=1)
        self.world.quiet = True
        self.turn(2)
        self.assertTrue(incidents.is_held(incidents.held(self.root), self.now + timedelta(minutes=5)))
        one, = incidents.every(self.root)
        self.assertEqual(len([line for line in one["events"] if "clock was set back" in str(line.get("seen"))]), 1)      # said once
        incidents.add(self.root, one["id"], "fixed", self.now, who="person", person="sam", what="Put back.")
        for check in incidents.load(self.root, one["id"])["missing"]:
            incidents.add(self.root, one["id"], "check", self.now, who="person", check=check, passed=True)
        incidents.add(self.root, one["id"], "released", self.now, who="person", person="sam")
        held = incidents.held(self.root)
        self.assertTrue(incidents.is_held(held, START + timedelta(minutes=8)))      # made with the camera out of place, by the clock that was ahead
        self.assertFalse(incidents.is_held(held, START + timedelta(minutes=12)))

    def test_a_stop_inside_a_jam_still_holds_after_the_clock_is_set_back(self):
        self.begin(site={"hours": "always", "visits": "always"}, units=0)
        name = incidents.open_incident(self.root, "jam", START, "Stuck.")
        incidents.add(self.root, name, "seen again", START, kind="robot_stopped", part="outbox/robot", seen="A protective stop.")
        earlier = START - timedelta(hours=2)
        watch._doubt_from(self.root, earlier, START)
        self.assertTrue(incidents.is_held(incidents.held(self.root), earlier + timedelta(hours=1)))
        watch._doubt_from(self.root, earlier - timedelta(days=400), START)
        self.assertEqual(incidents.load(self.root, name)["ahead"], stamp(START))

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

    def test_units_that_are_written_down_after_the_sheet_are_on_the_next_one(self):
        self.begin(robot=False, units=0, site={"hours": "22:00-22:30"})
        self.turn(36)
        self.assertEqual(self.sheets(), ["2026-03-03-2200"])
        for number in range(20):
            common.append(self.root / "outbox" / "cell.jsonl",
                          {"at": stamp(START + timedelta(minutes=number)), "event": "end", "attempt": f"u{number}"})
        self.turn(8)
        folder = self.root / "shifts" / "2026-03-03-2200"
        self.assertEqual([common.read(folder / f"sheet-{number}.json")["facts"]["units"]["not settled"] for number in (1, 2)], [0, 20])
        self.assertFalse((folder / "sheet-3.json").exists())

    def test_a_sheet_that_could_not_be_written_is_tried_again(self):
        self.begin(site={"hours": "22:00-22:10"})
        self.turn(14.5)
        with mock.patch("rounds.sheet", side_effect=OSError(28, "No space left on device")):
            self.turn(2)
        self.assertIn("No space left", " ".join(self.said))
        self.turn(2)
        self.assertEqual(self.sheets(), ["2026-03-03-2200"])


    def test_what_a_person_settles_after_the_shift_corrects_its_sheet(self):
        self.begin(site={"hours": "22:00-22:10"})
        unit = {"id": "u1", "attempt": "u1", "kind": "work", "result": "cannot tell", "ended": START + timedelta(minutes=5),
                "answered": START + timedelta(minutes=5), "person": False, "by_person": False, "job": "x"}
        self.world.robot, self.world.units = None, [unit]
        self.turn(17)
        counts = lambda: [common.read(path)["facts"]["units"]["not settled"] for path in sorted((self.root / "shifts").glob("*/sheet-*.json"))]
        self.assertEqual(counts(), [1])
        self.turn(65)
        self.assertEqual(len(counts()), 1)                                          # nothing new, no new sheet
        unit.update(result="delivered", person=True)
        self.turn(61)
        self.assertEqual(counts(), [1, 0])
        self.assertEqual(self.memory["rounds"]["sheet"], "shifts/2026-03-03-2200/sheet-2.json")
        self.now = START + timedelta(days=2, minutes=1)
        self.turn(1)
        self.assertNotIn(stamp(START), [one["shift"] for one in self.memory["rounds"]["owed"]])      # the log of its attempts is no longer read


class Units(Night):
    def test_help_that_began_before_the_shift_is_help_in_it(self):
        start = common.moment("2026-12-24T06:00:00+00:00")
        for writer, first, last in (("outbox/robot", -1, 2), ("outbox/old", -300, -200)):
            for on, minute in ((True, first), (False, last)):
                at = start + timedelta(minutes=minute)
                common.append(self.root / "watch" / "log" / f"{at.date()}.jsonl",
                              {"at": common.stamp(at), "event": "help", "on": on, "by": writer, **({"where": "remote"} if on else {})})
        unit = {"kind": "work", "result": "delivered", "started": start + timedelta(minutes=1), "ended": start + timedelta(minutes=3), "by_person": False, "held": False}
        with mock.patch("watch.units_since", return_value=[unit]):
            facts = watch.facts_of(self.root, start + timedelta(minutes=10), {"start": start, "end": start + timedelta(hours=8)}, {}, {}, None, None)
        self.assertEqual((facts["units"]["good with remote help"], facts["units"]["good alone"], facts["stepped in"]["seconds"]["from afar"]), (1, 0, 120))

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

    def test_a_unit_that_the_site_and_station_disagree_about_is_not_settled(self):
        self.begin()
        self.world.units = [{"id": name, "attempt": name, "kind": "work", "result": result, "ended": START + timedelta(minutes=1), "person": False,
                             "answered": START + timedelta(minutes=1), "by_person": False, "job": "x"}
                            for name, result in (("yes", "delivered"), ("no", "not delivered"), ("fine", "delivered"), ("asked", "cannot tell"))]
        io = self.world.io(START)
        io.receipts = lambda: {"yes": "rejected", "no": "accepted", "fine": "accepted", "asked": "rejected"}
        units = watch.units_since(self.root, START, START + timedelta(minutes=9), io, {})
        self.assertEqual({one["attempt"]: one["disputed"] for one in units}, {"yes": True, "no": True, "fine": False, "asked": False})
        facts = watch.facts_of(self.root, START + timedelta(hours=8), {"start": START, "end": START + timedelta(hours=8)}, {}, {}, io, {})
        self.assertEqual([facts["units"][key] for key in ("good alone", "not good", "not settled")], [1, 1, 2])
        self.assertEqual(facts["held"], 0)

    def test_a_bad_case_that_came_out_as_delivered_holds_the_work_since_the_last_one_that_was_caught(self):
        unit = lambda name, kind, result, minute: {"id": name, "attempt": name, "kind": kind, "result": result, "ended": START + timedelta(minutes=minute),
                                                   "answered": START + timedelta(minutes=minute), "person": False, "by_person": False, "job": "x"}
        self.begin(robot=False, units=0)
        self.world.units = [unit("t1", "test", "not delivered", 1), unit("u1", "work", "delivered", 2)]
        self.turn(5)
        self.assertEqual(self.open(), [])
        self.world.units.append(unit("t2", "test", "delivered", 5))
        self.turn(5)
        one, = incidents.every(self.root)
        self.assertEqual((one["kind"], one["last_good"]), ("agent_wrong", stamp(START + timedelta(minutes=1))))
        self.assertTrue(incidents.is_held(incidents.held(self.root), START + timedelta(minutes=2)))
        self.assertTrue(incidents.every(self.root, still_open=True))
        self.world.units.append(unit("t3", "test", "not delivered", 11))
        self.turn(5)
        self.assertEqual(len(incidents.every(self.root)), 1)
        self.setUp()
        self.begin(robot=False, units=0)                                            # caught the night before, and missed at the end of this one
        self.world.units = [unit("t1", "test", "not delivered", -400), unit("u1", "work", "delivered", -300), unit("t2", "test", "delivered", 1)]
        self.turn(3)
        self.assertEqual(incidents.every(self.root)[0]["last_good"], stamp(START - timedelta(minutes=400)))
        self.setUp()
        self.begin(robot=False, units=0)                                            # on the first day, before any work, it is only a step not done yet
        self.world.units = [unit("t1", "test", "delivered", 1)]
        self.turn(5)
        self.assertEqual(incidents.every(self.root), [])

    def test_an_answer_is_as_old_as_its_pictures(self):
        folder = self.root / "records" / "20260304T000000Z-u1"
        picture = {"when": "end", "view": "side", "file": "a.jpg", "sha256": "x", "file_time_utc": "2026-03-04T00:00:05+00:00"}
        common.write(folder / "record.json", {"id": folder.name, "recorded_utc": "2026-03-04T03:00:00.000+00:00", "job": {"id": "x"}, "attempt": "u1", "kind": "work",
                                              "ended": "2026-03-04T00:00:00+00:00", "verdict": "delivered", "facts": {}, "source": "live, by the watch",
                                              "pictures": [picture]})
        one, = watch.records(self.root, moment("2026-03-04T00:00:00+00:00") - timedelta(minutes=1))
        self.assertEqual(stamp(one["answered"]), picture["file_time_utc"])

    def test_a_restored_site_list_with_the_same_timestamp_changes_the_page(self):
        self.begin()
        (self.root / "records").mkdir()
        made = []
        path = self.root / "orders.csv"
        path.write_text("day,order,status,attempt\n2026-03-03,first,accepted,u1\n")
        before = path.stat()
        for word, count in (("accepted", 1), ("rejected", 2), ("rejected", 2), ("accepted", 3)):
            path.write_text(f"day,order,status,attempt\n2026-03-03,first,{word},u1\n")
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
            self.turn(2, page=lambda root: made.append(self.now))
            self.assertEqual(len(made), count)
        path.unlink()
        self.turn(2, page=lambda root: made.append(self.now))
        self.assertEqual(len(made), 4)

    def test_the_page_is_made_beside_the_turns_and_only_when_something_on_it_changed(self):
        self.begin()
        made, broken = [], []

        def page(root):
            made.append(self.now)
            if broken:
                raise OSError(broken.pop())
        self.turn(2, page=page)
        self.assertEqual(made, [])                                                  # nothing is counted here yet
        (self.root / "records").mkdir()
        self.turn(2, page=page)
        self.assertEqual(len(made), 1)
        (self.root / "orders.csv").write_text("day,order,status,attempt\n", encoding="utf-8")
        self.turn(2, page=page)
        self.assertEqual(len(made), 2)                                              # the site's own list is a new one
        made.clear()
        name = self.report("camera_moved", part="side")                              # other work is held than before
        broken.append("No space left on device")
        self.turn(2, page=page)
        self.assertEqual(len(made), 2)                                              # the first try failed and was made up for
        self.assertIn("No space left", " ".join(self.said))
        incidents.add(self.root, name, "false alarm", self.now, who="person", person="sam", why="It had not.")
        self.turn(2, page=page)
        self.assertEqual(len(made), 3)
        for left, count in (("making", 4), ("owed", 5)):                            # the program ended while it was being made; an answer was saved
            self.memory["page"][left] = True
            self.turn(2, page=page)
            self.assertEqual(len(made), count)

    def test_units_are_checked_saved_counted_and_shown_without_anybody(self):
        """The whole way: the robot's line, two pictures, the agent's answer, the record, the count and the page."""
        self.begin(agent={"agent": "claude", "checks_units": True}, units=0)
        (self.root / "jobs").mkdir()
        (self.root / "jobs" / "stack-all-cubes.json").write_bytes((HERE / "jobs" / "stack-all-cubes.json").read_bytes())

        def stills(root, listed, name, when):
            path = self.root / f"{name}-{when}.jpg"
            path.write_bytes(b"\xff\xd8\xff\xe0 " + path.name.encode())
            return [{"camera": "side", "view": "side", "path": str(path), "taken": stamp(self.now)}]
        judge = lambda job, pictures, chosen: {"verdict": "delivered", "because": [f"{len(pictures)} pictures."], "facts": {}, "ask": None}
        beside = dict(ready=lambda root: {"id": "stack-all-cubes"}, stills=stills, judge=judge, save=watch.save, page=watch.page,
                      records=lambda since: watch.records(self.root, START))
        self.turn(1, **beside)
        for number in range(3):
            for event in ("start", "end"):
                self.world.write({"at": stamp(self.now - timedelta(seconds=4)), "event": event, "attempt": f"u{number}"})
                self.turn(1.5, **beside)
        self.assertEqual(self.said, [])
        saved, _, state = watch.older(self.root).standing()
        self.assertEqual((len(saved), {came for came, _ in state.values()}), (3, {"delivered"}))
        self.world.write({"at": stamp(self.now - timedelta(seconds=90)), "event": "end", "attempt": "late"})       # too late for a picture
        over = {"start": START, "end": self.now}
        watch.nobody_looked(self.root, self.now + timedelta(hours=2), over, SimpleNamespace(**dict(vars(self.world.io(self.now)), **beside, later=lambda _, do: do())),
                            self.memory, {"late": {"started": None, "ended": stamp(self.now - timedelta(seconds=90))}})
        saved, _, state = watch.older(self.root).standing()
        self.assertEqual(sorted(came for came, _ in state.values()), ["cannot tell"] + ["delivered"] * 3)
        self.assertIn("2 pictures.", (self.root / "index.html").read_text(encoding="utf-8"))

    def test_what_the_site_or_a_scale_settled_is_not_written_down_as_seen_by_nobody(self):
        (self.root / "jobs").mkdir()
        (self.root / "jobs" / "stack-all-cubes.json").write_bytes((HERE / "jobs" / "stack-all-cubes.json").read_bytes())
        self.begin(agent={"agent": "claude", "checks_units": True}, units=0)
        ended = {name: {"started": None, "ended": stamp(START + timedelta(minutes=minute)), "order": name.upper()}
                 for minute, name in ((10, "accepted"), (20, "scale"), (30, "open"))}
        watch.save(self.root, {"job": "stack-all-cubes", "attempt": "scale", "kind": "work", "source": "live", "ended": "unknown", "verdict": "delivered",
                               "because": ["It weighs 1.2 kg."], "settled_by": "scale", "reading": "1.2 kg at 02:20"})
        (self.root / "orders.csv").write_text(f"day,order,status,attempt\n{START:%Y-%m-%d},ACCEPTED,accepted,accepted\n", encoding="utf-8")
        io = self.world.io(self.now)
        vars(io).update(records=lambda since: watch.records(self.root, since), receipts=lambda: watch.receipts(self.root), save=watch.save, later=lambda _, do: do())
        shift, judging = {"start": START, "end": START + timedelta(hours=2)}, {"job": {"id": "stack-all-cubes"}, "open": {"open": {}}}
        look = lambda **more: watch.nobody_looked(self.root, START + timedelta(hours=4), shift, io, {"judging": {**judging, **more}}, ended)
        look()                                               # the pictures of one still wait for the agent
        for number, (minute, job) in enumerate(((25, "boxes"), (40, "stack-all-cubes"))):   # and here it was made for another job
            name = f"station-20260303T0{number}0000Z"
            common.write(self.root / "records" / name / "station.json", {"id": name, "recorded_utc": stamp(START + timedelta(minutes=minute)), "job": {"id": job}})
        with self.assertRaisesRegex(ValueError, "boxes"):
            look(open={})                                    # whose card is gone
        common.write(self.root / "jobs" / "boxes.json", {"title": "Boxes"})
        look(open={})
        self.assertEqual([one["job"]["id"] for one in watch.older(self.root).everything()[0] if one["attempt"] == "open"], ["boxes"])
        for path in [*(self.root / "records").glob("*-open"), *(self.root / "records").glob("station-*")]:
            shutil.rmtree(path)
        self.assertEqual({one["attempt"] for one in watch.older(self.root).everything()[0]}, {"accepted", "scale"})
        look(open={})
        saved, counted, state = watch.older(self.root).standing()
        self.assertEqual({one["attempt"]: (state[one["id"]][0], one["facts"].get("order")) for one in saved if one["id"] in counted},
                         {"accepted": ("delivered", "ACCEPTED"), "scale": ("delivered", None), "open": ("cannot tell", "OPEN")})
        watch.save(self.root, {"job": "stack-all-cubes", "attempt": "scale", "source": "live", "ended": ended["scale"]["ended"], "verdict": "cannot tell",
                               "because": ["Nobody looked."], "checked_by": "nobody", "unless_answered": True})
        self.assertEqual(len(watch.older(self.root).everything()[0]), 3)                    # said by somebody in the meantime
        for path in (self.root / "records").glob("*-scale"):                                # but the same name from long ago is another unit
            common.write(path / "record.json", dict(common.read(path / "record.json"), recorded_utc=stamp(START - timedelta(days=60)), ended=stamp(START - timedelta(days=60))))
        watch.save(self.root, {"job": "stack-all-cubes", "attempt": "scale", "source": "live", "ended": stamp(common.utcnow() - timedelta(minutes=5)), "verdict": "cannot tell",
                               "because": ["Nobody looked."], "checked_by": "nobody", "unless_answered": True, "same_attempt": True})
        self.assertEqual(len(watch.older(self.root).everything()[0]), 4)

    def test_a_unit_that_nobody_looked_at_is_in_the_count_and_not_only_on_the_shift_sheet(self):
        shift = {"start": START, "end": START + timedelta(hours=2)}
        ended = {f"u{number}": {"started": stamp(START + timedelta(minutes=minute - 1)), "ended": stamp(START + timedelta(minutes=minute))}
                 for number, minute in enumerate((10, 20, 30, 150))}                       # the last one belongs to the next shift
        for checks, job, left in ((True, {"id": "cups"}, ["u1", "u2"]), (False, {"id": "cups"}, []), (True, None, [])):
            with self.subTest(checks=checks, job=job):
                self.setUp()
                self.begin(agent={"agent": "claude", "checks_units": checks}, units=0)
                io, saved, beside = self.world.io(self.now), [], []
                known = {"id": "r0", "attempt": "u0", "kind": "work", "result": "delivered", "ended": START + timedelta(minutes=10), "answered": None, "person": False}
                def save(root, one):
                    if one["attempt"] == "u1":
                        saved.append(one)
                        raise ValueError("That name was used before.")
                    saved.append(one)
                vars(io).update(records=lambda since_: [known], save=save, later=lambda key, do: beside.append(do))
                watch.nobody_looked(self.root, START + timedelta(hours=4), shift, io, {"judging": {"job": job}}, ended)
                if left:
                    with self.assertRaisesRegex(ValueError, "used before"):
                        beside[0]()
                self.assertEqual([one["attempt"] for one in saved], left)
                self.assertEqual({one["verdict"] for one in saved}, {"cannot tell"} if left else set())

    def test_saving_an_answer_leaves_the_page_for_later(self):
        jobs = self.root / "jobs"
        jobs.mkdir()
        (jobs / "stack-all-cubes.json").write_bytes((HERE / "jobs" / "stack-all-cubes.json").read_bytes())
        watch.save(self.root, {"job": "stack-all-cubes", "attempt": "u1", "verdict": "cannot tell", "ask": "Is it there?", "because": ["No picture."]})
        self.assertFalse((self.root / "index.html").exists())
        watch.page(self.root)
        self.assertIn("Is it there?", (self.root / "index.html").read_text(encoding="utf-8"))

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
            watch.save(self.root, {"job": "unheard-of", "attempt": "u2"})
        self.assertEqual(watch.receipts(self.root), {})
        (self.root / "orders.csv").write_text("day,order,status,attempt\n2026-12-24,A1,accepted,u1\n2026-12-24,A2,open,\n", encoding="utf-8")
        self.assertEqual(watch.receipts(self.root), {"u1": "accepted"})
        self.assertEqual(incidents.site_word(watch.receipts(self.root), "u2", "A2"), None)
        (self.root / "orders.csv").write_text("day,order,status,attempt\n2026-12-24,A1,accepted,u1\n2026-12", encoding="utf-8")
        self.assertEqual(incidents.site_word(watch.receipts(self.root), "u1", "A1"), "unclear")         # cut short: it may have said something else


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

    def test_somebody_who_says_fixed_too_early_does_not_silence_the_night(self):
        for robot, kind in (("fault:protective_stop", "robot_stopped"), ("silent", "robot_silent")):
            with self.subTest(kind):
                self.setUp()
                self.begin()
                self.turn(10)
                self.world.happen({"robot": robot}, self.now, None)
                self.turn(15)
                self.assertEqual(self.open(), [kind])
                self.world.person("sam", "fixed: pressed something", self.now)
                self.told()
                self.turn(1)
                self.assertEqual(self.told(), [])            # it has two minutes to be true
                self.turn(5)
                self.assertNotEqual(self.told(), [])
                one, = incidents.every(self.root, still_open=True)
                self.assertEqual((one["fixed"], one["failed_fixes"]), (None, 1))

    def test_a_camera_computer_whose_clock_is_behind_is_said_and_holds_no_work(self):
        self.begin()
        look = self.world.look
        def late(*given, **more):
            return dict(look(*given, **more), **self.behind)
        for self.behind, opened in (({"behind": 180}, ["clock_wrong"]), ({}, [])):
            self.turn(12, look=late)
            self.assertEqual([one["kind"] for one in incidents.every(self.root, still_open=True) if one["step"] != "checking"], opened)
        one, = incidents.every(self.root)
        self.assertEqual((one["part"], incidents.held(self.root)), ("side", []))
        self.assertIn("3 min old", one["seen"])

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

    def heard(self, *names):
        """What the last messages were, as (person, kind), and then none are left."""
        out, self.world.sent = [(one["person"], one["kind"]) for one in self.world.sent if one["person"] in names], []
        return out

    def test_a_wrong_count_that_nobody_answers_goes_on_to_the_next_person(self):
        self.begin()
        self.turn(1)
        self.report("wrong_count")
        self.turn(13)
        self.assertEqual(self.heard("sam", "lee"), [("sam", "first"), ("sam", "louder"), ("lee", "backup")])

    def test_a_fix_that_did_not_hold_is_told_to_whoever_claimed_it(self):
        self.begin()
        self.turn(1)
        self.world.cameras["side"]["state"] = "moved"
        self.turn(8)
        self.heard()
        name = incidents.every(self.root, still_open=True)[0]["id"]
        actions.do(self.root, "answer", {"word": "fixed", "by": "Sam Rivera", "says": "pushed it back"}, self.now)
        self.turn(5)
        self.assertEqual(self.heard("sam", "lee"), [("sam", "not fixed")])
        self.assertEqual(incidents.load(self.root, name)["failed_fixes"], 1)

    def test_work_that_waits_for_one_word_is_not_left_waiting_in_silence(self):
        self.begin()
        self.turn(1)
        self.world.cameras["side"]["state"] = "moved"
        self.turn(4)
        name = incidents.every(self.root, still_open=True)[0]["id"]
        self.world.replies.append({"person": "sam", "incident": name, "word": "mine", "text": "", "at": stamp(self.now)})
        self.turn(2)
        self.heard()
        self.world.cameras["side"]["state"] = "fine"
        self.world.replies.append({"person": "sam", "incident": name, "word": "fixed", "text": "", "at": stamp(self.now)})
        self.turn(15)
        self.assertEqual(incidents.load(self.root, name)["step"], "waiting for release")
        self.assertEqual(self.heard("sam", "lee"), [("sam", "waits")])

    def test_a_proof_that_waits_for_somebody_to_look_at_a_unit_is_said_to_somebody(self):
        one = {"kind": "camera_moved", "step": "checking", "level": "now", "owner": None, "claimed": None, "missing": ["next unit good"],
               "fixed": {"at": stamp(START)}, "part": None, "reason": None, "access": None, "failed_fixes": 0}
        after = lambda minutes: stamp(START + timedelta(minutes=minutes))
        waits = lambda unlooked, later: watch.for_people(one, {}, {}, START + timedelta(minutes=later), unlooked)["waits"]
        self.assertIsNone(waits([], 30))                                                    # no unit has been finished yet
        self.assertIsNone(waits([after(5)], 12))                                            # the agent may still be at it
        self.assertEqual(waits([after(5)], 16), one["fixed"]["at"])
        self.assertIsNone(waits([after(-5)], 16))                                           # made before it was put right: that one proves nothing

    def test_one_moved_camera_and_one_that_sees_things_elsewhere_point_at_the_bench(self):
        say = lambda name, on, **numbers: dict(watch.sign("camera_moved", START, f"{name}.", on, part=name), numbers=numbers)
        both = watch.or_the_bench([say("side", True), say("top", None, elsewhere=True)], ["side", "top"])
        self.assertIn("the top camera sees has shifted too, so it may be the bench", both[0]["seen"])
        for found in ([say("side", True), say("top", None)], [say("side", None), say("top", None, elsewhere=True)], [say("side", True), say("hand", None, elsewhere=True)]):
            self.assertEqual(watch.or_the_bench(found, ["side", "top"]), found)

    def test_after_somebody_says_that_danger_is_over_nobody_is_rung_until_it_is_seen_again(self):
        self.begin()
        self.turn(1)
        name = self.report("person_in_area")
        self.turn(1)
        self.world.replies.append({"person": "sam", "incident": name, "word": "fixed", "text": "They left.", "at": stamp(self.now)})
        self.turn(1)
        self.assertIn(("lee", "first"), self.heard("sam", "lee"))
        self.turn(60)
        self.assertEqual(self.heard("lee"), [])
        incidents.add(self.root, name, "seen again", self.now, kind="person_in_area", part=None, seen="Somebody is there.",
                      evidence=[], trouble=True)
        self.turn(1)
        self.assertIn(("lee", "first"), self.heard("lee"))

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
