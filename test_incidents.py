"""The record of one trouble: who has it, who says it is fixed, what proves it, and who lets work count again. And the table of kinds."""
import re
import tempfile
import unittest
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

    def test_a_full_disk_never_silences_danger(self):
        full = mock.patch.object(common, "append", side_effect=OSError(28, "No space left on device"))
        with mock.patch.object(incidents, "in_the_watch", False), full, self.assertRaises(OSError):      # any other program is told, so that somebody calls
            self.open("someone_hurt")
        self.assertEqual(incidents.every(self.root), [])
        with mock.patch.object(incidents, "in_the_watch", True):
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
        self.assertTrue(incidents.is_held(incidents.held(self.root), at(10)))

    def test_trouble_that_is_back_while_its_fix_is_checked_ends_the_check(self):
        for who, failed, again in (("person", 1, 0), ("station", 0, 1)):            # what cleared by itself was nobody's bad repair
            with self.subTest(who):
                name = self.open(part=who)
                self.add(name, "fixed", 5, who=who, what="put it back, or it cleared")
                now = self.add(name, "seen again", 8, who="station", seen="It has moved again.", trouble=True)
                self.assertEqual((now["fixed"], now["failed_fixes"], now["again"]), (None, failed, again))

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
