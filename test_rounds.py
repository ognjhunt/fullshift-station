"""Shifts, breaks, the hourly look and the sheet at the end. Local times on purpose: a night shift is a thing of the wall clock."""
import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import common
import incidents
import rounds
import setups
import work
from common import stamp

NIGHTS = {"hours": "Mon-Fri 22:00-06:00"}


def at(day, hour, minute=0):
    """December 2026 on the wall here. The 21st is a Monday, Friday is Christmas Day."""
    return datetime(2026, 12, day, hour, minute).astimezone(timezone.utc)


class Folder(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.root = Path(place.name)


class Shifts(unittest.TestCase):
    def test_a_night_shift_is_before_then_on_then_off(self):
        said = [(rounds.shift_at(NIGHTS, now)["state"], rounds.shift_at(NIGHTS, now)["start"]) for now in
                (at(22, 21), at(22, 21, 15), at(22, 22), at(23, 5, 59), at(23, 6))]
        self.assertEqual(said, [("off", None), ("before", at(22, 22)), ("on", at(22, 22)), ("on", at(22, 22)), ("off", None)])
        self.assertEqual(rounds.shift_at(NIGHTS, at(23, 3))["end"], at(23, 6))
        self.assertEqual(rounds.shift_at(dict(NIGHTS, ready_min=120), at(22, 20))["state"], "before")

    def test_a_day_without_work_is_the_day_the_night_begins(self):
        site = dict(NIGHTS, closed=["2026-12-25"])
        self.assertEqual([rounds.shift_at(site, now)["state"] for now in (at(25, 5), at(25, 21, 30), at(25, 23), at(26, 3))], ["on", "off", "off", "off"])
        self.assertEqual(rounds.next_shift(site, at(25, 5)), at(28, 22))

    def test_a_station_that_nobody_gave_hours_is_always_on(self):
        for site in (None, {}, {"hours": None}, {"hours": "always"}):
            with self.subTest(site):
                self.assertEqual(rounds.shift_at(site, at(22, 3)), {"start": at(22, 0), "end": at(23, 0), "state": "on"})
                self.assertIsNone(rounds.next_shift(site, at(22, 3)))

    def test_the_next_shift_is_found_whatever_the_hours_look_like(self):
        for hours, now, start in (("Mon-Fri 22:00-06:00", at(23, 3), at(23, 22)), ("06:00-14:00, 14:00-22:00", at(22, 7), at(22, 14)),
                                  ("Mon-Fri 06:00-06:00", at(21, 3), at(21, 6)), ("Mon-Fri 06:00-06:00", at(26, 12), at(28, 6))):
            with self.subTest(hours, now=str(now)):
                self.assertEqual(rounds.next_shift({"hours": hours}, now), start)

    @unittest.skipUnless(hasattr(time, "tzset"), "this system cannot change its time zone for one test")
    def test_the_night_the_clocks_change_is_counted_as_long_as_it_was(self):
        before = os.environ.get("TZ")
        self.addCleanup(time.tzset)
        self.addCleanup(lambda: os.environ.pop("TZ") if before is None else os.environ.update(TZ=before))
        os.environ["TZ"] = "America/Denver"
        time.tzset()
        for month, day, hours in ((3, 7, 7), (10, 31, 9)):
            shift = rounds.shift_at({"hours": "22:00-06:00"}, datetime(2026, month, day, 23, 30).astimezone(timezone.utc))
            samples = [(shift["start"] + timedelta(seconds=60 * n), "running") for n in range(60 * hours)]
            facts = work.shift(shift["start"], shift["end"], shift["end"], samples, [], [], [])
            self.assertEqual((sum(facts["seconds"].values()), facts["seconds"]["working"]), (3600 * hours, 3600 * hours))


class Planned(Folder):
    def test_breaks_are_planned_every_night_and_cut_to_the_time_asked_about(self):
        site = {"breaks": "02:00-02:30, 05:50-06:10"}
        self.assertEqual(rounds.planned(self.root, site, at(22, 22), at(23, 6)), [(at(23, 2), at(23, 2, 30)), (at(23, 5, 50), at(23, 6))])
        self.assertEqual(rounds.planned(self.root, site, at(23, 2, 10), at(23, 2, 20)), [(at(23, 2, 10), at(23, 2, 20))])
        self.assertEqual(rounds.planned(self.root, None, at(22, 22), at(23, 6)), [])

    def test_a_stop_that_was_written_down_afterwards_was_not_planned(self):
        for written, counts in ((at(22, 20), True), (at(23, 1, 5), True), (at(23, 1, 6), False), (at(23, 7), False)):
            with self.subTest(str(written)):
                common.append(self.root / "watch" / "planned.jsonl",
                              {"at": stamp(written), "from": stamp(at(23, 1)), "until": stamp(at(23, 2)), "why": "x", "by": "sam"})
                self.assertEqual(rounds.planned(self.root, {}, at(22, 22), at(23, 6)), [(at(23, 1), at(23, 2))] * counts)
                (self.root / "watch" / "planned.jsonl").unlink()

    def test_nobody_can_plan_a_stop_that_is_over_or_never_ends(self):
        rounds.plan_stop(self.root, at(22, 23), at(22, 23, 30), at(23, 0), "clean", "sam")
        self.assertEqual(rounds.planned(self.root, {}, at(22, 22), at(23, 6)), [(at(22, 23, 30), at(23, 0))])
        for first, last in ((at(22, 22, 50), at(22, 23, 30)), (at(23, 2), at(23, 1)), (at(23, 1), at(23, 1)),
                            (at(23, 1), at(23, 1) + timedelta(days=15))):
            with self.subTest(str(first)), self.assertRaises(ValueError):
                rounds.plan_stop(self.root, at(22, 23), first, last, "x", "sam")


class Rounds(Folder):
    CAMERAS = [{"id": "side"}, {"id": "top"}]

    def look(self, minute, on=(), off=("camera_frozen", "camera_moved"), says=None):
        return {"at": stamp(at(22, 23, minute)), "on": list(on), "off": list(off), "says": says, "shift": None}

    def round(self, looks, robot, robot_there=True):
        out = rounds.look_round({"looks": looks, "robot": robot, "computer": []}, at(22, 23, 30), self.CAMERAS, robot_there)
        return {(one["item"], one["part"]): one["answer"] for one in out}

    def test_each_thing_has_passed_or_failed_or_could_not_be_checked(self):
        well = {"fresh": True, "state": "running"}
        said = self.round({"side": [self.look(29)], "top": [self.look(28), self.look(29, ["camera_moved"], says="It has moved.")]}, well)
        self.assertEqual(said, {("picture", "side"): "passed", ("place", "side"): "passed", ("picture", "top"): "passed",
                                ("place", "top"): "failed", ("robot", None): "passed"})
        said = self.round({"side": [self.look(15)], "top": [self.look(29, ["camera_dark"], (), "It is dark.")]}, dict(well, state="fault"))
        self.assertEqual(said, {("picture", "side"): "could not check", ("picture", "top"): "failed", ("place", "top"): "could not check",
                                ("robot", None): "failed"})

    def test_an_old_picture_has_not_passed(self):
        old = self.look(29, off=["camera_missing"], says="The newest picture is 13 h old.")
        said = self.round({"side": [old]}, {"fresh": True, "state": "idle"})
        self.assertEqual((said["picture", "side"], said["place", "side"]), ("could not check", "could not check"))

    def test_a_robot_that_nobody_reads_or_understands_has_not_passed(self):
        for robot, there, answer in (({}, False, "could not check"), ({"fresh": False}, True, "failed"),
                                     ({"fresh": True, "state": "unknown", "says": "It answered, but nothing says whether it works."}, True, "could not check")):
            with self.subTest(robot):
                self.assertEqual(self.round({}, robot, there)[("robot", None)], answer)

    def test_inaccessible_trouble_cannot_pass_the_check_or_publish_a_clean_sheet(self):
        now = at(22, 23)
        (self.root / "incidents" / "earlier" / "events.jsonl").mkdir(parents=True)
        items = rounds.before_shift(self.root, {"looks": {}, "robot": {}}, now, [], False, (rounds.PASSED, "ok"))
        old = next(item for item in items if item["item"] == "old trouble")
        self.assertNotEqual(old["answer"], rounds.PASSED)
        self.assertIn("cannot be read", old["says"])
        with self.assertRaises(OSError):
            rounds.sheet(self.root, rounds.shift_at(NIGHTS, now), now, {}, [], [])
        self.assertFalse(list(self.root.glob("shifts/*/sheet-*.json")))

    def test_before_the_shift_old_trouble_and_somebody_to_call_are_looked_at_too(self):
        incidents.open_incident(self.root, "jam", at(22, 20), "A box is stuck.")
        nobody = (rounds.FAILED, "Nobody has answered a test alert.")
        items = rounds.before_shift(self.root, {"looks": {}, "robot": {}}, at(22, 21, 30), [], False, nobody)
        said = {one["item"]: one["answer"] for one in items}
        self.assertEqual((said["old trouble"], said["somebody to call"], said["tool check"]), ("failed", "failed", "could not check"))
        line = rounds.write(self.root, at(22, 21, 30), "before the shift", rounds.shift_at(NIGHTS, at(22, 21, 30)), items)
        self.assertEqual((line["answer"], line["shift"]), ("failed", stamp(at(22, 22))))
        self.assertIn("failed: old trouble. Something is stuck", rounds.says(line))

    def test_no_scheduled_stop_demonstration_and_a_failure_is_never_ignored(self):
        def before():
            items = rounds.before_shift(self.root, {"looks": {}, "robot": {}}, at(2, 22), [], False, (rounds.PASSED, "ok"))
            return {item["item"]: item["answer"] for item in items}
        self.assertNotIn("stop button", rounds.due(self.root, at(1, 22)))
        self.assertNotIn("stop button", before())
        rounds.by_hand(self.root, at(1, 22), "stop button", rounds.FAILED, "Ana Silva", "it ran on")
        checks = self.root / "watch/checks.jsonl"
        with checks.open("a") as log:
            log.write('[]\n{"round":"by hand","items":[null]}\n')
        self.assertEqual(before()["stop button"], rounds.FAILED)
        self.assertNotIn("stop button", rounds.due(self.root, at(31, 23)))
        rounds.by_hand(self.root, at(2, 20), "stop button", rounds.PASSED, "Ana Silva", "repaired")
        self.assertNotIn("stop button", before())

    def test_what_only_a_person_can_do_is_asked_for_again_in_its_own_time(self):
        self.assertIn("test call", rounds.due(self.root, at(1, 22)))
        for name in rounds.BY_HAND:
            rounds.by_hand(self.root, at(1, 22), name, rounds.PASSED, "sam")
        self.assertEqual(rounds.due(self.root, at(2, 9)), [])
        self.assertEqual(sorted(rounds.due(self.root, at(2, 11))), ["first unit watched", "tool check"])
        self.assertEqual(len(rounds.due(self.root, at(9, 11))), 5)
        self.assertEqual(sorted(rounds.due(self.root, at(31, 23))), sorted(rounds.BY_HAND))
        for name, answer in (("dance", rounds.PASSED), ("lenses", rounds.UNCHECKED)):
            with self.subTest(name), self.assertRaises(ValueError):
                rounds.by_hand(self.root, at(2, 9), name, answer, "sam")


    def test_a_test_alert_that_everybody_answered_is_not_asked_for_again(self):
        now = at(22, 12)
        book = {"people": [{"id": "ana", "drilled": stamp(now - timedelta(days=2))}, {"id": "tom", "drilled": stamp(now - timedelta(days=9))}]}
        common.write(self.root / "watch/people.json", book)
        self.assertNotIn("test call", rounds.due(self.root, now))
        self.assertIn("test call", rounds.due(self.root, now + timedelta(days=22)))        # the one who answered longest ago counts
        for broken in ({"people": [*book["people"], {"id": "new"}]}, {"people": []}, {"people": ["x"]}, []):
            common.write(self.root / "watch/people.json", broken)
            self.assertIn("test call", rounds.due(self.root, now), broken)
        rounds.by_hand(self.root, now, "test call", rounds.PASSED, "Ana Silva")
        self.assertNotIn("test call", rounds.due(self.root, now + timedelta(days=1)))


class Sheet(Folder):
    def setUp(self):
        super().setUp()
        self.shift = {"start": at(22, 22), "end": at(23, 6), "state": "over"}

    def sheet(self, now, good=5):
        units = [{"result": "delivered", "started": at(22, 23, n), "ended": at(22, 23, n + 1)} for n in range(good)]
        facts = work.shift(at(22, 22), at(23, 6), now, [], units, [], incidents.every(self.root))
        return rounds.sheet(self.root, self.shift, now, facts, setups.every(self.root), [])

    def test_a_sheet_is_never_rewritten_and_a_later_one_says_what_it_corrects(self):
        name = incidents.open_incident(self.root, "robot_stopped", at(23, 1), "It stopped.", part="arm")
        first, path = self.sheet(at(23, 6, 5))
        self.assertEqual((path.parent.name, path.name, first["corrects"]), ("2026-12-22-2200", "sheet-1.json", None))
        self.assertIn("still to be shown: robot answers", first["text"])
        kept = {one: one.read_bytes() for one in path.parent.iterdir()}
        self.assertEqual(self.sheet(at(23, 7))[1], path)                            # nothing new: no new sheet
        incidents.add(self.root, name, "false alarm", at(23, 8), who="person", by="sam", person="sam", why="a drill")
        second, path = self.sheet(at(23, 9))
        self.assertEqual((path.name, second["corrects"]), ("sheet-2.json", "sheet-1.json"))
        self.assertEqual({one: one.read_bytes() for one in kept}, kept)

    def test_a_sheet_that_somebody_moved_away_does_not_cost_another_one(self):
        _, first = self.sheet(at(23, 7))
        _, second = self.sheet(at(23, 8), good=6)
        before = second.read_bytes()
        first.unlink()
        _, third = self.sheet(at(23, 9), good=7)
        self.assertEqual((second.read_bytes() == before, json.loads(third.read_text(encoding="utf-8"))["facts"]["good"]), (True, 7))

    def test_it_names_the_setup_the_shift_began_with_and_every_change(self):
        for now, version in ((at(21, 9), "v1"), (at(23, 1), "v2"), (at(23, 9), "v3")):
            setups.change(self.root, now, {"policy": version}, "sam")
        data, _ = self.sheet(at(23, 10))
        self.assertEqual((data["setups"], [one["id"] for one in data["changed"]]), (["s1", "s2"], ["s2"]))
        self.assertIn("policy: v1 -> v2", data["text"])

    def test_one_cause_is_one_line_and_old_trouble_that_is_still_open_is_there(self):
        for kind, now in (("camera_moved", at(20, 9)), ("camera_missing", at(23, 1)), ("jam", at(23, 7))):
            incidents.open_incident(self.root, kind, now, "x")
        cut = incidents.open_incident(self.root, "power_cut", at(23, 1, 4), "x")
        incidents.join(self.root, next(one["id"] for one in incidents.every(self.root) if one["kind"] == "camera_missing"), cut, at(23, 1, 4))
        data, _ = self.sheet(at(23, 8))
        self.assertEqual([one["kind"] for one in data["trouble"]], ["power_cut", "camera_moved"])


if __name__ == "__main__":
    unittest.main()
