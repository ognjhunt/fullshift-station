"""The numbers of a shift. People are paid by them, so what is not known has to say so and no second or unit may be counted twice."""
import random
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import incidents
import setups
import work
from common import stamp

T = datetime(2026, 12, 24, 5, 0, tzinfo=timezone.utc)
NIGHT = T + timedelta(hours=8)


def at(minutes):
    return T + timedelta(minutes=minutes)


def unit(minute, result="delivered", takes=1.0, **more):
    return dict({"result": result, "started": at(minute), "ended": at(minute + takes)}, **more)


def says_running(first, last, state="running"):
    return [(at(first) + timedelta(seconds=30 * n), state) for n in range(int((last - first) * 2))]


def trouble(kind, first, last=None, why="released", help_="none", level="now"):
    return {"kind": kind, "level": level, "opened": stamp(at(first)), "closed": None if last is None else stamp(at(last)),
            "why": None if last is None else why, "help": help_}


def back_again(kind, *times, level="now"):
    """Trouble that was over and came back: open during each of these."""
    *before, (first, last) = times
    return dict(trouble(kind, times[0][0], last, level=level), since=stamp(at(first)), spells=[(stamp(at(a)), stamp(at(b))) for a, b in before])


def helping(first, last=None, where="at the robot"):
    lines = [{"event": "help", "on": True, "at": stamp(at(first)), "where": where}]
    return lines if last is None else lines + [{"event": "help", "on": False, "at": stamp(at(last))}]


def shift(samples=(), units=(), events=(), troubles=(), planned=(), now=NIGHT, **more):
    return work.shift(T, NIGHT, now, list(samples), list(units), list(events), list(troubles), planned, **more)


class Time(unittest.TestCase):
    def test_every_second_of_any_night_is_in_exactly_one_state(self):
        """Gaps, repeats, odd words, two stops at once, breaks that overlap: the seconds add up to the shift, always."""
        dice = random.Random(2026)
        for number in range(150):
            length = dice.randint(1, 9 * 3600)
            end, cursor, samples = T + timedelta(seconds=length), -200.0, []
            while cursor < length + 200:
                samples.append((T + timedelta(seconds=cursor), dice.choice([*work.WORDS, "paused", ""])))
                cursor += dice.choice((0, 0.4, 10, 30, 89.999999, 90, 91, dice.expovariate(1 / 300)))
            dice.shuffle(samples)
            stretch = lambda: sorted(T + timedelta(seconds=dice.uniform(-500, length + 500)) for _ in range(2))
            planned = [tuple(stretch()) for _ in range(dice.randint(0, 4))]
            kind = lambda: dice.choice(("out_of_supplies", "robot_stopped", "camera_dark", "person_in_area"))
            waits = [dict(trouble(kind(), 0), opened=stamp(a), closed=dice.choice((None, stamp(b))))
                     for a, b in (stretch() for _ in range(dice.randint(0, 5)))]
            facts = work.shift(T, end, end, samples, [], [], waits, planned)
            with self.subTest(number):
                self.assertEqual(sum(facts["seconds"].values()), length)
                self.assertGreaterEqual(min(facts["seconds"].values()), 0)
                self.assertLessEqual(sum(facts["stopped by"].values()), length)

    def test_each_second_is_what_the_robot_last_said_and_not_known_after_ninety(self):
        samples = [(at(0), "running"), (at(1), "running"), (at(5), "fault"), (at(5.5), "idle")]
        self.assertEqual({state: seconds for state, seconds in work.time_of(samples, T, at(10)).items() if seconds},
                         {"working": 150, "stopped": 30, "idle": 90, "not known": 330})

    def test_a_break_agreed_beforehand_is_taken_out_of_the_hours(self):
        facts = shift(says_running(0, 480), [unit(n) for n in range(70)], planned=[(at(60), at(90)), (at(80), at(120))])
        self.assertEqual((facts["seconds"]["planned stop"], facts["seconds"]["working"]), (3600, 7 * 3600))
        self.assertEqual((facts["an hour"], facts["time working"]), (10.0, 1.0))

    def test_waiting_for_goods_is_the_site_and_never_the_robot(self):
        facts = shift(says_running(0, 60) + says_running(60, 480, "idle"), troubles=[trouble("out_of_supplies", 60, 90)])
        self.assertEqual((facts["seconds"]["waiting for the site"], facts["seconds"]["idle"]), (1800, 390 * 60))

    def test_a_second_with_two_troubles_is_counted_once(self):
        facts = shift(planned=[(at(0), at(10))],
                      troubles=[trouble("power_cut", 0, 60), trouble("robot_stopped", 30, 90), trouble("camera_dark", 80, 100)])
        self.assertEqual(facts["stopped by"], {"planned": 600, "site": 3000, "robot": 1800, "not known": 600})

    def test_the_time_between_two_times_of_the_same_trouble_is_nobodys_stop(self):
        """A robot that stopped at 1:00 for ten minutes and at 1:40 for twenty was stopped for half an hour, and not for an hour."""
        facts = shift(says_running(0, 480), troubles=[back_again("robot_stopped", (60, 70), (100, 120))])
        self.assertEqual((facts["stopped by"]["robot"], facts["back to work"]), (1800, {"middle": 900, "longest": 1200, "times": 2}))
        facts = shift(says_running(0, 480, "idle"), troubles=[back_again("out_of_supplies", (60, 70), (100, None))], now=at(110))
        self.assertEqual(facts["seconds"]["waiting for the site"], 1200)

    def test_a_shift_that_is_still_on_is_measured_up_to_now(self):
        self.assertEqual(sum(shift(now=at(7))["seconds"].values()), 420)
        with self.assertRaises(ValueError):
            shift(now=at(-1))


class Unknown(unittest.TestCase):
    """What nobody saw is not zero, and not good either."""

    def test_no_word_from_the_robot_is_not_an_idle_robot(self):
        facts = shift(units=[unit(1)], help_known=True)
        self.assertEqual((facts["seconds"]["not known"], facts["time working"]), (8 * 3600, None))
        self.assertIn("not known", "\n".join(work.says(facts)))
        self.assertTrue(any("no reading" in why for why in facts["unsure"]))

    def test_a_share_of_time_is_not_given_when_a_tenth_was_not_seen(self):
        self.assertIsNone(shift(says_running(0, 420))["time working"])
        self.assertEqual(shift(says_running(0, 460))["time working"], round((460 + 1) / 480, 4))      # the last word stands for 90 seconds

    def test_nobody_wrote_down_help_so_nothing_was_done_alone(self):
        facts = shift(units=[unit(n) for n in range(10)])
        self.assertEqual((facts["good alone"], facts["stepped in"]), (None, None))
        self.assertIn("Good alone: not known", work.says(facts))
        self.assertTrue(any("records help" in why for why in facts["unsure"]))

    def test_help_that_was_seen_once_is_at_least_that_much(self):
        facts = shift(troubles=[trouble("jam", 10, 20, help_="at the robot")])
        self.assertIn("Stepped in: 1 at the robot, at least", work.says(facts))

    def test_no_unit_seen_is_not_the_same_as_none_made(self):
        facts = shift(says_running(0, 480), help_known=True)
        self.assertIsNone(facts["an hour"])
        self.assertTrue(any("unit" in why for why in facts["unsure"]), "a robot that worked all night and nothing written down: say so")

    def test_an_answer_that_nobody_could_give_is_not_settled(self):
        facts = shift(units=[unit(1), unit(2, "cannot tell"), unit(3, None), unit(4, held=True), unit(5, "not delivered"), unit(6, disputed=True)])
        self.assertEqual((facts["units"]["not settled"], facts["held"], facts["good"], facts["came out right"]["of"]), (4, 1, 1, 2))

    def test_a_share_says_how_sure_it_can_be(self):
        self.assertIsNone(work.share(0, 0))
        for part, whole in ((0, 1), (1, 1), (20, 20), (19, 20), (950, 1000)):
            one = work.share(part, whole)
            with self.subTest(one):
                self.assertTrue(0 <= one["low"] <= one["share"] <= one["high"] <= 1)
        self.assertLess(work.share(20, 20)["low"], 0.85)                            # twenty good ones do not prove a robot that never fails
        width = lambda one: one["high"] - one["low"]
        self.assertGreater(width(work.share(19, 20)), 5 * width(work.share(950, 1000)))


class Help(unittest.TestCase):
    def test_a_unit_that_was_helped_is_never_done_alone(self):
        for where, words in (("at the robot", "good with hands on"), ("remote", "good with remote help"), (None, "good with hands on")):
            with self.subTest(where):
                facts = shift(units=[unit(1), unit(10), unit(20)], events=helping(10.5, 10.6, where), help_known=True)
                self.assertEqual((facts["units"][words], facts["units"]["good alone"]), (1, 2))

    def test_help_at_its_end_counts_when_nobody_knows_when_a_unit_began(self):
        """Without a line at the start of each unit there is only its end. A hand on the robot at that moment is still a hand."""
        facts = shift(units=[unit(10, started=None)], events=helping(5, 15), help_known=True)
        self.assertEqual(facts["units"]["good alone"], 0)

    def test_help_since_the_unit_before_counts_when_nobody_knows_when_a_unit_began(self):
        facts = shift(units=[unit(at, started=None) for at in (10, 20, 30)], events=helping(12, 14), help_known=True)
        self.assertEqual((facts["units"]["good alone"], facts["units"]["good with hands on"]), (2, 1))

    def test_help_that_nobody_ended_goes_on(self):
        facts = shift(units=[unit(1), unit(60), unit(400)], events=helping(30), help_known=True)
        self.assertEqual((facts["units"]["good alone"], facts["stepped in"]["seconds"]["at the robot"]), (1, 450 * 60))

    def test_two_who_help_at_once_are_followed_apart(self):
        far, near = ([dict(line, by=by) for line in helping(first, last, where)]
                     for by, first, last, where in (("outbox/remote", 0, 5, "remote"), ("outbox/cell", 2, 30, "at the robot")))
        facts = shift(units=[unit(20)], events=sorted(far + near, key=lambda one: one["at"]), help_known=True)
        self.assertEqual(facts["units"]["good with hands on"], 1)
        self.assertEqual((facts["stepped in"]["seconds"]["at the robot"], facts["stepped in"]["seconds"]["from afar"]), (28 * 60, 5 * 60))
        twice = [dict(line, by=by) for by in ("a", "b") for line in helping(10, 20)]
        self.assertEqual(shift(events=sorted(twice, key=lambda one: one["at"]), help_known=True)["stepped in"]["seconds"]["at the robot"], 600)      # no minute twice
        self.assertEqual(shift(events=sorted(twice, key=lambda one: one["at"]), help_known=True)["stepped in"]["at the robot"], 1)                  # and no help twice

    def test_help_of_another_night_is_not_help_of_this_one(self):
        """help.jsonl is one file for ever, so every night's sheet is given all of it."""
        nights = helping(-1500, -1400) + helping(-300, -200, "remote") + helping(10, 12) + helping(700, 800)
        facts = shift(units=[unit(1)], events=nights, help_known=True)
        self.assertEqual({key: facts["stepped in"][key] for key in ("at the robot", "from afar")}, {"at the robot": 1, "from afar": 0})
        self.assertEqual(facts["stepped in"]["seconds"], {"at the robot": 120, "from afar": 0, "not said where": 0})

    def test_one_stop_is_one_time_however_it_was_seen(self):
        facts = shift(events=helping(12, 15) + helping(100, 101, "remote"), help_known=True,
                      troubles=[trouble("jam", 10, 20, help_="at the robot")])
        self.assertEqual((facts["stepped in"]["at the robot"], facts["stepped in"]["from afar"]), (1, 1))

    def test_what_a_person_finished_is_not_the_robots(self):
        facts = shift(units=[unit(1), unit(2, by_person=True), unit(3, by_person=True, held=True)], help_known=True)
        self.assertEqual((facts["good"], facts["units"]["finished by a person"], facts["units"]["not settled"]), (1, 1, 1))


class BackToWork(unittest.TestCase):
    def test_it_is_timed_from_the_first_sign_until_work_counts_again(self):
        facts = shift(troubles=[trouble("robot_stopped", 10, 30), trouble("camera_dark", 100, 110), trouble("jam", 200, 260),
                                trouble("camera_moved", 300)])
        self.assertEqual((facts["back to work"], facts["still open"]), ({"middle": 1200, "longest": 3600, "times": 3}, 1))

    def test_a_false_alarm_or_something_worth_knowing_is_no_stop(self):
        facts = shift(troubles=[trouble("robot_stopped", 10, 12, why="false alarm"), trouble("disk_low", 20, 21, level="today")])
        self.assertIsNone(facts["back to work"])

    def test_what_became_part_of_a_larger_trouble_was_not_over(self):
        """A power cut takes two cameras with it. They join it after four minutes; nothing works for an hour."""
        with tempfile.TemporaryDirectory() as root:
            small = [incidents.open_incident(root, "camera_missing", at(10), "x", part=part) for part in ("side", "top")]
            large = incidents.open_incident(root, "power_cut", at(14), "x")
            for one in small:
                incidents.join(root, one, large, at(14))
            incidents.add(root, large, "closed", at(74), why="every check passed")
            facts = shift(troubles=incidents.every(root))
        self.assertEqual(facts["back to work"], {"middle": 3600, "longest": 3600, "times": 1})


class Worse(unittest.TestCase):
    """Is it getting worse? Asked every hour for weeks, so it must not cry wolf, and still see a gripper wear out."""

    def weeks(self, wear, dice, days=20, a_day=400):
        """The first day somebody would have been told, and of what, or None."""
        units = []
        for number in range(days * a_day):
            worn = wear * number / (days * a_day)
            begun = T + timedelta(seconds=60 * number)
            units.append({"result": "not delivered" if dice.random() < 0.03 + worn else "delivered", "started": begun,
                          "ended": begun + timedelta(seconds=dice.gauss(38, 4) * (1 + worn))})
        usual = work.normal(units)
        for upto in range(a_day, days * a_day, 100):
            for one in work.signals(units[upto - 100:upto], units[upto]["ended"], usual):
                if one["on"] and one["kind"] != "failing_run":
                    return upto // a_day, one["kind"]

    def test_slow_wear_is_caught_and_a_steady_robot_is_left_in_peace(self):
        dice = random.Random(1)
        self.assertEqual([self.weeks(0, dice) for _ in range(6)], [None] * 6)
        caught = [self.weeks(0.12, dice) for _ in range(6)]
        self.assertTrue(all(caught), caught)

    def test_a_robot_that_gets_slower_is_caught_by_its_time(self):
        usual = work.normal([unit(n, takes=0.6) for n in range(250)])
        later = lambda takes: [unit(300 + n, takes=takes) for n in range(60)]
        kinds = lambda takes: [one["kind"] for one in work.signals(later(takes), NIGHT, usual) if one["on"]]
        self.assertEqual((kinds(0.6), kinds(0.62), kinds(0.7)), ([], [], ["slower_than_usual"]))

    def test_its_normal_is_its_first_steady_units_and_does_not_move_along(self):
        good = [unit(n) for n in range(199)]
        self.assertIsNone(work.normal(good))
        first = work.normal(good + [unit(199, held=True), unit(200, "cannot tell"), unit(201, "not delivered")])
        self.assertEqual((first["good"], first["of"], first["seconds"]), (199, 200, 60))
        self.assertEqual(work.normal([unit(n) for n in range(400)] + [unit(n, "not delivered") for n in range(400, 900)])["good"], 400)

    def test_three_misses_in_a_row_and_what_was_last_good(self):
        misses = [unit(1), unit(2, "not delivered"), unit(3, "cannot tell"), unit(4, "not delivered")]
        run = lambda units: next((one for one in work.signals(units, at(9)) if one["kind"] == "failing_run"), None)
        self.assertFalse(run(misses)["on"])
        self.assertTrue(run(misses + [unit(5, "not delivered")])["on"])
        self.assertEqual(run(misses + [unit(5, "not delivered")])["last_good"], stamp(at(2)))
        self.assertFalse(run(misses + [unit(5, "not delivered", held=True)])["on"])          # there is an incident about that one already
        self.assertIsNone(run([]))

    def test_two_setups_are_compared_in_honest_words(self):
        self.assertIn("too few to tell", work.compare((15, 20), (73, 80)))
        self.assertIn("worse", work.compare((900, 1000), (700, 1000)))
        self.assertIn("better", work.compare((700, 1000), (900, 1000)))
        self.assertIn("no settled units", work.compare((0, 0), (9, 10)))


class Kept(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.root = Path(place.name)

    def test_the_log_gives_back_a_night_in_order_across_two_days(self):
        minutes = (1200, 5, 1141, -5)                                               # T is 05:00, so 1140 minutes later is the next day
        work.log(self.root, [{"event": "alive", "at": stamp(at(minute)), "n": minute} for minute in minutes], at(1300))
        self.assertEqual([one["n"] for one in work.logged(self.root, T, at(1200))], [5, 1141])

    def test_a_robot_that_says_the_same_thing_every_second_does_not_fill_the_disk(self):
        """Ten seconds of a chatty robot. What changed, what was over its limit and everything a person did is kept."""
        said = []
        for second in range(10):
            when = stamp(T + timedelta(seconds=second))
            said += [{"event": "state", "by": "ros", "state": "stopped" if second == 4 else "running", "at": when},
                     {"event": "measure", "by": "ros", "name": "heat", "value": 90 if second == 3 else 40, "limit": 80, "at": when},
                     {"event": "measure", "by": "ros", "name": "current", "value": second, "at": when}]
        said += [{"event": "end", "by": "ros", "attempt": f"a{number}", "at": stamp(T)} for number in range(3)]
        work.log(self.root, said, at(1))
        kept = work.logged(self.root, T, at(1))
        self.assertEqual([one["state"] for one in kept if one["event"] == "state"], ["running", "stopped", "running"])
        self.assertEqual([one["value"] for one in kept if one.get("name") == "heat"], [90, 40])
        self.assertEqual([one["value"] for one in kept if one.get("name") == "current"], [9])
        self.assertEqual(len([one for one in kept if one["event"] == "end"]), 3)

    def test_every_moment_belongs_to_the_setup_that_was_in_force(self):
        self.assertIsNone(setups.at(self.root, T))
        setups.change(self.root, T, {"policy": "v2", "gripper": "pads"}, "sam")
        self.assertIsNone(setups.change(self.root, at(1), {"model": "v2"}, "sam"))   # looking again is not a change
        new = setups.change(self.root, at(5), {"model": "v3"}, "robot", "an update")
        self.assertEqual((setups.at(self.root, at(4))["id"], setups.at(self.root, at(5))["id"]), ("s1", "s2"))
        self.assertEqual((new["parts"], setups.says(new)), ({"policy": "v3", "tool": "pads"}, "policy: v2 -> v3"))
        with self.assertRaisesRegex(ValueError, "which part"):
            setups.change(self.root, at(6), {"mood": "good"}, "sam")

    def test_the_numbers_in_words_never_give_a_share_without_its_count(self):
        facts = shift(says_running(0, 480), [unit(n) for n in range(9)] + [unit(20, "not delivered")], needed=120, help_known=True)
        said = work.says(facts)
        self.assertIn("Good units: 9 of 120 needed, 1.1 an hour", said)
        self.assertIn("Good alone: 9 of 10 settled (90%, honestly 60% to 98%)", said)
        self.assertIn("The time: 8 h working", said)


if __name__ == "__main__":
    unittest.main()
