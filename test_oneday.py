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
import oneday
import rounds
import setups
from common import stamp
from picture import write_png
from test_view import scene

DAY = datetime(2026, 12, 24, 8, 0, tzinfo=timezone.utc)
WHO = "Ana Silva"
NOTES = {"stop": "it stopped and stayed so", "walk": "Bo Lind, shift manager, signed", "drills": "Bo restarted it, all fine",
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

    def look(self, job="boxes", arm=None, arm_by=WHO):
        self.saved += 1
        name = f"station-{self.now:%Y%m%dT%H%M%SZ}-{self.saved}"
        check = {} if arm is None else {"arm_check": {"passed": arm, "note": "six small moves", "by": arm_by}}
        self.write(f"records/{name}/station.json", {"id": name, "recorded_utc": stamp(self.now), "job": {"id": job}, **check})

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
            oneday.tick_off(self.root, self.now, name, WHO, NOTES.get(name, ""))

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
                oneday.tick_off(self.root, self.now, name, WHO, NOTES.get(name, ""))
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
        self.assertEqual({step["id"] for step in oneday.STEPS if step["never"]}, {"permission", "review", "stop", "call", "arm", "walk", "bad"})
        for name in ("permission", "review", "stop", "arm", "walk", "bad"):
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
            oneday.tick_off(self.root, self.now, "review", WHO)

    def test_not_in_the_wrong_order(self):
        self.station(settled_by=["scale"])
        self.begin()
        with self.assertRaisesRegex(ValueError, "First: Meet the site"):
            oneday.tick_off(self.root, self.now, "stop", WHO, NOTES["stop"])

    def test_a_stop_button_that_an_agent_reported_was_not_pressed(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("power")
        rounds.by_hand(self.root, self.now, "stop button", rounds.PASSED, "agent", "it worked")
        self.assertFalse(self.step("stop")["done"])
        oneday.tick_off(self.root, self.now, "stop", WHO, NOTES["stop"])
        self.assertTrue(self.step("stop")["done"])
        self.later(1)
        rounds.by_hand(self.root, self.now, "stop button", rounds.FAILED, WHO, "it ran on")
        plan = self.plan()
        self.assertEqual((plan["now"]["id"], plan["now"]["wrong"]), ("stop", True))
        self.assertIn("switch the power off", oneday.says(plan))

    def test_what_is_not_right_is_open(self):
        self.station(settled_by=["scale"])
        self.begin()
        self.until("stop")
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
        self.station(("wrist", "arm"))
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
        for name in ("meet", "unload", "fix", "power", "stop", "walk"):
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
        oneday.tick_off(self.root, self.now, "permission", WHO, "Bo Lind, just now")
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

    def test_the_restart_that_is_tried_stops_the_watch_and_can_still_be_said(self):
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
        self.assertEqual([one["id"] for one in self.plan()["steps"] if one["again"]], ["arm", "first", "bad", "trials"])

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
        self.station(("overhead", "fixed"))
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
        plan = self.plan()
        self.assertEqual((plan["now"]["id"], plan["now"]["again"], plan["ready"]), ("arm", True, False))
        self.assertIn("gripper -> another gripper", plan["now"]["how"])
        self.assertEqual([one["id"] for one in plan["steps"] if one["again"]], ["arm", "first", "bad", "trials"])
        self.later(5)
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
        for name, damage in (("watch/cameras.json", "{ half"), ("watch/site.json", "{ half"), ("watch/setups.jsonl", "{ half"), ("watch/checks.jsonl", "[]"),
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
        self.station(settled_by=["scale"], stop_by=self.local(5.75))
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
        oneday.start(self.root, self.now, WHO)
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


if __name__ == "__main__":
    unittest.main()
