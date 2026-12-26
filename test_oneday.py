import json
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from unittest import mock

import actions
import cameras
import common
import incidents
import oneday
import rounds
import setups
from common import stamp
from picture import write_png
from test_view import scene

DAY = datetime(2026, 12, 24, 8, 0, tzinfo=timezone.utc)
WHO = "Ana Silva"
NOTES = {"walk": "Bo Lind, shift manager, signed", "drills": "Both alerts arrived, Bo handles recovery",
         "handover": "Bo took it, 60 and 60", "permission": "Bo Lind, yesterday", "review": "C. Roy, safety engineer, signed on Monday",
         "robot": "no feed on this arm, Bo writes down stops"}
HANDS = [step["id"] for step in oneday.STEPS if step["stage"] == "day" and step["who"] != "agent"]


class Cell(unittest.TestCase):
    """A made-up station in a folder of its own, with a clock that only this test moves."""

    def setUp(self):
        kept = tempfile.TemporaryDirectory()
        self.addCleanup(kept.cleanup)
        once = mock.patch("actions.station", lru_cache(actions.station))        # it reads the files afresh, only its own text is read once
        once.start()
        self.addCleanup(once.stop)
        self.root, self.now, self.saved, self.list = Path(kept.name), DAY - timedelta(days=3), 0, []

    def write(self, name, data):
        common.write(self.root / name, data)

    def later(self, minutes):
        self.now += timedelta(minutes=minutes)

    def look(self, job="boxes", arm=None, arm_by=WHO, **more):
        self.saved += 1
        name = f"station-{self.now:%Y%m%dT%H%M%SZ}-{self.saved}"
        check = {} if arm is None else {"arm_check": {"passed": arm, "note": "six small moves", "by": arm_by}}
        self.write(f"records/{name}/station.json", {"id": name, "recorded_utc": stamp(self.now), "job": {"id": job}, **check, **more})

    def unit(self, kind="rehearsal", came="delivered", minutes=0.0, **more):
        self.later(minutes)
        self.saved += 1
        name = f"{self.now:%Y%m%dT%H%M%SZ}-{self.saved}"
        self.write(f"records/{name}/record.json", {"id": name, "attempt": name, "recorded_utc": stamp(self.now), "ended": stamp(self.now), "kind": kind,
                                                   "job": {"id": "boxes"}, "verdict": came, "settled_by": "person", "decision": None, **more})

    def watch(self, **more):
        self.write("watch/now.json", {"at": stamp(self.now), **more})

    def answered(self):
        self.write("watch/people.json", {"people": [{"id": name.lower(), "name": name, "roles": ["operator"], "hours": "always", "drilled": stamp(self.now),
                                                     "channels": [{"by": "ntfy", "topic": "t"}]} for name in ("Ana", "Bo")]})

    def approve(self, name):
        with tempfile.TemporaryDirectory() as folder:
            rows = scene()
            write_png(Path(folder) / "a.png", len(rows[0]), len(rows), rows)
            with mock.patch("cameras._marks", return_value=(cameras.picture.read((Path(folder) / "a.png").read_bytes()), [], None)):
                cameras.approve(self.root, name, [(Path(folder) / "a.png").read_bytes()], self.now, WHO)
        setups.change(self.root, self.now, {f"camera {name}": f"view approved {stamp(self.now)[:16]}"}, WHO, "a view was approved")

    def station(self, *listed, **site):
        """Everything of the days before, for a station with these cameras."""
        self.list = [name for name, _ in listed]
        self.write("jobs/boxes.json", {"title": "Boxes into the bin", "task": "pick boxes and place them in a bin", "test": "leave one box beside the bin"})
        self.write("watch/site.json", {"hours": "always", **site})
        if listed:
            self.write("watch/cameras.json", [{"id": name, "view": name, "mount": mount, "picture": {"from": "file", "path": "a.png"}} for name, mount in listed])
        self.look()
        setups.change(self.root, self.now, {"robot": "arm 1", "tool": "gripper", "policy": "v3"}, WHO)
        self.answered()
        for name in self.list:
            self.approve(name)
        for _ in range(20):
            self.unit(minutes=1)
        for name in ("spot", "permission", "review", "samples", "restart", "bag"):
            oneday.tick_off(self.root, self.now, name, WHO, NOTES.get(name, ""), True)

    def plan(self):
        found = oneday.plan(self.root, self.now)
        said = oneday.says(found)
        self.assertLessEqual(len(said.splitlines()), 26, said)
        self.assertNotIn("\u2014", said)
        self.assertNotIn("None", said)
        return found

    def step(self, name):
        return next(one for one in self.plan()["steps"] if one["id"] == name)

    def begin(self, **more):
        self.now = DAY
        oneday.start(self.root, self.now, WHO, **more)

    def do(self, name, minutes=None):
        """A person does one step in the minutes the table gives it, and the files or their word show it."""
        length = oneday.BY_ID[name]["minutes"] if minutes is None else minutes
        if name == "trials":
            for _ in range(20):
                self.unit(minutes=length / 20)
        elif name == "work":
            for _ in range(24):
                self.unit("work", minutes=length / 24)
        else:
            self.later(length)
            self.watch()
            if name == "cameras":
                for camera in self.list:
                    self.approve(camera)
            elif name == "arm":
                self.look(arm=True)
            elif name == "first":
                self.unit()
            elif name == "bad":
                self.unit("test", "not delivered")
            else:
                oneday.tick_off(self.root, self.now, name, WHO, NOTES.get(name, ""), True)
        self.watch()

    def until(self, last):
        """Follow the plan, and nothing but the plan, up to and with one step."""
        for _ in range(len(HANDS)):
            name = self.plan()["now"]["id"]
            self.do(name)
            if name == last:
                return
        self.fail(f"The plan never came to {last}.")


class Table(unittest.TestCase):
    def test_every_step_is_whole_and_stands_after_what_it_needs(self):
        seen = set()
        for step in oneday.STEPS:
            with self.subTest(step["id"]):
                self.assertLessEqual(set(step["needs"]), seen)
                self.assertIn(step["who"], ("agent", "you", "site", "a qualified person"))
                self.assertTrue(step["say"].endswith(".") and step["then"].endswith(".") and step["minutes"] > 0)
                self.assertLessEqual(set(step["undone_by"]), set(setups.PARTS))
                self.assertIsNone(re.search("[\u2013\u2014]", str(step)))
                seen.add(step["id"])

    def test_what_can_never_be_dropped(self):
        self.assertEqual({step["id"] for step in oneday.STEPS if step["never"]}, {"permission", "review", "call", "arm", "walk", "bad"})
        for name in ("permission", "review", "arm", "walk", "bad"):
            self.assertIn(name, oneday.NEEDS["work"])
        self.assertIn("call", oneday.NEEDS["handover"])

    def test_the_day_takes_less_than_a_day(self):
        self.assertLess(sum(oneday.BY_ID[name]["minutes"] for name in HANDS) * 60 + oneday.SLACK, 8.5 * 3600)


class Before(Cell):
    def test_an_empty_folder_says_where_to_begin(self):
        plan = self.plan()
        self.assertEqual((plan["stage"], plan["ready"], plan["late_s"], plan["ends"]), ("before", False, 0, None))
        self.assertEqual(plan["now"]["id"], "spot")
        self.assertIn("job", [one["id"] for one in plan["beside"]])
        self.assertTrue(all(one["stage"] == "before" for one in [plan["now"], *plan["beside"]]))

    def test_when_all_is_done_it_waits_for_the_day(self):
        self.station(("overhead", "fixed"))
        plan = self.plan()
        self.assertEqual([one["id"] for one in plan["steps"] if one["stage"] == "before" and one["done"] is not True], [])
        self.assertIsNone(plan["now"])
        self.assertIn("then the day begins", oneday.says(plan))
        self.assertFalse(plan["ready"])

    def test_nothing_of_the_day_can_be_said_before_it(self):
        self.station(settled_by=["scale"])
        for name in HANDS + ["call", "robot"]:
            with self.assertRaises(ValueError):
                oneday.tick_off(self.root, self.now, name, WHO, "done")

    def test_a_yes_for_another_job_is_no_yes(self):
        self.station(settled_by=["scale"])
        self.write("jobs/bags.json", {"title": "Bags"})
        self.later(5)
        self.look("bags")
        for name in ("permission", "review"):
            self.assertEqual((self.step(name)["done"], self.step(name)["again"]), (False, True))

    def test_a_word_given_long_ago_does_not_hold(self):
        self.station(settled_by=["scale"])
        self.later(31 * 24 * 60)
        self.assertFalse(self.step("review")["done"])


class People(Cell):
    def test_an_agent_or_nobody_cannot_say_it(self):
        self.station(settled_by=["scale"])
        for name in ("", "  ", None, 7, "agent", "Codex", "Claude Code", "the AI assistant", "me", "the operator"):
            with self.subTest(name), self.assertRaises(ValueError):
                oneday.tick_off(self.root, self.now, "spot", name)
            with self.subTest(name), self.assertRaises(ValueError):
                oneday.start(self.root, self.now, name)
        self.assertEqual(self.plan()["stage"], "before")

    def test_what_files_show_nobody_can_say(self):
        self.station(settled_by=["scale"])
        self.begin()
        for name in ("job", "eyes", "versions", "cameras", "arm", "first", "bad", "trials", "work", "watch", "call"):
            with self.subTest(name), self.assertRaises(ValueError):
                oneday.tick_off(self.root, self.now, name, WHO, "20 of 20, it is all right")

    def test_a_text_is_no_answer(self):
        self.station(settled_by=["scale"])
        with self.assertRaises(ValueError):
            oneday.tick_off(self.root, self.now, "review", WHO, NOTES["review"], passed="no")

    def test_a_signature_needs_the_name_on_it(self):
        self.station(settled_by=["scale"])
        with self.assertRaisesRegex(ValueError, "Write down who signed it"):
            oneday.tick_off(self.root, self.now, "review", WHO, passed=True)

    def test_not_in_the_wrong_order(self):
        self.station(settled_by=["scale"])
        self.begin()
        with self.assertRaisesRegex(ValueError, "First: Meet the site"):
            oneday.tick_off(self.root, self.now, "power", WHO, "", True)

    def test_no_stop_demonstration_or_invented_result_but_a_reported_failure_blocks_work(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("power")
        self.assertEqual(self.plan()["now"]["id"], "arm")
        self.assertNotIn("stop", oneday.BY_ID)
        self.assertNotIn("tick stop", oneday.says(self.plan()))
        self.assertFalse(any(entry.get("item") == "stop button" for row in common.lines(self.root / "watch/checks.jsonl")
                             for entry in row.get("items", [])))
        rounds.by_hand(self.root, self.now, "stop button", rounds.FAILED, WHO, "it ran on")
        self.assertTrue(self.plan()["danger"])
        self.assertIsNone(self.plan()["now"])
        rounds.by_hand(self.root, self.now, "stop button", rounds.PASSED, "agent", "it worked")
        self.assertTrue(self.plan()["danger"])
        rounds.by_hand(self.root, self.now, "stop button", rounds.PASSED, WHO, "repaired")
        self.assertFalse(self.plan()["danger"])

    def test_what_is_not_right_is_open(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("power")
        oneday.tick_off(self.root, self.now, "walk", WHO, "Bo wants a second barrier", passed=False)
        self.assertEqual((self.step("walk")["done"], self.step("walk")["wrong"]), (False, True))


class Day(Cell):
    def whole(self, planned):
        self.begin()
        self.watch()
        order, start = [], self.now
        while self.plan()["stage"] == "day":
            plan = self.plan()
            if plan["now"]["id"] == "handover" or not plan["now"]:
                self.fail("The handover came before everybody had answered.")
            order.append(plan["now"]["id"])
            self.assertEqual(plan["late_s"], 0, order)
            self.do(plan["now"]["id"])
            if order[-1] == "trials":
                self.assertTrue(self.plan()["ready"], self.plan()["why not"])
            if order[-1] == "drills":
                self.assertIsNone(self.plan()["now"])
                self.answered()
                self.do("handover")
                order.append("handover")
        self.assertEqual(order, planned)
        self.assertLess((self.now - start).total_seconds(), 8 * 3600)
        plan = self.plan()
        self.assertEqual((plan["stage"], plan["ready"]), ("running", True))
        self.assertIn("299", oneday.says(plan))
        self.assertIsNone(oneday.plan(self.root, self.now + timedelta(days=40))["now"])
        (self.root / "watch" / "now.json").unlink()
        self.assertTrue(actions.next_(self.root, self.now).startswith("This station is set up"))
        self.assertNotIn("Something changed", actions.next_(self.root, self.now))
        setups.change(self.root, self.now, {"tool": "another gripper"}, "Sam")
        self.assertIn("Something changed since it was shown to work", actions.next_(self.root, self.now + timedelta(minutes=1)))

    def test_the_recommended_layout(self):
        self.station(("overhead", "fixed"), ("side", "fixed"), ("wrist", "arm"))
        self.whole(HANDS)

    def test_a_wrist_camera_alone(self):
        self.station(("wrist", "arm"), settled_by=["site record"])
        self.assertIn("What the others cannot show is settled by", self.step("eyes")["how"])
        self.whole(HANDS)

    def test_no_camera_and_a_robot_nobody_can_read(self):
        self.station(settled_by=["scale", "person"])
        self.assertIn("No camera. A unit is settled by a scale", self.step("eyes")["how"])
        self.begin()
        self.until("power")
        plan = self.plan()
        self.assertEqual(next(one["done"] for one in plan["steps"] if one["id"] == "cameras"), "not needed")
        self.assertIn("(robot)", oneday.says(plan))
        oneday.tick_off(self.root, self.now, "robot", WHO, NOTES["robot"])
        self.assertEqual(self.step("robot")["done"], "not needed")
        self.until("drills")
        self.assertNotIn("cameras", [one["id"] for one in self.plan()["beside"]])

    def test_no_camera_from_end_to_end(self):
        self.station(settled_by=["person"])
        self.whole([name for name in HANDS if name != "cameras"])

    def test_no_camera_and_nothing_instead_is_asked_for_and_does_not_hold_up_the_hands(self):
        self.station()
        self.begin()
        plan = self.plan()
        self.assertEqual(plan["now"]["id"], "meet")
        self.assertIn("eyes", [one["id"] for one in plan["beside"]])

    def test_a_missing_signature_is_said_at_once_and_the_hands_go_on(self):
        self.station(settled_by=["scale"])
        oneday.tick_off(self.root, self.now, "review", WHO, "the engineer wants a fence", passed=False)
        self.begin()
        self.watch()
        self.assertIn("The robot may not move yet. Still missing: The safety review (review)", oneday.says(self.plan()))
        self.assertEqual(self.plan()["now"]["id"], "meet")
        for name in ("meet", "unload", "fix", "power", "walk"):
            self.assertEqual(self.plan()["now"]["id"], name)
            self.do(name)
        self.assertEqual(self.plan()["now"]["id"], "review")
        self.look(arm=True)
        self.assertFalse(self.plan()["ready"])

    def test_nothing_is_brought_in_before_the_site_said_yes(self):
        self.station(settled_by=["scale"])
        oneday.tick_off(self.root, self.now, "permission", WHO, "Bo has to ask his boss", passed=False)
        self.begin()
        self.do("meet")
        self.assertEqual(self.plan()["now"]["id"], "permission")
        oneday.tick_off(self.root, self.now, "permission", WHO, "Bo Lind, just now", True)
        self.assertEqual(self.plan()["now"]["id"], "unload")

    def test_what_was_shown_on_another_day_does_not_count(self):
        self.station(("overhead", "fixed"))
        self.look(arm=True)
        self.unit("test", "not delivered")
        self.write("watch/now.json", {"at": stamp(self.now)})
        self.begin()
        done = [one["id"] for one in self.plan()["steps"] if one["stage"] == "day" and one["done"] is not False]
        self.assertEqual(done, [])
        self.assertIn("before this day began", self.step("arm")["how"])

    def test_a_record_from_a_clock_that_is_ahead_shows_nothing(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.later(24 * 60)
        self.look(arm=True)
        self.later(-24 * 60)
        self.assertFalse(self.step("arm")["done"])

    def test_the_watch_must_look_while_the_work_is_planned(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.watch()
        self.assertTrue(self.step("watch")["done"])
        work = common.moment(self.step("work")["at"]).astimezone()
        self.write("watch/site.json", {"hours": f"{work - timedelta(hours=5):%H:%M}-{work - timedelta(hours=2):%H:%M}", "settled_by": ["scale"]})
        self.assertIn("Add today to those hours", self.step("watch")["how"])
        self.later(4)
        self.assertEqual(self.step("watch")["how"], "The watch is not running.")

    def test_the_alert_checks_can_be_recorded_while_the_watch_is_down(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.watch()
        self.until("work")
        self.answered()
        self.later(25)
        self.assertFalse(self.step("watch")["done"])
        self.assertEqual(self.plan()["now"]["id"], "drills")
        oneday.tick_off(self.root, self.now, "drills", WHO, NOTES["drills"])
        plan = self.plan()
        self.assertEqual((plan["now"], [one["id"] for one in plan["beside"]]), (None, ["robot", "watch"]))
        self.watch()
        self.assertEqual(self.plan()["now"]["id"], "handover")

    def test_open_trouble_holds_the_work(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.watch()
        self.until("trials")
        self.assertTrue(self.plan()["ready"])
        with mock.patch("incidents.every", return_value=[{"level": "danger"}]), mock.patch("incidents.line", return_value="Smoke"):
            self.assertIn("Trouble comes first: Smoke.", self.plan()["why not"])
            self.assertEqual(oneday.says(self.plan()).splitlines()[1], "Trouble comes first: Smoke.")


class Tries(Cell):
    def tried(self, *came):
        self.station(settled_by=["scale"])
        self.begin()
        self.watch()
        self.until("bad")
        for one in came:
            self.unit("rehearsal", "delivered" if one else "not delivered", minutes=1)
        self.watch()
        return self.step("trials")

    def test_two_misses_in_the_first_five_stop_it(self):
        found = self.tried(1, 0, 1, 0, 1)
        self.assertEqual((found["done"], found["wrong"]), (False, True))
        self.assertIn("Stop and look", found["how"])

    def test_nineteen_are_not_twenty(self):
        self.assertIn("1 more to go", self.tried(*[1] * 19)["how"])

    def test_four_misses_narrow_the_work_and_five_forbid_it(self):
        found = self.tried(*[1] * 16, 0, 0, 0, 0)
        self.assertIs(found["done"], True)
        self.assertIn("Real work only on the items that came out right", found["how"])

    def test_nobody_can_try_on_until_it_looks_good(self):
        found = self.tried(*[1] * 15, *[0] * 5, *[1] * 40)
        self.assertEqual((found["done"], found["wrong"]), (False, True))
        self.assertFalse(self.plan()["ready"])
        self.later(1)
        setups.change(self.root, self.now, {"tool": "new pads"}, WHO)
        self.assertEqual([one["id"] for one in self.plan()["steps"] if one["again"]], ["review", "arm", "walk", "first", "bad", "trials"])

    def test_a_slow_job_needs_time_and_not_twenty(self):
        self.tried()
        for _ in range(6):
            self.unit(minutes=10)
        self.assertIs(self.step("trials")["done"], True)

    def test_what_waits_for_a_person_is_said(self):
        self.tried()
        self.unit(came="cannot tell")
        self.assertIn("1 more wait for a person's answer", self.step("trials")["how"])

    def test_a_bad_case_called_delivered_stops_everything(self):
        self.tried(*[1] * 20)
        self.unit("test", "delivered", minutes=1)
        self.assertEqual((self.plan()["now"]["id"], self.plan()["ready"]), ("bad", False))
        self.assertIn("Nothing counts until you know why", oneday.says(self.plan()))

    def test_units_of_another_job_show_nothing(self):
        self.tried()
        for _ in range(20):
            self.unit(minutes=1, job={"id": "bags"})
        self.assertFalse(self.step("trials")["done"])

    def test_a_unit_without_a_time_is_named(self):
        self.tried()
        self.unit(ended="unknown", minutes=1)
        self.assertIn("1 saved without the time they ended", self.step("trials")["how"])


class Undone(Cell):
    def test_a_camera_whose_view_no_longer_holds(self):
        self.station(("overhead", "fixed"), settled_by=["site record"])
        self.begin()
        self.until("trials")
        self.write("watch/cameras.json", [{"id": "overhead", "view": "overhead", "mount": "arm", "picture": {"from": "file", "path": "a.png"}}])
        plan = self.plan()
        self.assertEqual((plan["now"]["id"], plan["now"]["again"], plan["ready"]), ("cameras", True, False))
        self.assertIn("approve it again", oneday.says(plan))

    def test_a_new_tool_after_the_arm_check(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("trials")
        self.later(5)
        setups.change(self.root, self.now, {"tool": "another gripper"}, WHO)
        self.watch()
        self.assertEqual([one["id"] for one in self.plan()["steps"] if one["again"]], ["review", "arm", "walk", "first", "bad", "trials"])
        self.assertIn("Ask whoever signed it whether it still holds", self.step("review")["how"])
        self.later(5)
        oneday.tick_off(self.root, self.now, "walk", WHO, NOTES["walk"], True)
        self.assertEqual(self.plan()["now"]["id"], "review")
        oneday.tick_off(self.root, self.now, "review", WHO, "C. Roy, safety engineer, says it still holds with the new gripper", True)
        plan = self.plan()
        self.assertEqual((plan["now"]["id"], plan["now"]["again"], plan["ready"]), ("arm", True, False))
        self.assertIn("gripper -> another gripper", plan["now"]["how"])
        self.assertEqual([one["id"] for one in plan["steps"] if one["again"]], ["arm", "first", "bad", "trials"])
        self.do("arm")
        self.assertEqual(self.plan()["now"]["id"], "first")

    def test_an_arm_check_needs_the_name_of_whoever_stood_at_the_robot(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("arm")
        for nobody in (None, "", "Claude", 7):
            self.later(1)
            self.look(arm=True, arm_by=nobody)
            self.assertEqual((self.step("arm")["done"], self.step("arm")["wrong"]), (False, False), nobody)
            self.assertIn("who stood at the robot", self.step("arm")["how"])
        self.later(1)
        self.look(arm=True)
        self.assertTrue(self.step("arm")["done"])

    def test_after_the_handover_a_change_opens_the_checks_but_not_the_whole_day(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.answered()
        self.until("handover")
        self.later(3 * 24 * 60)
        self.watch()
        self.assertTrue(self.plan()["ready"], self.plan()["why not"])
        setups.change(self.root, self.now, {"policy": "v4"}, WHO)
        plan = self.plan()
        self.assertEqual((plan["stage"], plan["ready"]), ("running", False))
        self.assertEqual([one["id"] for one in plan["steps"] if one["again"]], ["arm", "first", "bad"])

    def test_files_that_cannot_be_read_are_never_done(self):
        self.station(("overhead", "fixed"))
        self.begin()
        self.until("trials")
        for name, damage in (("watch/cameras.json", "{ half"), ("watch/site.json", "{ half"), ("watch/setups.jsonl", "{ half"),
                             ("jobs/boxes.json", "{ half"), ("jobs/boxes.json", "{}"), ("watch/now.json", "[]")):
            kept = (self.root / name).read_text()
            (self.root / name).write_text(damage)
            with self.subTest(name):
                self.assertFalse(self.plan()["ready"])
            (self.root / name).write_text(kept)
        self.assertTrue(self.plan()["ready"])


class Late(Cell):
    def local(self, hours):
        return f"{(DAY + timedelta(hours=hours)).astimezone():%H:%M}"

    def test_a_small_delay_goes_into_the_time_set_aside(self):
        self.station(settled_by=["scale"], stop_by=self.local(9))
        self.begin()
        self.until("unload")
        self.later(40)
        self.assertEqual((self.plan()["late_s"], self.plan()["cut"]), (0, []))

    def test_two_hours_late(self):
        self.station(settled_by=["scale"], stop_by=self.local(12))
        self.begin()
        self.until("fix")
        self.later(130)
        plan, said = self.plan(), oneday.says(self.plan())
        self.assertAlmostEqual(plan["late_s"], (130 - 5 - 45) * 60, delta=60)
        self.assertEqual(plan["now"]["id"], "power")
        self.assertGreater(plan["now"]["late_s"], 90 * 60)
        self.assertIn("Drop first, in this order: the second kind of item", said)
        self.assertIn("Never dropped, however late: the site's permission", said)

    def test_what_does_not_fit_is_said_at_once(self):
        self.station(settled_by=["scale"], stop_by=self.local(5))
        self.begin()
        plan, said = self.plan(), oneday.says(self.plan())
        self.assertIn("What still does is everything up to: Twenty tries here.", said)
        self.assertIn("the first real work: it waits until tomorrow", plan["cut"])
        self.assertEqual(plan["late_s"], 0)

    def test_when_only_the_handover_does_not_fit(self):
        self.station(settled_by=["scale"], stop_by=self.local(5 + 40 / 60))
        self.begin()
        plan = self.plan()
        self.assertIn("everything up to: The first real work.", oneday.says(plan))
        self.assertEqual(plan["cut"][-1], "the handover: it waits until tomorrow")

    def test_the_time_for_repairs_goes_first(self):
        self.station(settled_by=["scale"], stop_by=self.local(6.75))
        self.begin()
        self.assertIn("go straight from the tries to the real work", oneday.says(self.plan()))

    def test_a_time_that_nobody_agreed_or_nobody_can_read(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.assertIn("Nobody has saved by when you must be out", oneday.says(self.plan()))
        self.write("watch/site.json", {"hours": "always", "stop_by": "five", "settled_by": ["scale"]})
        self.assertIn("cannot be read", oneday.says(self.plan()))

    def test_a_time_left_from_another_day_is_not_todays(self):
        self.station(settled_by=["scale"], stop_by=self.local(-1))
        self.begin()
        self.assertIsNone(self.plan()["stop"])

    def test_the_real_work_cannot_be_shortened(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("trials")
        self.later(45)
        for _ in range(8):
            self.unit("work", minutes=5)
        self.watch()
        plan = self.plan()
        self.assertEqual(plan["now"]["id"], "work")
        self.assertAlmostEqual((common.moment(plan["ends"]) - self.now).total_seconds() / 60, 120 - 35 + 50, delta=2)


class Again(Cell):
    def test_the_next_morning(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("trials")
        self.later(24 * 60 - 300)
        plan = self.plan()
        self.assertEqual((plan["stage"], plan["ready"]), ("before", False))
        self.assertIn("was not finished", oneday.says(plan))
        oneday.start(self.root, self.now, WHO, goes_on=False)
        self.assertEqual(self.plan()["now"]["id"], "meet")
        oneday.start(self.root, self.now, WHO, goes_on=True)
        self.watch()
        plan = self.plan()
        self.assertEqual((plan["now"]["id"], plan["ready"], plan["late_s"]), ("work", True, 0))

    def test_a_day_from_weeks_ago_does_not_go_on(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("arm")
        self.later(8 * 24 * 60)
        with self.assertRaisesRegex(ValueError, "Begin a new one"):
            oneday.start(self.root, self.now, WHO, goes_on=True)

    def test_a_day_under_way_does_not_begin_again(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("meet")
        with self.assertRaisesRegex(ValueError, "under way"):
            oneday.start(self.root, self.now, WHO)
        self.assertEqual(len([one for one in common.lines(self.root / "watch" / "oneday.jsonl") if one["event"] == "start"]), 1)

    def test_a_day_begun_by_mistake_leaves_nothing_behind(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.later(24 * 60)
        plan = self.plan()
        self.assertEqual((plan["stage"], plan["notes"]), ("before", []))
        with self.assertRaisesRegex(ValueError, "no unfinished day"):
            oneday.start(self.root, self.now, WHO, goes_on=True)


class OnlyHere(Cell):
    """What the files show counts only from the moment the robot could have shown it at this place."""

    def test_nothing_that_was_saved_in_the_van_counts(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.later(5)
        self.look(arm=True)
        self.unit("test", "not delivered")
        for _ in range(21):
            self.unit(minutes=0.2)
        self.assertEqual([one["id"] for one in self.plan()["steps"] if one["stage"] == "day" and one["done"] is True], [])
        self.until("power")
        self.assertIn("saved before the robot was switched on here", self.step("arm")["how"])
        self.do("walk")
        self.assertEqual((self.plan()["now"]["id"], self.plan()["ready"]), ("arm", False))
        self.do("arm")
        self.assertIn("before the arm check here does not count", self.step("first")["how"])
        self.assertEqual([self.step(name)["done"] for name in ("first", "bad", "trials")], [False] * 3)
        self.do("first")
        self.assertEqual([self.step(name)["done"] for name in ("first", "bad", "trials")], [True, False, False])

    def test_an_arm_check_after_power_counts_without_a_stop_demonstration(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("power")
        self.later(1)
        self.look(arm=True)
        self.assertTrue(self.step("arm")["done"])

    def test_a_check_that_is_made_again_takes_nothing_away(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("trials")
        self.later(5)
        self.look(arm=True)
        self.watch()
        self.assertTrue(self.plan()["ready"], self.plan()["why not"])


class TheCheckItself(Cell):
    def bad(self, came):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("first")
        self.unit("test", came, minutes=1, decision={"decision": "not delivered", "by": WHO, "why": "the answer was wrong"})
        return self.step("bad")

    def test_a_person_who_corrects_the_answer_does_not_pass_the_bad_case(self):
        found = self.bad("delivered")
        self.assertEqual((found["done"], found["wrong"]), (False, True))

    def test_a_check_that_could_not_tell_did_not_catch_it(self):
        found = self.bad("cannot tell")
        self.assertFalse(found["done"])
        self.assertIn("could not tell. Give it a better picture or another record", found["how"])


class Written(Cell):
    """What is written down for the first time after the arm check of the day was changed, not learned."""

    def after_the_tries(self, **new):
        self.station(("overhead", "fixed"))
        self.begin()
        self.until("trials")
        self.assertEqual([one["id"] for one in self.plan()["steps"] if one["again"]], [])
        self.later(5)
        setups.change(self.root, self.now, {key.replace("_", " "): value for key, value in new.items()}, WHO)
        self.watch()
        return [one["id"] for one in self.plan()["steps"] if one["again"]]

    def test_the_bench_was_moved(self):
        self.assertEqual(self.after_the_tries(bench="moved 30 cm to the left"), ["arm", "walk", "first", "bad", "trials"])

    def test_the_controller_was_swapped(self):
        self.assertEqual(self.after_the_tries(controller="swapped for the spare"), ["arm", "first", "bad", "trials"])

    def test_a_new_tool_after_the_review_is_shown_to_whoever_signed_it(self):
        self.station(settled_by=["scale"])
        self.later(60)
        setups.change(self.root, self.now, {"tool": "vacuum cups with a blade"}, WHO)
        self.assertEqual((self.step("review")["done"], self.step("review")["again"]), (False, True))
        self.later(60)
        oneday.tick_off(self.root, self.now, "review", WHO, "C. Roy, safety engineer, signed it with the blade", True)
        self.assertTrue(self.step("review")["done"])

    def test_a_lamp_was_replaced(self):
        self.assertEqual(self.after_the_tries(light="ceiling light replaced"), ["first", "bad", "trials"])

    def test_the_first_approval_of_a_view_is_no_change(self):
        self.assertEqual(self.after_the_tries(camera_side="view approved 2026-12-24T12:00"), [])

    def test_before_the_arm_check_it_is_learning(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("power")
        setups.change(self.root, self.now, {"bench": "74 cm high", "firmware": "5.22"}, WHO)
        self.until("trials")
        self.assertEqual([one["id"] for one in self.plan()["steps"] if one["again"]], [])

    def test_after_five_misses_and_one_change_the_count_begins_again(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("bad")
        for n in range(11):
            self.unit(came="delivered" if n % 2 else "not delivered", minutes=1)
        self.assertTrue(self.step("trials")["wrong"])
        self.later(1)
        setups.change(self.root, self.now, {"settings": "speed 30%"}, WHO)
        for name in ("arm", "first", "bad", "trials"):
            self.do(name)
        self.assertIs(self.step("trials")["done"], True)


class Versions(Cell):
    def test_what_a_look_says_of_the_equipment_is_written_down(self):
        self.write("jobs/boxes.json", {"title": "Boxes into the bin"})
        self.look(equipment={"robot": "UR5e", "tool": "Robotiq 2F-85", "overheadCamera": "Logitech C920"})
        self.assertEqual(self.step("versions")["how"], "Not written down: software or model.")
        for key in ("sdk", "policy", "software"):
            self.later(1)
            self.look(equipment={"robot": "UR5e", "tool": "Robotiq 2F-85", key: "3.1"})
            self.assertTrue(self.step("versions")["done"], key)
            self.later(1)
            self.look(equipment={"robot": "UR5e", "tool": "Robotiq 2F-85", key: ""})
            self.assertFalse(self.step("versions")["done"], key)
        self.later(1)
        self.look(equipment={"robot": "UR5e", "tool": "Robotiq 2F-85", "sdk": "3.1"})
        self.later(1)
        self.look()                                          # a later look need not say it again
        self.assertTrue(self.step("versions")["done"])

    def test_writing_down_later_what_the_look_said_is_no_change_and_something_else_is(self):
        self.station(settled_by=["scale"])
        self.look(equipment={"robot": "arm 1", "firmware": "5.22", "controller": "CB3"})
        self.begin()
        self.until("trials")
        self.later(1)
        setups.change(self.root, self.now, {"firmware": "5.22"}, WHO)
        self.watch()
        self.assertTrue(self.plan()["ready"], self.plan()["why not"])
        self.later(1)
        setups.change(self.root, self.now, {"controller": "another CB3"}, WHO)
        self.assertIn("arm", [one["id"] for one in self.plan()["steps"] if one["again"]])


class Work(Cell):
    def worked(self, *came, minutes=120):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("trials")
        self.later(45)
        for one in came:
            self.unit("work", one, minutes=minutes / len(came))
        self.watch()
        return self.plan()

    def test_two_hours_of_misses_are_no_work_done(self):
        plan = self.worked(*["not delivered"] * 24)
        self.assertEqual((plan["now"]["id"], plan["now"]["wrong"], plan["ready"]), ("work", True, False))
        said = oneday.says(plan)
        self.assertIn("Stop the real work", said)
        self.assertIn("take only the easiest items", said)
        self.assertNotIn("Nothing stands in the way", said)

    def test_a_few_slow_units_and_not_one_that_came_out_right(self):
        self.assertTrue(self.worked(*["not delivered"] * 4, *["cannot tell"] * 3)["now"]["wrong"])

    def test_units_that_wait_for_an_answer_are_settled_first(self):
        plan = self.worked(*["cannot tell"] * 24)
        self.assertEqual((plan["now"]["id"], plan["now"]["wrong"]), ("work", False))
        self.assertIn("24 waiting for an answer. Settle those before you hand over.", oneday.says(plan))

    def test_a_miss_now_and_then_is_work(self):
        self.assertEqual(self.worked(*["delivered"] * 20, *["not delivered"] * 4)["now"]["id"], "drills")

    def test_a_watch_that_stops_does_not_send_away_whoever_stands_there(self):
        self.worked(*["delivered"] * 6, minutes=30)
        self.later(4)
        plan = self.plan()
        self.assertEqual((plan["now"]["id"], plan["ready"]), ("work", False))
        self.assertIn("The watch is not running. Stay beside the robot with your hand near the stop, and start no new unit until it runs again.",
                      oneday.says(plan))
        self.assertNotIn("may not begin yet", oneday.says(plan))
        self.assertIn("watch", [one["id"] for one in plan["beside"]])

    def test_trouble_is_ended_before_the_work_begins(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("trials")
        incidents.open_incident(self.root, "robot_stopped", self.now, "It says that it is stopped.")
        plan, said = self.plan(), oneday.says(self.plan())
        self.assertEqual((plan["now"]["id"], plan["ready"]), ("work", False))
        self.assertIn("Do not start real work yet. First end the open trouble: The robot has stopped with a fault", said)
        self.assertNotIn("Start real work", said)

    def test_the_missing_steps_are_named(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.watch()
        self.until("power")
        self.assertIn("Real work may not begin yet. Still to do: the arm check, the safety walk, the first unit, the bad case, twenty tries here.",
                      oneday.says(self.plan()))


class Danger(Cell):
    def test_with_danger_open_there_is_no_next_step_and_no_handover(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("drills")
        self.answered()
        self.watch()
        self.assertEqual(self.plan()["now"]["id"], "handover")
        name = incidents.open_incident(self.root, "smoke_or_fire", self.now, "Smoke comes out of the controller.", by=WHO, who="person")
        plan, said = self.plan(), oneday.says(self.plan())
        self.assertEqual((plan["now"], plan["beside"], plan["danger"]), (None, [], True))
        self.assertIn("Stop here.", said)
        self.assertIn("emergency number", said)
        self.assertNotIn("Hand it over", said)
        with self.assertRaisesRegex(ValueError, "cannot be handed over while there is trouble: Smoke"):
            oneday.tick_off(self.root, self.now, "handover", WHO, NOTES["handover"])
        incidents.add(self.root, name, "false alarm", self.now, who="person", by=WHO, person=WHO, why="it was steam")
        oneday.tick_off(self.root, self.now, "handover", WHO, NOTES["handover"])
        self.assertEqual(self.plan()["stage"], "running")

    def test_a_stopped_robot_is_not_handed_over(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("drills")
        self.answered()
        incidents.open_incident(self.root, "robot_stopped", self.now, "It has stopped.")
        self.assertIn("Do not hand it over yet. First end the open trouble", oneday.says(self.plan()))
        with self.assertRaisesRegex(ValueError, "leave the cell stopped"):
            oneday.tick_off(self.root, self.now, "handover", WHO, NOTES["handover"])


class Words(Cell):
    """What the plan says must fit the station it is said at."""

    def test_a_step_that_keeps_people_safe_needs_yes_or_no(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("power")
        with self.assertRaisesRegex(ValueError, "passed=true when it was right, passed=false when it was not"):
            oneday.tick_off(self.root, self.now, "walk", WHO, "a barrier is missing")
        self.assertFalse(self.step("walk")["done"])
        for name in ("permission", "review"):
            with self.subTest(name), self.assertRaises(ValueError):
                oneday.tick_off(self.root, self.now, name, WHO, NOTES[name])

    def test_every_hint_has_named_fields_and_quotes(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("power")
        self.do("arm")
        hint = 'tick walk by="FIRST LAST" passed=true note="WHAT THEY SAW"'
        self.assertIn(hint, oneday.says(self.plan()))
        with self.assertRaises(ValueError) as refused:
            oneday.tick_off(self.root, self.now, "walk", WHO, "")
        self.assertIn(hint, str(refused.exception))
        self.do("walk")
        self.assertNotIn("tick first", oneday.says(self.plan()))        # the files show that one

    def test_a_safety_walk_without_power_is_told_what_to_do(self):
        self.station(settled_by=["scale"])
        with self.assertRaises(ValueError) as refused:
            oneday.tick_off(self.root, self.now, "walk", WHO, NOTES["walk"], True)
        self.assertIn('start-day by="FIRST LAST"', str(refused.exception))
        self.assertIn("""save site standing=true""", str(refused.exception))
        self.begin()
        self.until("unload")
        with self.assertRaises(ValueError) as refused:
            oneday.tick_off(self.root, self.now, "walk", WHO, NOTES["walk"], True)
        self.assertIn("First: Set it down and fix it, Power and start.", str(refused.exception))
        self.assertIn('tick fix by="FIRST LAST"', str(refused.exception))

    def test_recovery_guidance_does_not_request_a_physical_power_cycle(self):
        for name in ("restart", "drills"):
            step = oneday.BY_ID[name]
            instructions = " ".join(step[key] or "" for key in ("title", "say", "done", "note", "then"))
            self.assertNotRegex(instructions.lower(), "pull the plug|unplug|restart the|restarted|did the restart|cycle power")
            self.assertIn("recovery", instructions.lower())

    def test_retired_stop_step_cannot_be_ticked_off(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("power")
        with self.assertRaisesRegex(ValueError, "no step"):
            oneday.tick_off(self.root, self.now, "stop", WHO, "old command", True)

    def test_a_camera_on_the_arm_is_not_matched_edge_by_edge(self):
        self.station(("wrist", "arm"), settled_by=["person"])
        self.begin()
        self.until("power")
        say = self.plan()["now"]["say"]
        self.assertEqual(self.plan()["now"]["id"], "cameras")
        self.assertIn("Approve one picture now. During the arm check your agent keeps one from each place", say)
        self.assertNotIn("edges of the table", say)

    def test_with_cameras_on_and_off_the_arm_both_are_said(self):
        self.station(("overhead", "fixed"), ("wrist", "arm"))
        self.begin()
        self.until("power")
        say = self.plan()["now"]["say"]
        self.assertIn("edges of the table", say)
        self.assertIn("a camera on the arm (wrist) shows something else", say)

    def test_a_missing_view_needs_something_that_settles_the_units(self):
        self.station(("wrist", "arm"))
        self.assertFalse(self.step("eyes")["done"])
        self.assertIn("There is no overhead view, and nothing is saved that settles a unit without it", self.step("eyes")["how"])
        self.assertIn("""save site settled_by=person""", self.step("eyes")["how"])
        self.write("watch/site.json", {"hours": "always", "settled_by": ["person"]})
        self.assertTrue(self.step("eyes")["done"])

    def test_the_arm_check_can_be_made_by_hand(self):
        self.assertIn("If it cannot, you make the move with the robot's own controls", oneday.BY_ID["arm"]["say"])

    def test_no_step_takes_a_camera_for_granted(self):
        self.station(settled_by=["person"])
        self.begin()
        while self.plan()["now"]:
            step = self.plan()["now"]
            said = " ".join([step["say"], step["then"], step["meanwhile"] or "", step["done when"]])
            for word in re.findall(r"[^.:]*\b(?:pictures?|cameras?|views?)\b[^.]*", said):
                self.assertRegex(word, r"\bif\b|\bany\b|Where there are|from its pictures or from what else", step["id"])
            self.do(step["id"])

    def test_the_bad_case_is_judged_the_way_units_are_settled_here(self):
        self.station(settled_by=["person"])
        self.begin()
        self.until("first")
        said = oneday.says(self.plan())
        self.assertIn("judged the way a unit is settled here: by a person who checks", said)
        self.assertIn("somebody who did not set it up", said)
        self.assertEqual(said.count("not delivered."), 2)    # in the step and in what makes it done
        self.write("jobs/boxes.json", {"title": "Boxes", "test": "Leave one box beside the bin. The answer must be not delivered."})
        self.assertNotIn("The answer has to be: not delivered", oneday.says(self.plan()))

    def test_a_break_does_not_make_a_quick_job_a_slow_one(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("bad")
        for minutes in (1, 1, 1, 1, 1, 45):
            self.unit(minutes=minutes)
        self.assertIn("6 of 6 came out right. 14 more to go", self.step("trials")["how"])

    def test_at_home_twenty_are_twenty(self):
        self.write("jobs/boxes.json", {"title": "Boxes"})
        self.look()
        for minutes in (10, 10, 10, 24 * 60, 10):
            self.unit(minutes=minutes)
        self.assertIn("15 more to go", self.step("tries")["how"])

    def test_a_step_that_has_used_up_its_minutes_makes_no_promise(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.assertIn("The end is about", oneday.says(self.plan()))
        self.later(150)
        self.assertRegex(oneday.says(self.plan()), r"The end is \d+:\d\d [AP]M at the earliest, 1 h 35 min later than planned, "
                                                   r"if this step is done in five minutes\.")
        self.do("meet", 0)
        self.assertIn("The end is about", oneday.says(self.plan()))

    def test_a_day_that_began_without_the_work_at_home_says_so(self):
        self.write("jobs/boxes.json", {"title": "Boxes"})
        self.look()
        oneday.tick_off(self.root, self.now, "bag", WHO)
        self.begin()
        said = oneday.says(self.plan())
        self.assertIn("This day began without: See the place, Get the real items, Twenty tries at home, Review the recovery instructions.", said)
        self.assertIn("expect the first units to take longer", said)

    def test_a_day_that_was_prepared_does_not(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.assertNotIn("began without", oneday.says(self.plan()))


class Watching(Cell):
    def test_the_watch_waits_for_the_cameras_and_power(self):
        self.station(("overhead", "fixed"))
        self.begin()
        for name in ("meet", "unload", "fix", "power"):
            self.assertNotIn("watch", [one["id"] for one in self.plan()["beside"]], name)
            self.do(name)
        self.do("cameras")
        self.later(5)
        self.assertIn("watch", [one["id"] for one in self.plan()["beside"]])

    def test_the_hours_are_added_from_shortly_before_the_work(self):
        self.station(settled_by=["scale"], hours="22:00-23:00")
        self.begin()
        self.watch()
        work = common.moment(self.step("work")["at"])
        self.assertIn(f"Add today to those hours, from {common.clock(work - timedelta(minutes=45))} until you leave", self.step("watch")["how"])
        self.write("watch/site.json", dict(json.loads(re.search(r"save site '(.*)'", self.step("watch")["how"]).group(1)), settled_by=["scale"]))
        self.assertTrue(self.step("watch")["done"], self.step("watch")["how"])


class Everybody(Cell):
    def book(self, *listed):
        self.write("watch/people.json", {"people": [{"id": name.lower(), "name": name, "roles": ["operator"], "hours": hours, "drilled": at and stamp(at),
                                                     "channels": [{"by": "ntfy", "topic": "t"}]} for name, hours, at in listed]})

    def test_somebody_who_works_at_night_is_not_woken(self):
        self.station(settled_by=["scale"])
        self.begin()
        evening = DAY + timedelta(hours=14)
        night = f"{evening.astimezone():%H:%M}-{(evening + timedelta(hours=8)).astimezone():%H:%M}"
        self.later(60)
        self.book(("Ana", "always", self.now), ("Tom", night, DAY - timedelta(hours=10)))
        self.assertTrue(self.step("call")["done"], self.step("call")["how"])
        self.assertIn("Tom works at other hours and answered yesterday at", self.step("call")["how"])
        self.book(("Ana", "always", self.now), ("Tom", night, DAY - timedelta(days=36)))
        self.assertFalse(self.step("call")["done"])
        self.book(("Ana", "always", self.now), ("Tom", night, None))
        self.assertIn("No answer to a test alert yet from Tom", self.step("call")["how"])

    def test_an_answer_from_before_the_day_is_named_with_its_time(self):
        self.station(settled_by=["scale"])
        self.begin()
        answered = DAY - timedelta(minutes=30)
        self.book(("Nick", "always", answered))
        self.assertEqual(self.step("call")["how"], f"Nick answered at {common.clock(answered)}, before the day began. Send it again.")

    def test_a_day_that_began_without_a_list_still_asks_for_one(self):
        self.write("jobs/boxes.json", {"title": "Boxes"})
        self.write("watch/site.json", {"settled_by": ["scale"]})
        self.look()
        self.begin()
        self.assertIn("people", [one["id"] for one in self.plan()["beside"]])
        self.assertIn("people", oneday.NEEDS["handover"])


class NextPlace(Cell):
    def handed_over(self, **site):
        self.station(settled_by=["scale"], **site)
        self.begin()
        self.answered()
        self.until("handover")

    def test_after_handover_old_reminders_disappear_but_real_stop_failures_still_show(self):
        self.handed_over()
        self.watch(shift={"state": "off"}, cameras=[], robot={}, due=["stop button", "tool check"])
        said = actions.do(self.root, "next", {}, self.now)
        self.assertNotIn("stop button", said)
        self.assertIn("Due by hand: tool check", said)
        with self.assertRaisesRegex(ValueError, "passed=true or passed=false"):
            actions.do(self.root, "done", {"check": "stop button", "by": WHO}, self.now)
        actions.do(self.root, "done", {"check": "stop button", "by": WHO, "passed": False}, self.now)
        self.assertIn("Stop control failure reported", actions.do(self.root, "next", {}, self.now))

    def test_a_yes_for_the_last_site_is_no_yes_for_the_next(self):
        self.handed_over()
        self.assertEqual([self.step(name)["done"] for name in ("permission", "review")], [True, True])
        self.later(7 * 24 * 60)
        self.watch()
        oneday.start(self.root, self.now, WHO)
        self.assertEqual([self.step(name)["done"] for name in ("permission", "review")], [False, False])
        self.assertIn("said for an earlier day", self.step("review")["how"])
        self.assertIn("The robot may not move yet", oneday.says(self.plan()))

    def test_what_was_said_after_the_handover_counts_for_the_next_day(self):
        self.handed_over()
        self.later(60)
        for name in ("permission", "review"):
            oneday.tick_off(self.root, self.now, name, WHO, NOTES[name], True)
        self.later(7 * 24 * 60)
        oneday.start(self.root, self.now, WHO)
        self.assertEqual([self.step(name)["done"] for name in ("permission", "review")], [True, True])

    def test_what_was_signed_again_for_this_place_is_not_signed_for_the_next(self):
        self.handed_over()
        self.later(24 * 60)
        setups.change(self.root, self.now, {"tool": "a vacuum cup"}, WHO)
        self.later(1)
        (self.root / "watch" / "now.json").unlink()
        said = actions.do(self.root, "next", {}, self.now)
        self.assertIn('tick review by="FIRST LAST" passed=true', said if isinstance(said, str) else said["text"])
        oneday.tick_off(self.root, self.now, "review", WHO, "the cup is fine here", True)
        self.later(6 * 24 * 60)
        oneday.start(self.root, self.now, WHO)
        self.assertFalse(self.step("review")["done"])
        self.assertIn("about the place before this one", self.step("review")["how"])
        oneday.tick_off(self.root, self.now, "review", WHO, "fine here too", True)
        self.assertTrue(self.step("review")["done"])

    def test_what_was_shown_after_a_handover_says_nothing_about_the_next_place(self):
        self.handed_over()
        self.later(5)
        setups.change(self.root, self.now, {"tool": "a vacuum cup"}, WHO)
        self.later(5)
        self.look(arm=True)
        self.later(15 * 60)
        self.write("watch/site.json", {"hours": "always", "settled_by": ["scale"], "standing": True})
        oneday.start(self.root, self.now, WHO)
        self.assertEqual([self.step(name)["done"] for name in ("arm", "walk", "first", "bad", "trials")], [False] * 5)

    def test_what_is_done_at_home_for_the_next_place_is_written_down(self):
        self.handed_over()
        self.later(60)
        for name in ("permission", "review", "spot", "samples", "restart", "bag"):
            oneday.tick_off(self.root, self.now, name, WHO, NOTES.get(name, ""), True)
        with self.assertRaisesRegex(ValueError, "Nobody can tick this off"):
            oneday.tick_off(self.root, self.now, "job", WHO, "", True)
        self.later(7 * 24 * 60)
        oneday.start(self.root, self.now, WHO)
        self.assertNotIn("began without", oneday.says(self.plan()))

    def test_a_day_that_goes_on_keeps_its_signatures_and_a_new_one_does_not(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("trials")
        self.later(24 * 60 - 300)
        self.assertTrue(self.step("review")["done"])
        self.assertIn('start-day by="FIRST LAST" goes_on=true', oneday.says(self.plan()))
        with self.assertRaisesRegex(ValueError, "has nobody touched the robot since.*goes_on=true.*goes_on=false"):       # one plain word must not decide it
            oneday.start(self.root, self.now, WHO)
        oneday.start(self.root, self.now, WHO, goes_on=False)
        self.assertFalse(self.step("review")["done"])
        oneday.start(self.root, self.now, WHO, goes_on=True)
        self.assertTrue(self.step("review")["done"])

    def test_the_time_to_leave_goes_with_the_day(self):
        self.handed_over(stop_by=f"{(DAY + timedelta(hours=12)).astimezone():%H:%M}", standing=False)
        self.assertEqual(common.read(self.root / "watch" / "site.json"), {"hours": "always", "settled_by": ["scale"]})
        self.assertIn("Another site", oneday.says(self.plan()))

    def test_a_time_to_leave_that_nobody_confirmed_today_is_only_a_setting(self):
        self.station(settled_by=["scale"], stop_by=f"{(DAY + timedelta(hours=12)).astimezone():%H:%M}")
        self.begin()
        self.assertIn("Ask the site whether that is right for today", oneday.says(self.plan()))
        self.do("meet")
        self.assertIn("You must be out by", oneday.says(self.plan()))

    def test_a_day_cannot_go_on_for_weeks(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("trials")
        self.later(6 * 24 * 60)
        oneday.start(self.root, self.now, WHO, goes_on=True)
        oneday.tick_off(self.root, self.now, "robot", WHO, NOTES["robot"])
        self.assertTrue(self.step("arm")["done"])
        self.later(2 * 24 * 60)
        self.assertNotIn("goes_on=true", oneday.says(self.plan()))
        with self.assertRaisesRegex(ValueError, "Begin a new one"):
            oneday.start(self.root, self.now, WHO, goes_on=True)


class Standing(Cell):
    """The robot already stands where it will work."""
    LEFT = ["cameras", "arm", "walk", "first", "bad", "trials", "work", "drills", "handover"]

    def here(self, *listed, **site):
        self.write("jobs/boxes.json", {"title": "Boxes into the bin", "test": "leave one box beside the bin"})
        self.write("watch/site.json", {"hours": "always", "standing": True, **site})
        self.list = [name for name, _ in listed]
        if listed:
            self.write("watch/cameras.json", [{"id": name, "view": name, "mount": mount, "picture": {"from": "file", "path": "a.png"}} for name, mount in listed])
        self.now = DAY - timedelta(hours=2)
        self.look(equipment={"robot": "UR5e", "tool": "gripper", "sdk": "5.22"})
        self.answered()
        for name in ("permission", "review"):
            oneday.tick_off(self.root, self.now, name, WHO, NOTES[name], True)

    def test_it_is_asked_first_until_somebody_has_said(self):
        for site in (None, {"hours": "always"}):
            if site:
                self.write("watch/site.json", site)
            said = oneday.says(self.plan()).splitlines()
            self.assertEqual(said[0], "Does the robot already stand where it will work?")
            self.assertIn("""save site standing=true""", said[1])
            self.assertIn('start-day by="FIRST LAST"', said[2])
        for answer in (True, False):
            self.write("watch/site.json", {"standing": answer})
            self.assertTrue(oneday.says(self.plan()).startswith("Before the day at the site."))
            self.assertIn('start-day by="FIRST LAST"', oneday.says(self.plan()))
        self.write("watch/site.json", {})
        self.begin()
        self.assertNotIn("Does the robot already stand", oneday.says(self.plan()))

    def test_what_it_does_not_need(self):
        self.here(settled_by=["person"])
        self.assertEqual({one["id"] for one in self.plan()["steps"] if one["done"] == "not needed" and "already stands" in one["how"]}, set(oneday.STANDS))
        self.assertIsNone(self.plan()["now"])
        self.begin()
        with self.assertRaisesRegex(ValueError, "The robot already stands where it will work"):
            oneday.tick_off(self.root, self.now, "power", WHO)
        self.assertNotIn("began without", oneday.says(self.plan()))

    def test_a_whole_day(self):
        self.here(("overhead", "fixed"))
        self.begin()
        done = []
        while self.plan()["stage"] == "day":
            if not self.plan()["now"]:
                self.answered()
            done.append(self.plan()["now"]["id"])
            self.do(done[-1])
            self.assertEqual(self.plan()["late_s"], 0, done)
        self.assertEqual(done, self.LEFT)
        self.assertLess((self.now - DAY).total_seconds(), 7 * 3600)
        self.assertTrue(self.plan()["ready"], self.plan()["why not"])

    def test_what_was_shown_there_within_a_day_counts(self):
        self.here(settled_by=["person"])
        self.later(5)
        self.look(arm=True)
        self.assertIn("Already shown at the robot, and it counts if the day begins within a day: the arm check.",
                      oneday.says(self.plan()))
        self.assertFalse(self.plan()["ready"])
        self.begin()
        self.assertEqual([one["id"] for one in self.plan()["steps"] if one["stage"] == "day" and one["done"] is True], ["call", "arm"])
        self.assertEqual(self.plan()["now"]["id"], "walk")
        self.assertEqual(self.plan()["late_s"], 0)

    def test_what_was_shown_longer_ago_or_before_a_change_does_not(self):
        self.here(settled_by=["person"])
        self.now = DAY - timedelta(hours=25)
        self.look(arm=True)
        self.begin()
        self.assertFalse(self.step("arm")["done"])
        self.now = DAY - timedelta(hours=1)

    def test_a_second_day_in_the_same_place_keeps_what_was_shown_within_a_day(self):
        self.here(settled_by=["person"])
        self.begin()
        self.until("arm")
        self.later(20 * 60)
        oneday.start(self.root, self.now, WHO, goes_on=False)
        self.assertEqual([self.step(name)["done"] for name in ("permission", "review", "arm")], [True] * 3)

    def test_a_day_to_which_the_robot_was_brought_may_have_been_elsewhere(self):
        self.station(settled_by=["person"])
        self.begin()
        self.until("arm")
        self.write("watch/site.json", {"hours": "always", "standing": True, "settled_by": ["person"]})
        self.later(20 * 60)
        oneday.start(self.root, self.now, WHO, goes_on=False)
        self.assertEqual([self.step(name)["done"] for name in ("permission", "review", "arm")], [False] * 3)

    def test_a_day_with_only_an_arm_check_can_go_on(self):
        self.here(settled_by=["person"])
        self.begin()
        self.do("arm")
        self.later(3 * 24 * 60)
        self.assertIn("goes_on=true", oneday.says(self.plan()))
        oneday.start(self.root, self.now, WHO, goes_on=True)
        self.assertTrue(self.step("arm")["done"])

    def test_a_review_is_for_the_tool_that_was_there(self):
        for tool, signed in (("Vacuum VG10", False), ("a Robotiq gripper", True)):          # a fuller name is no other tool
            with self.subTest(tool):
                self.setUp()
                self.here(settled_by=["person"])
                self.later(60)
                setups.change(self.root, self.now, {"tool": tool}, WHO)
                self.assertEqual(self.step("review")["done"], signed)

    def test_a_stop_failure_reported_before_the_day_is_said(self):
        self.here(settled_by=["person"])
        rounds.by_hand(self.root, self.now, "stop button", rounds.FAILED, WHO, "it ran on")
        self.assertIn("Stop control failure reported", oneday.says(self.plan()))

    def test_saying_it_in_the_middle_of_a_day_brings_nothing_back(self):
        self.station(settled_by=["scale"])
        self.now = DAY - timedelta(hours=3)
        self.look(arm=True)                                  # at home, last night
        self.begin()
        self.until("meet")
        self.write("watch/site.json", {"hours": "always", "settled_by": ["scale"], "standing": True})
        self.assertFalse(self.step("arm")["done"])
        self.assertEqual(self.plan()["now"]["id"], "arm")

    def test_the_next_place_is_asked_about_anew(self):
        self.here(settled_by=["person"])
        self.begin()
        self.answered()
        self.until("handover")
        self.assertNotIn("standing", common.read(self.root / "watch" / "site.json"))
        self.assertTrue(self.plan()["ready"], self.plan()["why not"])
        self.later(60)
        self.watch()
        oneday.start(self.root, self.now, WHO)
        plan = self.plan()
        self.assertEqual([one["id"] for one in plan["steps"] if one["stage"] == "day" and one["done"] is True], ["watch"])
        self.assertFalse(any("already stands" in one["how"] for one in plan["steps"]))
        self.assertEqual(plan["now"]["id"], "meet")

    def test_the_words_fit_a_robot_that_was_not_brought(self):
        self.here(("overhead", "fixed"), ("wrist", "arm"))
        self.begin()
        while self.plan()["now"]:
            step = self.plan()["now"]
            self.assertNotRegex(" ".join([step["say"], step["meanwhile"] or ""]), r"\bhome\b", step["id"])
            if step["id"] == "walk":
                self.assertIn("Push the robot's base by hand", step["say"])
            self.do(step["id"])


if __name__ == "__main__":
    unittest.main()
