"""The record of one trouble: who has it, who says it is fixed, what proves it, and who lets work count again. And the table of kinds."""
import json
import os
import re
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import cameras
import common
import incidents
import kinds
import people
import proof
import rounds
from common import moment, stamp
from kinds import CHECKS, KINDS, LEVELS

T = datetime(2026, 12, 24, 5, 0, tzinfo=timezone.utc)


def at(minutes):
    return T + timedelta(minutes=minutes)


class Record(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.root = Path(place.name)

    def open(self, kind="camera_moved", minute=0, last_good=None, **more):
        good = None if last_good is None else at(last_good)
        return incidents.open_incident(self.root, kind, at(minute), "What was seen.", last_good=good, **more)

    def add(self, name, event, minute, who="person", **more):
        return incidents.add(self.root, name, event, at(minute), who=who, by="Sam" if who == "person" else who, **more)

    def fix(self, name, minute, *checks):
        now = self.add(name, "fixed", minute, what="put it back")
        for check in checks:
            now = self.add(name, "check", minute + 1, who="station", check=check, passed=True)
        return now

    def test_same_length_edit_to_a_hold_cannot_be_hidden_by_the_old_timestamp(self):
        name = self.open(last_good=-3)
        self.add(name, "false alarm", 2, person="Sam", why="A shadow")
        path = self.root / "incidents" / name / "events.jsonl"
        # A partial restore lost the dismissal. The opened event still holds.
        before = path.stat()
        self.assertEqual(incidents.held(self.root), [])
        path.write_bytes(path.read_bytes().replace(b"false alarm", b"bad command"))
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertEqual(path.stat().st_size, before.st_size)
        self.assertEqual(incidents.held(self.root)[0][:2], (at(-3), None))

    def test_equal_metadata_on_a_coarse_volume_cannot_hide_a_new_incident_line(self):
        name = self.open(last_good=-3)
        path = self.root / "incidents" / name / "events.jsonl"
        info, inspect = path.stat(), os.stat

        def coarse(item, *args, **kwargs):
            if not isinstance(item, int) and Path(item) == path:
                return mock.Mock(st_dev=info.st_dev, st_ino=info.st_ino, st_mode=info.st_mode,
                                 st_size=info.st_size, st_mtime_ns=info.st_mtime_ns, st_ctime_ns=0)
            return inspect(item, *args, **kwargs)

        with mock.patch.object(os, "stat", side_effect=coarse):
            self.assertEqual(incidents.load(self.root, name)["seen"], "What was seen.")
            path.write_bytes(path.read_bytes().replace(b"What was seen.", b"View obscured."))
            self.assertEqual(path.stat().st_size, info.st_size)
            self.assertEqual(incidents.load(self.root, name)["seen"], "View obscured.")

    def test_read_error_cannot_make_a_hold_disappear(self):
        name = self.open(last_good=-3)
        path = self.root / "incidents" / name / "events.jsonl"
        inspect = os.stat

        def broken(item, *args, **kwargs):
            if not isinstance(item, int) and Path(item) == path:
                raise PermissionError("unreadable timeline")
            return inspect(item, *args, **kwargs)

        with mock.patch.object(os, "stat", side_effect=broken), self.assertRaises(OSError):
            incidents.held(self.root)
        self.assertEqual(incidents.held(self.root)[0][:2], (at(-3), None))

    def test_a_disconnected_incident_link_does_not_mean_no_holds(self):
        base = self.root / "incidents"
        for missing in (base, base / "old", base / "old" / "events.jsonl"):
            missing.parent.mkdir(parents=True, exist_ok=True)
            try:
                missing.symlink_to(self.root / "offline", target_is_directory=missing.name != "events.jsonl")
            except (NotImplementedError, OSError) as problem:
                self.skipTest(str(problem))
            try:
                with self.subTest(link=missing), self.assertRaises(OSError):
                    incidents.held(self.root)
            finally:
                missing.unlink()
        self.assertEqual(incidents.held(self.root), [])

    def test_a_broken_folder_cannot_mask_a_danger_or_clear_a_hold(self):
        other = mock.Mock(name="inaccessible")
        other.name = "old"
        other.is_dir.side_effect = PermissionError("cannot check the folder")
        name = self.open("someone_hurt")
        real = mock.Mock()
        real.name = name
        real.is_dir.return_value = True
        with mock.patch.object(os, "scandir") as listing:
            listing.return_value.__enter__.return_value = [other, real]
            self.assertEqual([one["id"] for one in incidents.every(self.root, still_open=True)], [name])
            with self.assertRaisesRegex(OSError, "cannot check the folder"):
                incidents.held(self.root)

    def test_new_danger_survives_an_unreadable_incident_folder(self):
        self.addCleanup(incidents.catch_up)
        with incidents.watching(self.root), mock.patch.object(common, "append", side_effect=OSError("disk offline")):
            name = self.open("someone_hurt")
            with mock.patch.object(common, "lines", side_effect=PermissionError("offline")):
                self.assertEqual([one["id"] for one in incidents.every(self.root, still_open=True)], [name])
                with self.assertRaisesRegex(OSError, "offline"):
                    incidents.held(self.root)

    def test_a_full_disk_never_silences_danger(self):
        full = mock.patch.object(common, "append", side_effect=OSError(28, "No space left on device"))
        with full, self.assertRaises(OSError):      # any other program is told, so that somebody calls
            self.open("someone_hurt")
        self.assertEqual(incidents.every(self.root), [])
        with incidents.watching(self.root):
            with full:
                name = self.open("someone_hurt")
                self.assertNotEqual(self.open("someone_hurt"), name)
                self.add(name, "told", 1, who="station", person="sam", channel="ntfy", kind="first")
                self.assertEqual([one["person"] for one in incidents.load(self.root, name)["told"]], ["sam"])      # so it does not ring every turn
                self.assertEqual(len(incidents.every(self.root, still_open=True)), 2)
            self.add(name, "has it", 2, person="sam")        # there is room again: all of it is written, in order
        self.assertEqual([one["event"] for one in common.lines(self.root / "incidents" / name / "events.jsonl")], ["opened", "told", "has it"])

    # ---- four things are kept apart

    def test_having_it_fixing_it_proving_it_and_releasing_it_are_four_things(self):
        name = self.open(last_good=-4)
        self.assertEqual(incidents.load(self.root, name)["step"], "noticed")
        self.assertEqual(self.add(name, "has it", 2, person="sam")["step"], "someone has it")
        self.assertEqual(self.add(name, "access", 3, state="asked")["step"], "waiting for access")
        now = self.add(name, "fixed", 20, what="put it back")
        self.assertEqual((now["step"], now["missing"]), ("checking", ["same view", "next unit good"]))
        self.assertEqual(self.add(name, "check", 22, who="station", check="same view", passed=True)["missing"], ["next unit good"])
        self.assertEqual(self.add(name, "check", 23, who="station", check="next unit good", passed=True)["step"], "waiting for release")
        self.assertIsNone(incidents.held(self.root)[0][1])                          # everything is proved, and it is still held
        now = self.add(name, "released", 30, person="sam")
        self.assertEqual((now["step"], now["released"]["person"]), ("closed", "sam"))
        clocks = {"noticed": 0, "answered": 2, "access asked": 3, "fixed": 20, "back": 30}
        self.assertEqual(now["clocks"], {clock: stamp(at(minute)) for clock, minute in clocks.items()})

    def test_one_failed_check_starts_all_proofs_again(self):
        name = self.open()
        self.fix(name, 10, "same view")
        now = self.add(name, "check", 12, who="station", check="next unit good", passed=False, says="It was dropped.")
        self.assertEqual((now["fixed"], now["checks"], now["failed_fixes"], now["step"]), (None, {}, 1, "noticed"))
        self.assertEqual(self.fix(name, 20)["missing"], ["same view", "next unit good"])

    def test_what_was_shown_before_the_fix_is_worth_nothing_after_it(self):
        name = self.open("jam")
        self.add(name, "check", 1, check="area checked", passed=True)
        self.assertIn("area checked", self.fix(name, 5)["missing"])
        self.add(name, "check", 6, check="area checked", passed=True)
        self.assertIn("area checked", self.fix(name, 9)["missing"])                 # and a second fix starts them again too

    def test_it_is_not_released_before_everything_is_shown(self):
        name = self.open()
        self.fix(name, 10, "same view")
        with self.assertRaisesRegex(ValueError, "Still to be shown: next unit good"):
            self.add(name, "released", 12, person="sam")

    def test_evidence_alone_closes_only_what_needs_no_person(self):
        self.assertEqual(self.fix(self.open("camera_dark"), 5, "fresh picture")["why"], "every check passed")
        self.assertEqual(self.fix(self.open("camera_moved"), 5, "same view", "next unit good")["step"], "waiting for release")

    # ---- who may say what

    def test_only_a_person_has_it_releases_it_or_calls_it_a_false_alarm(self):
        name = self.open()
        self.fix(name, 5, "same view", "next unit good")
        for who in ("agent", "station"):
            for event, more in (("has it", {}), ("released", {}), ("false alarm", {"why": "looks fine"})):
                with self.subTest(who=who, event=event), self.assertRaisesRegex(ValueError, "Only a person"):
                    self.add(name, event, 9, who=who, person="sam", **more)
                    self.add(name, event, 9, who=who, person="sam", **more)
    def test_an_agent_cannot_prove_or_close_anything(self):
        name = self.open()
        self.add(name, "fixed", 5, what="put it back")
        with self.assertRaisesRegex(ValueError, "An agent's word is a note"):
            self.add(name, "check", 6, who="agent", check="same view", passed=True)
        with self.assertRaises(ValueError):                                         # the same as a release, by another name
            self.add(name, "closed", 6, who="agent", why="it looks fine again")
        self.assertIsNone(incidents.load(self.root, name)["closed"])

    def test_only_a_person_makes_it_less_urgent_and_anybody_makes_it_more_urgent(self):
        name = self.open()
        for who in ("agent", "station"):
            with self.subTest(who), self.assertRaisesRegex(ValueError, "less urgent"):
                self.add(name, "level", 1, who=who, level="today", why="it can wait")
        self.assertEqual(self.add(name, "level", 2, who="agent", level="danger", why="a hand is in there")["level"], "danger")
        self.assertEqual(self.add(name, "level", 3, level="today", why="it was a glove")["level"], "today")

    def test_what_is_not_an_event_or_not_whole_is_refused(self):
        name = self.open()
        for event, more in (("opened", {"kind": "jam", "seen": "x"}), ("deleted", {}), ("fixed", {}), ("cannot", {"person": ""}),
                            ("check", {"check": "arm check", "passed": True}), ("level", {"level": "calm", "why": "x"})):
            with self.subTest(event), self.assertRaises(ValueError):
                self.add(name, event, 1, **more)
        with self.assertRaises(ValueError):
            self.add(name, "note", 1, who="robot", text="x")
        with self.assertRaises(ValueError):
            self.add("20260101-0000-jam", "note", 1, text="x")
        self.assertEqual(len(incidents.load(self.root, name)["events"]), 1)

    # ---- over, and back again

    def test_what_is_closed_takes_nothing_but_words(self):
        name = self.open()
        self.add(name, "false alarm", 5, person="sam", why="a shadow")
        given = {"seen": "x", "cause": "x", "why": "x", "level": "danger", "person": "sam", "state": "asked", "what": "x",
                 "check": "same view", "passed": True}
        for event, fields in incidents.EVENTS.items():
            if event not in ("opened", "note", "told", "reopened"):
                with self.subTest(event), self.assertRaisesRegex(ValueError, "closed"):
                    self.add(name, event, 6, **{key: given[key] for key in fields})
        self.assertEqual(self.add(name, "note", 7, text="It was the crane's.")["closed"], stamp(at(5)))
        self.assertEqual(self.add(name, "told", 8, who="station", person="sam", channel="ntfy")["step"], "closed")      # that it is over

    def test_when_it_comes_back_every_proof_is_asked_for_again_and_its_work_is_held_again(self):
        name = self.open("camera_dark", last_good=-1)
        self.fix(name, 5, "fresh picture")
        now = self.add(name, "reopened", 15, who="station", why="It came back.")
        self.assertEqual((now["step"], now["again"], now["missing"], now["closed"]), ("noticed", 1, ["fresh picture"], None))
        self.assertTrue(incidents.is_held(incidents.held(self.root), at(10)))                # nobody knows better: all since it was last shown to be right

    def test_what_was_made_while_it_was_over_is_not_in_doubt(self):
        name = self.open("camera_moved", last_good=-1)
        self.fix(name, 5, "same view", "next unit good")
        self.add(name, "released", 6, person="sam")
        now = self.add(name, "reopened", 15, who="station", why="It came back.", seen="It hangs lower again.", last_good=stamp(at(13)))
        held = incidents.held(self.root)
        self.assertEqual([bool(incidents.is_held(held, at(minute))) for minute in (3, 10, 14)], [True, False, True])
        self.assertIsNone(incidents.is_held(held, at(3), at(8)))                            # looked at again once it was over
        self.assertEqual((now["seen"], now["owner"], now["cause"], now["since"], now["opened"]), ("It hangs lower again.", None, None, stamp(at(15)), stamp(at(0))))
        self.assertEqual(incidents.spells(now, at(20)), [(at(0), at(6)), (at(15), at(20))])
        self.assertIn("5 min so far", incidents.line(now, at(20)))

    def test_a_damaged_line_costs_what_was_spoiled_in_it_and_nothing_else(self):
        good = {"at": stamp(at(0)), "event": "opened", "who": "station", "by": "Station", "kind": "smoke_or_fire", "seen": "Smoke."}
        name = f"{at(0).astimezone():%Y%m%d-%H%M}-smoke-or-fire"
        for spoiled in ({"seen": None}, {"level": "dangr"}, {"last_good": "soon"}, {"began": "20:61"}, {"at": "soon"}, {"at": None}):
            with self.subTest(spoiled):
                line = {key: value for key, value in {**good, **spoiled}.items() if value is not None}
                now = incidents.fold(name, [line, {"at": "later", "event": "has it", "person": "sam"}, {"at": stamp(at(2)), "event": "told"},
                                            "not a line", {"at": stamp(at(3)), "event": "has it", "who": "person", "person": "lee"}])
                self.assertEqual((now["level"], now["opened"], now["owner"]["person"], now["told"]), ("danger", stamp(at(0)), "lee", []))

    def test_no_line_of_any_shape_stops_the_others(self):
        name = self.open("someone_hurt")
        path = self.root / "incidents" / name / "events.jsonl"
        good = common.lines(path)[0]
        odd = ([], {}, 5, True, ["a"], {"a": 1}, "")
        for key in ("event", "kind", "part", "seen", "level", "needs", "evidence", "numbers", "last_good", "at", "who", "by", "reason"):
            for value in odd:
                path.write_text(json.dumps(dict(good, **{key: value})) + "\n", encoding="utf-8")
                os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 1))
                with self.subTest(key=key, value=value):
                    now, = incidents.every(self.root, still_open=True)
                    self.assertEqual((now["kind"], now["level"]), ("someone_hurt", "danger"))        # and people are called
                    incidents.line(now, at(5))
        for event, needs in incidents.EVENTS.items():
            for key in needs if event != "opened" else ():
                for value in odd:
                    line = dict({"at": stamp(at(1)), "event": event, "who": "person", "by": "Sam"}, **{**{one: "x" for one in needs}, key: value})
                    incidents.fold(name, [good, line, {"at": stamp(at(2)), "event": "note", "who": "person", "by": "Sam", "text": "x"}])

    def test_trouble_whose_first_line_is_gone_is_what_its_folder_says(self):
        name = self.open("someone_hurt")
        path = self.root / "incidents" / name / "events.jsonl"
        for left in ("\n", '{"at": "2026', json.dumps({"at": stamp(at(3)), "event": "has it", "who": "person", "by": "Sam", "person": "sam"}) + "\n"):
            path.write_text(left, encoding="utf-8")          # the power went in the middle of the first save
            now, = incidents.every(self.root, still_open=True)
            self.assertEqual((now["kind"], now["level"], now["step"]), ("someone_hurt", "danger", "someone has it" if "has it" in left else "noticed"))
        (self.root / "incidents" / "20261224-0500-notes").mkdir()
        (self.root / "incidents" / "20261224-0500-notes" / "events.jsonl").write_text("", encoding="utf-8")
        self.assertEqual(len(incidents.every(self.root)), 1)

    def test_trouble_that_is_back_while_its_fix_is_checked_ends_the_check(self):
        for who, failed, again in (("person", 1, 0), ("station", 0, 1)):            # what cleared by itself was nobody's bad repair
            with self.subTest(who):
                name = self.open(part=who)
                self.add(name, "fixed", 5, who=who, what="put it back, or it cleared")
                now = self.add(name, "seen again", 8, who="station", seen="It has moved again.", trouble=True)
                self.assertEqual((now["fixed"], now["failed_fixes"], now["again"]), (None, failed, again))

    def test_whoever_said_it_was_fixed_is_remembered_until_somebody_takes_it_up_again(self):
        failed = dict(event="check", who="station", check="same view", passed=False)
        back = dict(event="seen again", who="station", seen="It has moved again.", trouble=True)
        for number, how in enumerate((failed, back)):
            with self.subTest(how["event"]):
                name = self.open(part=str(number))
                now = self.add(name, "fixed", 5, what="put it back", person="sam")
                self.assertEqual(now["claimed"], {"person": "sam", "at": stamp(at(5))})
                event = dict(how)
                now = self.add(name, event.pop("event"), 8, **event)
                self.assertEqual(now["unheld"], {"person": "sam", "at": stamp(at(5)), "seen": stamp(at(8))})
                self.assertIsNone(self.add(name, "has it", 9, person="lee")["unheld"])
        name = self.open(part="by itself")
        self.add(name, "fixed", 5, who="station", what="it cleared")
        now = self.add(name, "seen again", 8, who="station", seen="It is back.", trouble=True)
        self.assertIsNone(now["unheld"])                                            # nobody claimed that

    # ---- what is held

    def test_work_is_held_from_the_last_good_evidence_and_not_from_the_first_alarm(self):
        name = self.open(last_good=-30)
        held = lambda minute, **more: incidents.is_held(incidents.held(self.root), at(minute), **more)
        self.assertEqual([held(minute) for minute in (-31, -30, -29, 500)], [None, None, name, name])
        self.fix(name, 60, "same view", "next unit good")
        self.add(name, "released", 70, person="sam")
        self.assertEqual([held(minute) for minute in (-29, 70, 71)], [name, name, None])

    def test_a_held_unit_is_settled_by_a_person_or_by_an_answer_given_after_it_was_over(self):
        name = self.open(last_good=-30)
        self.fix(name, 60, "same view", "next unit good")
        self.assertEqual(incidents.is_held(incidents.held(self.root), at(0), at(65)), name)      # an answer from before it was over
        self.assertIsNone(incidents.is_held(incidents.held(self.root), at(0), at(65), person=True))
        self.add(name, "released", 70, person="sam")
        held = incidents.held(self.root)
        self.assertEqual(incidents.is_held(held, at(0), at(65)), name)
        self.assertIsNone(incidents.is_held(held, at(0), at(71)))

    def test_seen_again_reaching_further_back_moves_the_hold_back_and_never_forward(self):
        name = self.open(last_good=-10)
        for good, start in ((-5, -10), (-40, -40), (-20, -40)):
            self.add(name, "seen again", 1, who="station", seen="Another sign.", last_good=stamp(at(good)))
            self.assertEqual(incidents.held(self.root)[0][0], at(start))

    def test_a_false_alarm_holds_nothing_and_so_does_a_kind_that_spoils_nothing(self):
        self.add(self.open(last_good=-30), "false alarm", 5, person="sam", why="a shadow")
        self.open("robot_silent", last_good=-30)
        self.assertEqual(incidents.held(self.root), [])

    def test_when_nobody_knows_the_last_good_moment_it_is_held_from_when_it_was_noticed(self):
        self.open(minute=3)
        self.assertEqual(incidents.held(self.root)[0][0], at(3))
        self.open("camera_dark", 9, began=at(1))             # it was seen first eight minutes before that was enough to call it trouble
        self.assertEqual(incidents.held(self.root)[0][0], at(1))

    def test_nothing_was_wrong_is_said_about_one_trouble_only(self):
        """A jam that was none, with a robot that had stopped to protect somebody written into it: the stop was real."""
        name = self.open("jam", 5)
        self.add(name, "seen again", 6, who="station", kind="robot_stopped", seen="It protected itself.", last_good=stamp(at(2)))
        self.add(name, "false alarm", 30, person="sam", why="no jam")
        (start, until, one), = incidents.held(self.root)
        self.assertEqual((start, until, one["title"]), (at(2), at(30), KINDS["robot_stopped"]["title"]))
        moved = self.open("camera_moved", 40)
        self.add(moved, "seen again", 41, who="station", kind="camera_moved", seen="Still.", last_good=stamp(at(35)))
        self.add(moved, "false alarm", 50, person="sam", why="a shadow")            # and here all of it was nothing
        self.assertEqual(len(incidents.held(self.root)), 1)

    def test_a_false_alarm_does_not_free_an_earlier_time_that_was_real(self):
        name = self.open(last_good=-30)
        self.fix(name, 10, "same view", "next unit good")
        self.add(name, "released", 20, person="sam")
        self.add(name, "reopened", 25, who="station", why="It came back.")
        self.add(name, "false alarm", 30, person="sam", why="this time it was a shadow")
        self.assertEqual([one[:2] for one in incidents.held(self.root)], [(at(-30), at(20))])

    def test_a_unit_that_ends_within_the_second_of_the_last_good_look_is_as_good_as_that_look(self):
        self.open(last_good=0)
        held = incidents.held(self.root)
        self.assertIsNone(incidents.is_held(held, at(0) + timedelta(milliseconds=900)))
        self.assertTrue(incidents.is_held(held, at(0) + timedelta(seconds=1)))

    def test_a_joined_sign_holds_from_its_earliest_word(self):
        """In manual since minute 40, and a fault with a good moment at 49: what was made at 45 was made in manual."""
        hit = self.open("collision", 60)
        self.add(hit, "seen again", 60, who="station", kind="robot_stopped", part="arm", seen="A fault.", last_good=stamp(at(49)), began=stamp(at(40)))
        self.assertEqual(incidents.load(self.root, hit)["doubt"], stamp(at(40)))
        self.assertTrue(incidents.is_held(incidents.held(self.root), at(45)))

    def test_nothing_wrong_with_the_larger_trouble_frees_nothing_that_was_trouble_before(self):
        for before, held in ((-30, True), (-2, False)):      # half an hour earlier, or only the first camera to say the same thing
            self.setUp()
            side, bench = self.open("camera_moved", before, part="side"), self.open("bench_moved", 0, last_good=before)
            incidents.join(self.root, side, bench, at(0))
            self.add(bench, "false alarm", 5, person="sam", why="It stands on its marks.")
            self.assertEqual(bool(incidents.is_held(incidents.held(self.root), at(-1))), held)

    def test_what_had_joined_a_trouble_is_not_lost_when_that_is_joined_too(self):
        review = self.open("camera_review", 0)
        self.add(review, "seen again", 0, who="station", kind="camera_missing", part="top", seen="No picture.")
        moved = self.open("camera_moved", 20, part="side")
        incidents.join(self.root, review, moved, at(20))
        self.add(moved, "false alarm", 30, person="sam", why="It had not.")
        self.assertTrue(incidents.is_held(incidents.held(self.root), at(10)))

    def test_one_rule_says_what_a_unit_counts_as(self):
        self.open(last_good=0)
        held, title = incidents.held(self.root), KINDS["camera_moved"]["title"]
        for want, why, given in (
                ("delivered", None, dict(ended=at(-1), said="delivered")),
                ("cannot tell", f"Held: {title}", dict(ended=at(5), said="delivered")),
                ("cannot tell", f"Held: {title}", dict(ended=at(5), said="not delivered")),
                ("delivered", None, dict(ended=at(5), said="delivered", person=True)),
                ("delivered", None, dict(ended=at(5), said="delivered", receipt="accepted")),
                ("delivered", None, dict(ended=at(5), said="cannot tell", receipt="accepted")),
                ("cannot tell", "The site's record says not delivered and Station's answer says delivered",
                 dict(ended=at(-1), said="delivered", receipt="rejected")),
                ("cannot tell", "The site's record says delivered and Station's answer says not delivered",
                 dict(ended=at(5), said="not delivered", person=True, receipt="accepted")),
                ("cannot tell", "A person finished it. The site decides whether it counts", dict(ended=at(-1), said="delivered", helped=True)),
                ("not delivered", None, dict(ended=at(-1), said="not delivered", helped=True)),
                ("delivered", None, dict(ended=at(-1), said="delivered", helped=True, person=True)),
                ("cannot tell", None, dict(ended=at(-1), said="cannot tell"))):
            with self.subTest(given):
                self.assertEqual(incidents.counts(held, **given), (want, why))

    def test_whoever_asks_about_one_day_gets_only_the_trouble_that_reaches_into_it(self):
        self.add(self.open(minute=0, last_good=-60), "false alarm", 1, person="sam", why="x")
        name = self.open(minute=0, last_good=-60)
        self.fix(name, 5, "same view", "next unit good")
        self.add(name, "released", 10, person="sam")
        held = incidents.held(self.root)
        self.assertEqual([len(incidents.touching(held, at(first), at(last))) for first, last in ((-90, -60), (-90, -59), (-5, 5), (10, 20), (11, 20))],
                         [0, 1, 1, 1, 0])

    def test_the_larger_trouble_takes_over_the_doubt_of_the_smaller(self):
        small = self.open("robot_stopped", 5, last_good=-20)
        large = self.open("power_cut", 6)
        incidents.join(self.root, small, large, at(7))
        self.assertIn(large, incidents.load(self.root, small)["why"])
        (start, until, one), = incidents.held(self.root)
        self.assertEqual((start, until, one["id"]), (at(-20), None, large))

    def test_a_doubt_is_not_lost_in_a_trouble_that_would_hold_nothing_by_itself(self):
        """Every pair in kinds.COVERS where the larger kind has no hold of its own: a jam, for one, explains a protective stop."""
        for large, smaller in kinds.COVERS.items():
            for small in smaller:
                if KINDS[small]["hold"] and not KINDS[large]["hold"]:
                    with self.subTest(f"{small} within {large}"), tempfile.TemporaryDirectory() as root:
                        one = incidents.open_incident(root, small, at(5), "x", last_good=at(-20))
                        incidents.join(root, one, incidents.open_incident(root, large, at(6), "x"), at(7))
                        self.assertTrue(incidents.is_held(incidents.held(root), at(-10)))

    # ---- the record itself

    def test_the_record_is_only_ever_added_to(self):
        name = self.open()
        path = incidents.folder(self.root, name) / "events.jsonl"
        before = path.read_bytes()
        for event, more in (("fixed", {"what": "x"}), ("check", {"check": "same view", "passed": False}),
                            ("false alarm", {"person": "sam", "why": "x"}), ("reopened", {"why": "x"})):
            self.add(name, event, 1, **more)
            self.assertTrue(path.read_bytes().startswith(before) and len(path.read_bytes()) > len(before))
            before = path.read_bytes()

    def test_a_line_cut_short_or_a_strange_folder_hides_nothing_else(self):
        name = self.open()
        with (incidents.folder(self.root, name) / "events.jsonl").open("ab") as file:
            file.write(b'{"at": "2026-12-24T05:0')
        self.assertEqual(self.add(name, "fixed", 5, what="x")["step"], "checking")
        (self.root / "incidents" / "empty").mkdir()
        (self.root / "incidents" / f"{name} - Copy").mkdir()                        # somebody looked after the files by hand
        self.assertEqual([one["id"] for one in incidents.every(self.root)], [name])

    def test_two_troubles_in_one_minute_have_two_names(self):
        self.assertEqual(len({self.open(), self.open(), self.open()}), 3)

    def test_two_programs_that_open_trouble_at_the_same_moment_lose_none(self):
        with ThreadPoolExecutor(8) as pool:
            names = list(pool.map(lambda number: self.open("jam", part=str(number)), range(60)))
        self.assertEqual((len(set(names)), len({one["part"] for one in incidents.every(self.root)})), (60, 60))

    def test_the_last_good_moment_cannot_be_still_to_come(self):
        with self.assertRaisesRegex(ValueError, "future"):
            self.open(last_good=5)

    def test_a_stop_with_a_serious_reason_asks_for_more_and_a_station_without_cameras_for_less(self):
        needs = lambda name: incidents.load(self.root, name)["needs"]
        self.assertNotIn("area checked", needs(self.open("robot_stopped")))
        self.assertIn("arm check", needs(self.open("robot_stopped", reason="safety_fault")))
        self.assertEqual(needs(self.open("robot_stopped", reason="something new")), needs(self.open("robot_stopped")))
        self.assertEqual(needs(self.open("power_cut", shows=proof.able([], True, True))), ["robot answers", "arm check", "rehearsal"])

    def test_the_whole_story_says_what_to_do_and_what_not(self):
        name = self.open("robot_stopped", part="arm", reason="protective_stop")
        self.add(name, "has it", 2, person="sam")
        told = incidents.tell(incidents.load(self.root, name), at(5), {}, [])
        for words in ("Last good evidence: not known", "sam has it", KINDS["robot_stopped"]["do"], KINDS["robot_stopped"]["dont"],
                      "[ ] area checked",
                      "a named person says work may count again", "not possible"):
            self.assertIn(words, told)
        self.add(name, "false alarm", 9, person="sam", why="a drill")
        self.assertEqual(incidents.line(incidents.load(self.root, name), at(500)),
                         "The robot has stopped with a fault (arm): over after 9 min, false alarm")


class Ways(unittest.TestCase):
    """Who could put it right, and when. Times are local, on Tuesday 22 December 2026."""
    SAM = {"id": "sam", "roles": ["operator"], "may": ["move camera"]}
    SITE = {"visits": "Mon-Fri 07:00-17:00", "travel_min": 40, "notice_min": 60, "escort": True}

    def at(self, hour, minute=0, day=22):
        return datetime(2026, 12, day, hour, minute).astimezone(timezone.utc)

    def ways(self, kind, now, site, *book, **more):
        found = incidents.ways(dict({"kind": kind, "reason": None, "failed_fixes": 0}, **more), site, list(book), now)
        return {one["way"]: (one["who"], one["from"] and moment(one["from"]), one["why"]) for one in found}

    def test_a_visit_waits_for_the_door_the_notice_and_the_drive(self):
        for now, ready in ((self.at(2), self.at(7)), (self.at(10), self.at(11, 40)), (self.at(16), self.at(7, day=23)),
                           (self.at(20, day=25), self.at(7, day=28))):
            with self.subTest(str(now)):                                            # the last one is a Friday evening
                who, at_, why = self.ways("camera_moved", now, self.SITE, self.SAM)["the operator visits"]
                self.assertEqual((who, at_, why), ("sam", ready, "needs an escort"))

    def test_visiting_hours_that_nobody_wrote_down_are_not_open(self):
        self.assertEqual(self.ways("camera_moved", self.at(10), {}, self.SAM)["the operator visits"],
                         ("sam", None, "the site's visiting hours are not written down"))
        self.assertIn("let themselves in", self.ways("camera_moved", self.at(10), {"visits": "always"}, self.SAM)["the operator visits"][2])

    def test_hands_on_site_count_only_when_the_site_lets_them(self):
        ana = {"id": "ana", "roles": ["floor"], "may": ["look"], "hours": "06:00-14:00"}
        bo = dict(ana, id="bo", may=["look", "move camera"])
        self.assertEqual(self.ways("camera_moved", self.at(2), self.SITE, ana)["someone on site"],
                         (None, None, "nobody on the site's list may move camera"))
        self.assertEqual(self.ways("camera_moved", self.at(2), self.SITE, ana, bo)["someone on site"][:2], ("bo", self.at(6)))

    def test_nobody_puts_a_robot_that_protected_itself_right_from_afar(self):
        self.assertIn("from afar", self.ways("robot_silent", self.at(2), {}, self.SAM))
        for reason in ("emergency_stop", "protective_stop", "safety_fault", "hardware"):
            self.assertNotIn("from afar", self.ways("changed", self.at(2), {}, self.SAM, reason=reason))

    def test_two_fixes_that_did_not_hold_ask_for_the_maker(self):
        self.assertNotIn("the robot's maker or service", self.ways("camera_moved", self.at(2), {}, self.SAM, failed_fixes=1))
        self.assertEqual(self.ways("camera_moved", self.at(2), {}, self.SAM, failed_fixes=2)["the robot's maker or service"],
                         (None, None, "two fixes have not held"))

    def test_the_first_help_is_the_soonest_way_that_is_open_at_all(self):
        one = {"kind": "camera_moved", "reason": None, "failed_fixes": 0}
        self.assertEqual(moment(incidents.first_help(one, self.SITE, [self.SAM], self.at(2))), self.at(7))
        self.assertIsNone(incidents.first_help(one, {}, [self.SAM], self.at(2)))
        self.assertIsNone(incidents.first_help(one, None, None, self.at(2)))


class Kinds(unittest.TestCase):
    """The table that everything else trusts. People read its words at 3 AM beside a machine that can move."""

    def said(self):
        for name, kind in KINDS.items():
            for text in (kind["title"], kind["do"], kind["dont"], *kind["alike"]):
                yield name, text
        for name, text in [*CHECKS.items(), *kinds.OVER_ALREADY.items(), *((name, says) for name, (_, says) in rounds.BY_HAND.items())]:
            yield name, text

    def test_every_kind_is_whole(self):
        for name, kind in KINDS.items():
            with self.subTest(name):
                self.assertIn(kind["level"], LEVELS)
                self.assertIn(kind["first"], people.ROLES)
                self.assertIn(kind["hands"], incidents.HANDS)
                self.assertIn(kind["release"], ("station", "person"))
                seconds, looks = kind["lasts"]
                self.assertTrue(seconds >= 0 and looks >= 1)
                self.assertTrue(kind["title"] and kind["do"].endswith((".", "?")) and kind["dont"].endswith("."))
                self.assertLessEqual(len(kind["title"]), 70)
                self.assertLessEqual(len(kind["do"]), 250)

    def test_kinds_that_other_tables_name_exist(self):
        named = [*cameras.KINDS, *kinds.OVER_ALREADY, *kinds.TOGETHER, *kinds.TOGETHER.values(), *kinds.COVERS,
                 *(one for each in kinds.COVERS.values() for one in each)]
        self.assertEqual(sorted(set(named) - set(KINDS)), [])

    def test_everything_a_kind_asks_for_can_be_shown(self):
        """By Station, from evidence, or by a person who says so. Anything else would keep an incident open for ever."""
        for name in KINDS:
            reasons = KINDS[name]["needs"] if isinstance(KINDS[name]["needs"], dict) else [None]
            for reason in reasons:
                needed = incidents.needs(name, reason)
                self.assertTrue(needed, name)
                self.assertEqual(set(needed) - set(proof.PROOFS) - set(proof.A_PERSON), set(), name)
        self.assertEqual(sorted([*proof.PROOFS, *proof.A_PERSON]), sorted(CHECKS))      # and each check has one of the two, not both

    def test_danger_waits_for_nobody_and_is_over_only_when_a_person_says_so(self):
        for name, kind in KINDS.items():
            if kind["level"] == "danger":
                self.assertEqual((kind["lasts"], kind["release"], kind["hold"]), ((0, 1), "person", True), name)

    def test_one_look_is_never_enough_for_what_cameras_and_controllers_see(self):
        for name in [*cameras.KINDS, "robot_stopped", "robot_silent", "robot_by_hand", "no_internet", "source_broken"]:
            self.assertTrue(KINDS[name]["lasts"][0] > 0 and KINDS[name]["lasts"][1] >= 2, name)

    def test_the_words_are_plain(self):
        for name, text in self.said():
            with self.subTest(name, text=text):
                self.assertNotRegex(text, "[\u2013\u2014\u2026\U0001F000-\U0001FFFF]")
                self.assertNotRegex(text, r"(?i)extrinsic|intrinsic|latency|inference|telemetry|timeout|exception|daemon|heartbeat|e-stop")

    def test_nobody_is_told_that_it_is_safe_or_to_start_it_again(self):
        """A camera sees that the arm is still. It does not see why, or what it will do next."""
        for name, text in self.said():
            with self.subTest(name, text=text):
                self.assertNotRegex(text, r"(?i)\bsafe(ly)? to\b|\b(it|cell|arm|robot|area) is (now )?safe\b")
                self.assertNotRegex(text, r"(?i)\byou (can|may) (now )?(reach|reset|restart|start|enter)")
                told = re.sub(r"(?i)do not [^.]*\.", "", text)
                self.assertNotRegex(told, r"(?i)\b(reach in|press (reset|start)|(reset|restart|start|clear) (it|the (robot|arm|cell|stop|fault)))\b")

    def test_whoever_is_told_to_touch_something_is_told_first_to_stop_the_cell(self):
        touching = r"(?i)\b(wipe|tighten|put (it|the camera) back|change the worn|clearing it|clean it|hold it and shake)\b"
        by_hand = [(name, says) for name, (_, says) in rounds.BY_HAND.items()]
        for name, text in [*((name, kind["do"]) for name, kind in KINDS.items()), *by_hand]:
            if re.search(touching, text):
                with self.subTest(name, text=text):
                    self.assertRegex(text, r"(?i)\bstop the cell\b|cell stopped")


if __name__ == "__main__":
    unittest.main()
