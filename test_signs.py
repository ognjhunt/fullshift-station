"""Which signs become an incident, and what proves that one is over. Minute by minute, with a clock that is only a number."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import incidents
import proof
import signs
from common import moment, stamp
from kinds import CHECKS, KINDS, OVER_ALREADY

T = datetime(2026, 12, 24, 5, 0, tzinfo=timezone.utc)


def at(minutes):
    return T + timedelta(minutes=minutes)


def sign(kind, on, minute, part=None, **more):
    return dict({"kind": kind, "part": part, "on": on, "at": stamp(at(minute)), "seen": f"{kind} {part}", "last_good": None,
                 "evidence": [], "numbers": {}}, **more)


class Cell(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.root, self.memory = Path(place.name), {}

    def take(self, minute, *given, **more):
        return signs.settle(self.root, list(given), at(minute), self.memory, **more)

    def see(self, kind, on, minutes, *parts, last_good=None, **more):
        """The same answer for each of these parts, minute after minute. Says which incidents that opened or brought back."""
        good, out = None if last_good is None else stamp(at(last_good)), []
        for minute in minutes:
            out += self.take(minute, *(sign(kind, on, minute, part, last_good=good) for part in parts or (None,)), **more)
        return out

    def add(self, name, event, minute, who="person", **more):
        return incidents.add(self.root, name, event, at(minute), who=who, by="Sam", **more)

    def open(self):
        """What is open, as {kind: incident}."""
        return {one["kind"]: one for one in incidents.every(self.root, still_open=True)}

    def over(self, name, minute, event="released", **more):
        """Everything is shown and the incident is closed, by a person where it takes one."""
        self.add(name, "fixed", minute, what="put right")
        for check in incidents.load(self.root, name)["missing"]:
            self.add(name, "check", minute, check=check, passed=True)
        if not incidents.load(self.root, name)["closed"]:
            self.add(name, "released", minute, person="sam")


class Signs(Cell):
    def test_one_bad_picture_is_not_trouble(self):
        self.see("camera_dark", True, [0], "side")
        self.see("camera_dark", False, range(1, 5), "side")
        self.assertEqual(incidents.every(self.root), [])

    def test_what_lasts_is_one_incident_however_often_it_is_seen(self):
        self.assertEqual(self.see("camera_dark", True, range(0, 2), "side", last_good=-1), [])
        self.assertEqual(len(self.see("camera_dark", True, range(2, 30), "side", last_good=1)), 1)
        self.assertEqual(self.open()["camera_dark"]["last_good"], stamp(at(-1)))      # from before the first bad look, not a later one

    def test_what_began_again_just_before_the_release_is_news(self):
        self.see("camera_moved", True, range(0, 8), "side", last_good=-1)
        name = self.open()["camera_moved"]["id"]
        self.add(name, "fixed", 8, what="put it back")
        self.see("camera_moved", False, range(9, 20), "side")
        for check in incidents.load(self.root, name)["missing"]:
            self.add(name, "check", 12, check=check, passed=True)
        self.see("camera_moved", True, [20], "side", last_good=19)
        self.add(name, "released", 20.5, person="sam")       # nobody had seen it yet
        self.see("camera_moved", True, range(21, 30), "side", last_good=19)
        now = self.open()["camera_moved"]
        self.assertEqual((now["id"], now["last_good"]), (name, stamp(at(19))))

    def test_what_comes_and_goes_holds_no_work_from_when_it_was_shown_to_be_over(self):
        for number in range(8):
            first = number * 14
            self.see("camera_missing", True, range(first, first + 5), "side", last_good=first - 1)
            self.see("camera_missing", False, range(first + 5, first + 14), "side")
            for one in incidents.every(self.root, still_open=True):
                self.over(one["id"], first + 8)
        held = incidents.held(self.root)
        between = [first * 14 + minute for first in range(8) for minute in (9, 10, 11)]
        self.assertEqual([minute for minute in between if incidents.is_held(held, at(minute))], [])

    def test_what_nobody_could_check_opens_nothing_and_closes_nothing(self):
        self.see("camera_dark", None, range(0, 9), "side")
        self.assertEqual(incidents.every(self.root), [])
        self.see("camera_dark", True, range(9, 12), "side")
        self.see("camera_dark", None, range(12, 40), "side")
        self.assertEqual(self.open()["camera_dark"]["step"], "noticed")

    def test_what_clears_by_itself_is_said_to_and_still_has_to_be_proved(self):
        self.see("camera_dark", True, range(0, 3), "side")
        self.see("camera_dark", False, [3], "side")
        self.assertEqual(self.open()["camera_dark"]["step"], "noticed")
        self.see("camera_dark", False, [4], "side")
        one = self.open()["camera_dark"]
        self.assertEqual((one["step"], one["fixed"]["who"], one["missing"]), ("checking", "station", ["fresh picture"]))

    def test_what_comes_and_goes_is_as_real_as_what_stays(self):
        for minute in range(0, 8):                                                  # a loose plug: never gone for long enough by itself
            self.see("camera_missing", minute % 2 == 0, [minute], "wrist")
        self.assertIn("come and gone 4 times", self.open()["camera_missing"]["seen"])
        self.see("camera_missing", False, range(8, 16), "wrist")
        self.assertIsNone(self.open()["camera_missing"]["fixed"])                   # it looked healed three times before
        self.see("camera_missing", False, range(16, 19), "wrist")
        self.assertTrue(self.open()["camera_missing"]["fixed"])

    def test_when_every_fixed_camera_moves_at_once_it_was_the_bench(self):
        both = {"fixed_cameras": ("side", "top")}
        for kind, cause in (("camera_moved", "bench_moved"), ("camera_dark", "lights_out")):
            with self.subTest(kind):
                self.see(kind, True, range(0, 3), "side", "top", **both)
                self.assertIn(cause, self.open())
                self.assertNotIn(kind, self.open())

    def test_pictures_of_another_size_are_no_moved_bench(self):
        for minute in range(0, 3):
            self.take(minute, *(sign("camera_moved", True, minute, part, seen="It is now 640 by 480.", numbers={"wide": 640, "high": 480})
                                for part in ("side", "top")), fixed_cameras=("side", "top"))
        self.assertEqual({(one["kind"], one["seen"]) for one in incidents.every(self.root)}, {("camera_moved", "It is now 640 by 480.")})

    def test_when_one_camera_moves_or_only_the_one_on_the_arm_it_was_that_camera(self):
        both = {"fixed_cameras": ("side", "top")}
        for minute in range(0, 3):
            self.take(minute, *(sign("camera_moved", part != "top", minute, part) for part in ("side", "top", "wrist")), **both)
        self.assertEqual(sorted(one["part"] for one in incidents.every(self.root)), ["side", "wrist"])

    def test_one_cause_is_one_incident_whichever_is_seen_first(self):
        self.see("camera_missing", True, range(0, 3), "side", "top", "wrist", last_good=-1)
        self.assertEqual(len(incidents.every(self.root, still_open=True)), 3)
        cut = incidents.open_incident(self.root, "power_cut", at(4), "It is dark everywhere.", who="person", by="Ana")
        self.assertEqual(self.take(4), [cut])
        self.see("robot_silent", True, range(4, 9), "arm")
        self.assertEqual(list(self.open()), ["power_cut"])
        self.assertEqual(self.open()["power_cut"]["last_good"], stamp(at(-1)))
        self.assertIn("robot_silent", [one["kind"] for one in self.open()["power_cut"]["also"]])

    def test_a_moved_bench_explains_the_misses_that_were_noticed_before_it(self):
        self.see("failing_run", True, range(0, 2))
        self.see("camera_moved", True, range(1, 4), "side", "top", fixed_cameras=("side", "top"))
        self.assertEqual(list(self.open()), ["bench_moved"])

    def test_the_same_trouble_within_half_an_hour_is_the_same_incident(self):
        name, = self.see("camera_dark", True, range(0, 3), "side")
        self.see("camera_dark", False, range(3, 6), "side")
        self.add(name, "check", 6, who="station", check="fresh picture", passed=True)
        self.assertEqual(self.open(), {})
        self.assertEqual(self.see("camera_dark", True, range(20, 23), "side"), [name])
        self.assertEqual((self.open()["camera_dark"]["again"], self.open()["camera_dark"]["step"]), (1, "noticed"))
        self.over(name, 25)
        self.see("camera_dark", False, range(25, 27), "side")
        self.assertNotIn(name, self.see("camera_dark", True, range(60, 63), "side"))
        self.assertEqual(len(incidents.every(self.root)), 2)

    def test_what_a_person_called_nothing_stays_quiet_until_it_has_gone_away_once(self):
        name, = self.see("camera_blocked", True, range(0, 5), "side")
        self.add(name, "false alarm", 6, person="ana", why="that box belongs there")
        self.assertEqual(self.see("camera_blocked", True, range(7, 90), "side"), [])
        self.see("camera_blocked", False, [90], "side")
        self.assertEqual(len(self.see("camera_blocked", True, range(91, 96), "side")), 1)

    def test_what_was_called_nothing_hides_no_other_trouble(self):
        """Both had become one bench that moved. A person says the bench did not move. The stopped robot is still real."""
        self.see("camera_moved", True, range(0, 3), "side", "top", fixed_cameras=("side", "top"))
        name = self.open()["bench_moved"]["id"]
        self.see("failing_run", True, range(3, 6))
        self.add(name, "false alarm", 6, person="ana", why="somebody leaned on it")
        opened = self.see("failing_run", True, range(7, 12))
        self.assertEqual(([one["kind"] for one in incidents.every(self.root, still_open=True)], len(opened)), (["failing_run"], 1))
        self.see("camera_moved", True, range(12, 20), "side", "top", fixed_cameras=("side", "top"))
        self.assertNotIn("bench_moved", self.open())         # that is what was said to be nothing

    def test_a_camera_that_had_moved_before_the_bench_is_still_moved_when_nothing_is_wrong_with_the_bench(self):
        fixed = {"fixed_cameras": ("side", "top")}
        self.see("camera_moved", True, range(0, 30), "side", **fixed)
        self.see("camera_moved", True, range(30, 34), "side", "top", **fixed)
        self.assertEqual(list(self.open()), ["bench_moved"])
        self.add(self.open()["bench_moved"]["id"], "false alarm", 34, person="ana", why="it stands on its marks")
        self.assertTrue(incidents.is_held(incidents.held(self.root), at(20)))
        name, = self.see("camera_moved", True, range(35, 60), "side", "top", **fixed)
        self.assertEqual({kind: (one["id"], one["part"]) for kind, one in self.open().items()}, {"camera_moved": (name, "side")})

    def test_what_happened_to_every_camera_is_said_as_it_was(self):
        for kind, says in (("camera_dark", "went dark at about the same time"), ("camera_moved", "sees the same scene in another place")):
            self.setUp()
            self.see(kind, True, range(0, 4), "side", "top", fixed_cameras=["side", "top"])
            self.assertIn(says, next(iter(self.open().values()))["seen"])

    def test_trouble_that_comes_back_takes_its_own_last_good_moment(self):
        self.see("camera_dark", True, range(0, 4), "side", last_good=-1)
        self.over(self.open()["camera_dark"]["id"], 5)
        self.see("camera_dark", False, range(6, 15), "side")
        self.see("camera_dark", True, range(15, 19), "side", last_good=14)
        one = self.open()["camera_dark"]
        self.assertEqual((one["again"], one["last_good"], one["seen"]), (1, stamp(at(14)), "camera_dark side"))
        self.assertIsNone(incidents.is_held(incidents.held(self.root), at(12)))

    def test_the_bench_moved_when_the_first_camera_saw_it_whichever_is_looked_at_last(self):
        for order in (("side", "top"), ("top", "side")):
            with self.subTest(order):
                self.setUp()
                for minute in range(0, 6):
                    self.take(minute, *(sign("camera_moved", True, minute, part, last_good=stamp(at({"side": -20, "top": -2}[part])))
                                        for part in order), fixed_cameras=("side", "top"))
                self.assertEqual(incidents.held(self.root)[0][0], at(-20))

    def test_a_fault_nobody_knows_the_beginning_of_is_held_from_its_first_look(self):
        self.see("camera_moved", True, range(0, 4), "side")
        one = self.open()["camera_moved"]
        self.assertEqual((one["last_good"], one["doubt"]), (None, stamp(at(0))))
        self.assertLess(one["doubt"], one["opened"])

    def test_a_watch_that_lost_its_memory_does_not_open_old_things_again(self):
        change = lambda minute: sign("changed", True, minute, "arm", at=stamp(at(0)), once=True)
        name, = self.take(0, change(0))
        self.over(name, 5)
        self.memory = {}                                     # state.json was damaged. The log is read again from its beginning
        self.assertEqual((self.take(60, change(60)), len(incidents.every(self.root))), ([], 1))
        self.assertEqual(len(self.take(61, sign("changed", True, 61, "arm", at=stamp(at(50)), once=True))), 1)

    def test_a_fix_gets_two_minutes_before_a_sign_that_is_still_there_counts_against_it(self):
        name, = self.see("camera_moved", True, range(0, 3), "side")
        self.add(name, "fixed", 4, what="tightened it")
        self.see("camera_moved", True, [5, 6], "side")
        self.assertEqual(self.open()["camera_moved"]["step"], "checking")
        self.assertEqual(self.see("camera_moved", True, [7], "side"), [name])
        self.assertEqual((self.open()["camera_moved"]["step"], self.open()["camera_moved"]["failed_fixes"]), ("noticed", 1))

    def test_off_shift_only_what_matters_at_any_hour_is_news(self):
        self.see("camera_dark", True, range(0, 9), "side", watching=False)
        self.see("robot_silent", True, range(0, 9), "arm", watching=False)
        self.assertEqual(self.open(), {})
        self.see("disk_low", True, range(0, 12), watching=False)
        self.take(12, sign("smoke_or_fire", True, 12, once=True), watching=False)
        self.assertEqual(sorted(self.open()), ["disk_low", "smoke_or_fire"])

    def test_a_clock_that_runs_ahead_does_not_stop_everything(self):
        """A robot's own time may be minutes ahead of ours. What it last called good is then no moment at all, and never a crash."""
        self.see("robot_stopped", True, range(0, 3), "arm", last_good=60)
        self.assertEqual(list(self.open()), ["robot_stopped"])

    def test_what_is_over_by_the_time_it_is_heard_of_can_always_be_proved(self):
        """A computer that sleeps twice, a second update. Its record must never wait for somebody to say "fixed": nothing is broken."""
        for kind in OVER_ALREADY:
            for gap, close in ((3, False), (10, True)):                             # again while it is open, and again just after it closed
                with self.subTest(kind, gap=gap):
                    self.setUp()
                    name, = self.take(0, sign(kind, True, 0, once=True))
                    self.assertEqual(self.open()[kind]["step"], "checking")
                    if close:
                        self.over(name, 2)
                    self.take(gap, sign(kind, True, gap, once=True))
                    self.take(gap + 1)
                    one, = incidents.every(self.root, still_open=True)
                    self.assertTrue(one["fixed"] and moment(one["fixed"]["at"]) >= at(gap), one["step"])

    def test_such_a_thing_told_by_a_person_can_be_proved_as_well(self):
        name = incidents.open_incident(self.root, "job_changed", at(0), "Two in a bag from now on.", who="person", by="Ana")
        self.take(1)
        self.assertEqual(incidents.load(self.root, name)["step"], "checking")


class Proof(unittest.TestCase):
    """Fresh evidence, or nothing. Every case has a fix at minute 0; evidence is given by the minute it was made."""

    def incident(self, kind, part=None, fixed=0, cause=None, reason=None):
        needs = incidents.needs(kind, reason)
        return {"kind": kind, "part": part, "reason": reason, "level": KINDS[kind]["level"], "opened": stamp(at(-60)), "cause": cause,
                "needs": needs, "missing": needs, "fixed": None if fixed is None else {"at": stamp(at(fixed))}}

    def seen(self, minute, on=(), result="delivered", **more):
        """A station where everything that can be seen was seen once more at `minute` and a little later."""
        off = [kind for kind in ("camera_missing", "camera_frozen", "camera_dark", "camera_moved") if kind not in on]
        look = lambda when: {"at": stamp(at(when)), "on": list(on), "off": off}
        unit = lambda kind, result: {"kind": kind, "result": result, "started": at(minute), "ended": at(minute + 0.5)}
        return dict({"looks": {"side": [look(minute), look(minute + 0.5)]}, "approved": {"side": stamp(at(-600))}, "fixed cameras": ["side"],
                     "robot": {"at": stamp(at(minute)), "state": "running", "fresh": True}, "robot well since": stamp(at(minute)),
                     "started": [stamp(at(minute))], "setup": None, "clear": [stamp(at(minute))],
                     "units": [unit("work", result), unit("rehearsal", result), unit("test", "not delivered")],
                     "agent well at": stamp(at(minute)), "answered": {"sam": stamp(at(minute))}}, **more)

    def look(self, check, seen, now=5, **more):
        one = dict(self.incident("camera_moved", "side", **more), needs=[check], missing=[check])
        return [passed for _, passed, _ in proof.look_for(one, seen, at(now))]

    def test_evidence_from_before_the_fix_never_counts(self):
        timeless = ("cause written down", "versions written down")                  # these are about the trouble, not about the station since
        for check in proof.PROOFS:
            if check not in timeless:
                with self.subTest(check):
                    old = dict(self.seen(-2), **{"robot well since": None, "clear": [None]})        # for these two see the next test
                    self.assertEqual(self.look(check, old), [])
                    self.assertEqual(self.look(check, self.seen(1)), [True])
                    self.assertEqual(self.look(check, self.seen(1), fixed=None), [])  # and nothing is proved before anybody fixed it

    def test_a_robot_that_nobody_can_read_is_shown_to_run_by_what_it_finishes(self):
        unheard = dict(robot={"fresh": False}, started=[])
        self.assertEqual(self.look("running again", self.seen(1, **unheard)), [True])
        late = {"kind": "work", "result": "delivered", "started": at(-3), "ended": at(1)}                # begun before the trouble, and only written off after it
        self.assertEqual(self.look("running again", self.seen(1, units=[late], **unheard)), [])

    def test_what_was_well_all_along_is_timed_from_the_fix(self):
        well = self.seen(-60)
        for check, minutes in (("robot answers", 1.5), ("source reads", 0.5), ("back online", 0.5), ("review clear", 0.5)):
            with self.subTest(check):
                self.assertEqual(self.look(check, well, now=minutes - 0.1), [])
                self.assertEqual(self.look(check, well, now=minutes), [True])
        self.assertEqual(self.look("robot answers", dict(well, robot={"fresh": False})), [])
        for clear in ([], [stamp(at(-60)), None]):                                  # nothing was ever read, or one of two is still wrong
            self.assertEqual(self.look("source reads", dict(well, clear=clear)), [])

    def test_one_new_picture_or_a_dark_one_proves_nothing(self):
        seen = self.seen(1)
        self.assertEqual(self.look("fresh picture", self.seen(1, on=["camera_dark"])), [])
        self.assertEqual(self.look("fresh picture", dict(seen, looks={"side": seen["looks"]["side"][:1]})), [])
        self.assertEqual(self.look("fresh picture", dict(seen, looks={})), [])
        cannot_tell = {"side": [dict(one, off=["camera_missing"]) for one in seen["looks"]["side"]]}
        self.assertEqual(self.look("same view", dict(seen, looks=cannot_tell)), [])

    def test_an_old_picture_is_no_new_one(self):
        """The robot stands still after a fix, and its software has saved nothing since."""
        seen = self.seen(3)
        for change, passed in (({"age_s": 600}, []), ({"off": ["camera_missing"]}, []), ({"age_s": 60}, [True])):
            with self.subTest(change):                       # from before the fix, or perhaps stuck, or really new
                now = dict(seen, looks={"side": [dict(one, **change) for one in seen["looks"]["side"]]})
                self.assertEqual((self.look("fresh picture", now), self.look("same view", now)), (passed, passed))

    def test_a_camera_that_cannot_show_that_it_moved_needs_a_new_approval(self):
        def look(approved, **change):
            seen = self.seen(3, approved={"side": stamp(at(approved))}, blind=["side"])
            seen["looks"]["side"] = [dict(one, **{"off": ["camera_missing", "camera_frozen"], **change}) for one in seen["looks"]["side"]]
            return self.look("same view", dict(seen, **{"fixed cameras": []}))
        self.assertEqual(look(-600), [])                                           # approved long before it happened
        self.assertEqual((look(-1), look(2)), ([True], [True]))
        self.assertEqual((look(-1, on=["camera_moved"]), look(-1, on=["camera_blocked"]), look(4)), ([], [], []))

    def test_a_new_view_counts_from_when_it_was_approved(self):
        self.assertEqual(self.look("same view", self.seen(1, approved={"side": stamp(at(4))})), [])
        self.assertEqual(self.look("same view", self.seen(5, approved={"side": stamp(at(4))}), now=7), [True])

    def test_the_first_unit_after_the_fix_decides(self):
        self.assertEqual(self.look("next unit good", self.seen(1, result="not delivered")), [False])
        self.assertEqual(self.look("next unit good", self.seen(1, result="cannot tell")), [])
        missed = [{"kind": "test", "result": "delivered", "started": at(1), "ended": at(2)}]
        self.assertEqual(self.look("bad case", dict(self.seen(1), units=missed)), [False])
        half = [{"kind": "work", "result": "delivered", "started": at(-1), "ended": at(1)}]
        self.assertEqual(self.look("next unit good", dict(self.seen(1), units=half)), [])       # begun before it was put right

    def test_a_cause_needs_a_person_after_a_stop_that_protects_people(self):
        told = lambda who, cause="a tall box", basis="seen directly": {"who": who, "by": who, "cause": cause, "basis": basis}
        for reason, cause, passed in ((None, told("agent"), [True]), (None, told("agent", basis="a guess"), []),
                                      (None, told("agent", "cannot tell"), []), (None, None, []),
                                      ("protective_stop", told("agent"), []), ("protective_stop", told("person"), [True])):
            with self.subTest(reason, cause=cause):
                self.assertEqual(self.look("cause written down", self.seen(1), reason=reason, cause=cause), passed)

    def test_a_change_is_written_down_when_a_new_version_is(self):
        setup = lambda minute, to: {"id": "s2", "at": stamp(at(minute)), "changed": {"policy": {"from": "v1", "to": to}}}
        given = [setup(-60, "v2"), setup(-60, None), setup(-600, "v2"), None]
        self.assertEqual([self.look("versions written down", dict(self.seen(1), setup=one)) for one in given],
                         [[True], [], [], []])

    def test_a_station_is_asked_only_for_what_it_can_show_and_a_person_for_the_rest(self):
        for cameras, robot, work, gone in (
                ([], False, False, {"fresh picture", "same view", "robot answers", "running again", "next unit good"}),
                ([{"id": "wrist", "marks": 0}], True, True, {"same view"}), ([{"id": "side", "marks": 9}], True, True, set())):
            able = proof.able(cameras, robot, work)
            self.assertEqual(set(CHECKS) - able, gone)
            self.assertLessEqual(set(proof.A_PERSON), able)


if __name__ == "__main__":
    unittest.main()
