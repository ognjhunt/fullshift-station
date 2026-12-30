"""One press, many rounds: what is decided after each of them, and when a batch ends. Everything here is pretended (`tests.pretend_batch`)."""

import itertools
import tempfile
import threading
import time
import unittest
from collections import Counter
from unittest.mock import patch

from station import batch, brains, check, decide, fullshift
from station.batch import GOOD, WHY
from station.files import Trouble, read_json, write_json
from tests.pretend_batch import World, quick

ANY = (True, False, None)
CLEAN = dict(person=False, view=False, camera=False, strange=False, fell=False)


def answers(again, turn):
    """Every look that a checker can come back with. Four of the five signs are treated alike, so one stands for them."""
    names = ["person", "strange"] + ["left", "right"] * bool(turn) + ["over", "wrong"] * (again and bool(turn))
    yield None
    for values in itertools.product(ANY, repeat=len(names)):
        yield {**CLEAN, **dict(zip(names, values))}


class Decisions(unittest.TestCase):
    """The rules of the design, each written down once more in other words, for every case there can be."""

    def each(self, before=(), **more):
        turns = [None] + [dict(end=end, done=done, left=left) for end in ("finished", "short") for done, left in itertools.product(ANY, ANY)]
        for turn in turns:
            for first in answers(False, turn):
                found = batch.decide(turn, [first], before, **more)
                yield turn, [first], found
                if found[0] == "look":
                    for second in answers(True, turn):
                        yield turn, [first, second], batch.decide(turn, [first, second], before, **more)

    def test_every_case_there_can_be(self):
        seen = Counter()
        for turn, looks, (what, went, why) in self.each():
            case, last = (turn, looks, what, went, why), looks[-1]
            seen[what] += 1
            self.assertIn(what, ("look", "go on", "again", "ask", "end"), case)
            self.assertEqual(why in WHY, what in ("ask", "end"), case)
            if what == "look":
                self.assertEqual(len(looks), 1, case)
                continue
            clean = last is not None and all(last[sign] is False for sign in check.SIGNS)
            if what in ("go on", "again", "ask") or why in GOOD:  # never with a doubt about the cell
                self.assertTrue(clean, case)
            if any(one and one["person"] for one in looks):  # a hand that is there ends it, also when it is gone a second later
                self.assertEqual((what, why), ("end", "person"), case)
            if what == "go on" and turn:  # both say that it is right, and both that something is left
                self.assertTrue(went == "right" and turn["done"] is not False and last["right"] and last["left"] is True and turn["left"] is not False, case)
            if what == "again":
                self.assertTrue(went == "wrong" and turn["done"] is False, case)
            if why == "all done":
                self.assertTrue(went == "right" and last["left"] is False and turn["left"] is not True, case)
            if went == "right":
                self.assertTrue(turn["done"] is not False and last["right"] and last.get("wrong", False) is False, case)
            if why == "nothing there":
                self.assertTrue(turn["done"] is False and turn["left"] is False and last["left"] is False and len(looks) == 2, case)
            if len(looks) == 2 and turn and (what == "go on" or why == "all done"):  # the second look has to say it both ways round
                self.assertTrue(last["over"] is (what != "go on") and last["wrong"] is False, case)
            if turn and turn["done"] is None and what == "go on":
                self.assertEqual(len(looks), 2, case)  # one that says nothing about its own work is looked at twice
            if not turn:
                self.assertEqual(went if last and clean else None, None, case)
        self.assertGreater(sum(seen.values()), 500_000)
        self.assertGreater(min(seen[what] for what in ("look", "go on", "again", "ask", "end")), 100, seen)

    def test_what_the_arms_or_the_line_say_ends_it_before_any_look(self):
        for end in ("held", "stop", "ended", "guard", "lost", "program"):
            for done, left in itertools.product(ANY, ANY):
                self.assertEqual(batch.decide(dict(end=end, done=done, left=left), []), ("end", "unsure", end))
        self.assertEqual(batch.decide(dict(end="finished", done=True, left=True), []), ("look", "unsure", None))

    def test_each_sign_is_looked_at_twice_and_then_believed(self):
        turn = dict(end="finished", done=True, left=True)
        good = dict(CLEAN, right=True, left=True)
        for sign in check.SIGNS[1:]:
            for value in (True, None):
                bad = dict(good, **{sign: value})
                self.assertEqual(batch.decide(turn, [bad])[0], "look")
                self.assertEqual(batch.decide(turn, [bad, dict(bad, over=False, wrong=False)]), ("end", "unsure" if sign == "fell" else "right", sign))
                self.assertEqual(batch.decide(turn, [bad, dict(good, over=False, wrong=False)]), ("go on", "right", None))

    def test_twice_running_and_three_of_the_last_ten(self):
        failed, look = dict(end="finished", done=False, left=True), dict(CLEAN, right=False, left=True)
        good = dict(failed, done=True), dict(look, right=True)
        self.assertEqual(batch.decide(failed, [look], ["right"])[0], "again")
        self.assertEqual(batch.decide(failed, [look], ["right", "wrong"]), ("end", "wrong", "twice"))
        for before in itertools.product(("right", "wrong"), repeat=9):
            what, _, why = batch.decide(failed, [look], ["wrong", *before])  # the eleventh is forgotten
            self.assertEqual(why, "twice" if before[-1] == "wrong" else "too many" if before.count("wrong") > 1 else None)
            self.assertEqual(batch.decide(good[0], [good[1]], list(before))[0], "go on")  # one that went well is no reason to stop

    def test_a_limit_or_a_person_who_wants_to_stop_ends_it_after_the_round(self):
        for turn, looks, (what, went, why) in self.each(limit="minutes"):
            self.assertFalse(turn and what in ("go on", "again"), (turn, looks))
        for turn, looks, (what, went, why) in self.each(enough=True):
            self.assertFalse(turn and what in ("go on", "again"), (turn, looks))


class Batches(unittest.TestCase):
    """Whole batches of the real `Batch`, with a pretended robot."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder, self.world = folder.name, World(8)
        for one in quick(lambda: self.world):
            one.start()
            self.addCleanup(one.stop)

    def run_it(self, *plan, things=8, **changes):
        self.world = World(things)
        self.world.plan = list(plan)
        self.robot = self.world.robot(tempfile.mkdtemp(dir=self.folder))
        for name, value in changes.items():
            setattr(self.world, name, value)
        self.robot.batch.start()
        return self.robot.until_over()

    def press(self, on=False):
        self.world.told.clear()
        self.robot.batch.start(on)

    def assertEnds(self, row, why, went=None):
        self.assertEqual((row["why"], self.robot.phase), (why, "held" if why == "held" else "ready"), row)
        if went is not None:
            self.assertEqual("".join(one["went"][0] for one in row["rounds"]), went)
        self.assertEqual(self.world.told[-1]["why"], why)  # and whoever rings a phone was told

    def test_all_goes_well(self):
        row = self.run_it()
        self.assertEnds(row, "all done", "rrrrrrrr")
        self.assertEqual((row["state"], self.world.things, self.world.looks), ("over", ["tray"] * 8, 9))
        self.assertEqual(read_json(self.robot.batch.home / f"{row['id']}.json"), row)
        one = read_json(self.robot.home / "tries" / row["rounds"][2]["id"] / "try.json")
        self.assertEqual((one["went"], one["checks"][0]["says"]["right"]), ("right", True))
        self.assertAlmostEqual(row["rounds"][0]["usd"], 0.0102)
        self.assertEqual({k: self.world.told[-1][k] for k in ("kind", "what", "right", "wrong", "unsure")}, dict(kind="batch", what="over", right=8, wrong=0, unsure=0))

    def test_stop_never_waits_for_the_look_at_the_cameras_and_no_round_begins_after_it(self):
        self.robot, stopped = self.world.robot(tempfile.mkdtemp(dir=self.folder)), []

        def look():
            press = threading.Thread(target=self.robot.batch.halt, args=("stop",), daemon=True)  # what Stop does first
            press.start()
            press.join(1)
            stopped.append(not press.is_alive())
            return []
        self.robot.health.look = look
        self.robot.batch.start()
        self.assertEqual((self.robot.until_over()["why"], stopped, self.robot.rows[3:]), ("stop", [True], []))

    def test_what_the_ai_claims_and_the_checker_does_not_see_goes_to_a_person(self):
        row = self.run_it("right", "rim")
        self.assertEnds(row, "is it right", "ru")
        state = self.robot.batch.state(self.robot.tries())
        self.assertEqual((state["state"], state["asks"]["pictures"]), ("asks", ["902-above.jpg"]))
        for on in (True, False):
            with self.assertRaisesRegex(Trouble, "First say"):
                self.robot.batch.start(on)
        self.robot.batch.answer(False)
        self.assertEqual(self.robot.rows[-1]["right"], False)  # it counts as every other word of a person
        time.sleep(0.05)
        self.assertFalse(self.robot.batch.running)  # it never goes on by itself
        self.world.things[self.world.things.index("rim")] = "table"
        self.press(on=True)
        self.assertEnds(self.robot.until_over(), "all done", "rw" + "r" * 7)

    def test_a_checker_that_is_wrong_once_costs_a_second_look_and_no_stop(self):
        for name, value in (("right", False), ("right", None), ("left", False), ("strange", True), ("camera", True), ("fell", None), ("view", True)):
            wrong = lambda says, again, begun, n=[0]: begun and not again and (n.append(1), dict(says, **{name: value}) if len(n) == 4 else None)[1]
            with self.subTest(name=name, value=value):
                self.assertEnds(self.run_it(sees=wrong), "all done", "r" * 8)
                self.assertEqual(self.world.looks, 10)

    def test_nobody_invents_work_or_forgets_it(self):
        self.assertEnds(self.run_it("right", "says over"), "is it over", "rr")
        self.assertEnds(self.run_it("right", "says more", things=2), "is it over", "rr")
        self.assertEnds(self.run_it("says nothing", "says nothing", things=2), "all done", "rr")

    def test_trouble_in_the_middle(self):
        for why, act in {"person": lambda world: setattr(world, "hand", True), "view": lambda world: setattr(world, "dark", True),
                         "camera": lambda world: setattr(world, "knocked", True), "strange": lambda world: world.things.append("strange"),
                         "fell": lambda world: world.things.__setitem__(7, "floor"), "unchecked": lambda world: setattr(world, "silent", True),
                         "guard": lambda world: setattr(world, "shut", False)}.items():
            with self.subTest(why=why):
                row = self.run_it(when={3: lambda: act(self.world)})
                self.assertEnds(row, why)
                self.assertEqual(len(row["rounds"]), 3)
        row = self.run_it(when={2: lambda: (self.world.things.append("strange"), self.world.things.__setitem__(7, "floor"))})
        self.assertEqual((row["why"], row["say"]), ("strange", f"{WHY['strange']} {WHY['fell']}"))  # a person hears of both
        row = self.run_it(when={2: lambda: (setattr(self.world, "hand", True), self.world.things.append("strange"))})
        self.assertEqual(row["say"], WHY["person"])  # the strange thing is the hand itself
        self.assertEnds(self.run_it("right", "held"), "held", "ru")
        self.assertIn("The arms stopped", self.robot.batch.row["say"])
        self.assertEqual((self.robot.batch.report()["detail"], self.robot.batch.report()["unsure"]), (None, 1))
        self.assertEnds(self.run_it("right", "lost"), "lost", "ru")
        self.assertEqual(self.robot.batch.report()["detail"], "It answered 402.")  # for Fullshift, and never on the page
        self.assertNotIn("402", str(self.robot.batch.state([])))
        self.assertEnds(self.run_it("right", "not done", "right"), "all done", "rw" + "r" * 7)
        self.assertEnds(self.run_it("slow", "hot"), "twice", "ww")

    def test_a_round_counts_only_once_it_has_been_looked_at(self):
        seen = []
        self.assertEnds(self.run_it(things=2, sees=lambda *_: seen.append(self.robot.batch.count())), "all done", "rr")
        self.assertEqual([(one["right"], one["unsure"]) for one in seen], [(0, 0), (0, 0), (1, 0)])

    def test_nothing_is_left_after_a_person_pressed_go_on(self):
        self.run_it("right", "rim", things=2)
        self.robot.batch.answer(True)
        self.world.things[1] = "tray"
        self.press(on=True)
        self.assertEnds(self.robot.until_over(), "all done", "rrn")

    def test_somebody_adds_things(self):
        self.assertEnds(self.run_it(things=3, when={3: lambda: self.world.things.append("table")}), "is it over", "rrr")  # the AI saw none and the checker one
        self.assertEnds(self.run_it(things=3, when={2: lambda: self.world.things.append("table")}), "all done", "rrrr")

    def test_a_thing_that_is_gone_before_its_round_is_a_question_and_no_failure(self):
        row = self.run_it(things=3, when={2: lambda: self.world.things.__setitem__(2, "taken")}, sees=lambda says, again, begun: dict(says, left=True, over=False) if self.robot.n == 3 else None)
        self.assertEnds(row, "is it over", "rrn")
        self.assertEqual(self.robot.batch.count(), dict(right=2, wrong=0, unsure=0))

    def test_an_empty_table_starts_nothing(self):
        self.assertEnds(self.run_it(things=0), "nothing there", "n")
        self.assertEqual({k: self.world.told[-1][k] for k in ("right", "wrong", "unsure")}, dict(right=0, wrong=0, unsure=0))

    def test_a_guard_that_was_open_for_a_moment_between_two_rounds_ends_it(self):
        def blink(says, again, begun):
            if begun:
                self.world.shut = False
                time.sleep(0.15)
                self.world.shut = True
        self.assertEnds(self.run_it(sees=blink), "guard", "r")

    def test_a_person_can_end_it_after_this_round_or_at_once(self):
        self.assertEnds(self.run_it(when={2: lambda: setattr(self.robot.batch, "enough", True)}), "enough", "rr")
        self.press(on=True)
        self.assertEnds(self.robot.until_over(), "all done", "r" * 8)
        self.assertEnds(self.run_it(when={2: lambda: self.robot.batch.halt("stop")}), "stop", "ru")
        self.assertTrue(self.robot.batch.state([])["on"])
        self.robot.job.write(do="Another job")
        self.assertFalse(self.robot.batch.state([])["on"])
        with self.assertRaises(Trouble):
            self.robot.batch.start(on=True)

    def test_the_limits_count_from_the_last_press(self):
        with patch.object(batch, "ROUNDS", 3):
            self.assertEnds(self.run_it(), "rounds", "rrr")
            self.press(on=True)
            self.assertEnds(self.robot.until_over(), "rounds", "r" * 6)
        self.assertEnds(self.run_it(cost=2.0), "money", "rrr")
        with patch.object(batch, "TOKENS", 2500):  # a robot at a customer is told no price
            self.assertEnds(self.run_it(cost=None), "money", "rrr")
            self.assertIsNone(self.robot.batch.row["rounds"][0]["usd"])
        with patch.object(batch, "MINUTES", 0):
            self.assertEnds(self.run_it(cost=0.01), "minutes", "r")

    def test_warm_motors_rest_and_then_it_goes_on(self):
        row = self.run_it(when={2: lambda: setattr(self.world, "warm", 90)})
        self.assertEnds(row, "all done", "r" * 8)
        self.assertEqual([event["what"] for event in row["events"]], ["rests", "over"])
        with patch.object(batch, "REST", -1):
            self.assertEnds(self.run_it(warm=90), "hot", "")

    def test_after_a_sleep_of_the_computer_only_a_press_goes_on(self):
        ahead = batch.ahead
        with patch.object(batch, "ahead", lambda: ahead() + (600 if self.robot.n >= 2 else 0)):  # the clock on the wall went on, the computer's own did not
            row = self.run_it()
            self.assertEnds(row, "slept")
            self.assertLess(len(row["rounds"]), 3)
            self.press(on=True)
            self.assertEnds(self.robot.until_over(), "all done")

    def test_a_camera_that_sticks_or_falls_silent(self):
        row = None
        for alive in (lambda: (time.monotonic(), {"above": b"same", "wrist": b"%f" % time.monotonic()}), lambda: (time.monotonic() - 2, {"above": b"%f" % time.monotonic()})):
            self.world = World(8)
            self.robot = self.world.robot(tempfile.mkdtemp(dir=self.folder))
            self.robot.eyes.alive = alive
            self.robot.batch.start()
            row = self.robot.until_over()
            self.assertEnds(row, "silent")

    def test_something_was_moved_and_the_robot_measures_itself(self):
        self.robot = self.world.robot(self.folder)
        moved, measured = iter([None, "The camera above was pushed.", *[None] * 9]), []
        self.robot.eyes.moved = lambda: next(moved)
        self.robot.measure_again = lambda: measured.append(self.robot.n)
        self.world.sees = lambda says, again, begun: dict(says, camera=True) if [self.robot.n] == measured else None  # it compares with a picture from before that
        self.robot.batch.start()
        self.assertEnds(self.robot.until_over(), "all done", "r" * 8)
        self.assertEqual(len(measured), 1)
        moved = iter(["The camera above was pushed."])
        self.robot.measure_again = lambda: "Something covers the camera above."
        self.world.things = ["table"] * 2
        self.press()
        self.assertEnds(self.robot.until_over(), "camera", "")
        self.assertEqual(self.robot.batch.row["say"], "Something covers the camera above.")

    def test_a_program_that_died_in_the_middle_never_goes_on_by_itself(self):
        self.run_it()
        row = dict(self.robot.batch.row, state="running")
        row["rounds"][-1]["went"] = None
        write_json(self.robot.batch.home / f"{row['id']}.json", row)
        self.robot = self.world.robot(self.robot.home)
        self.assertEqual((self.robot.batch.running, self.robot.batch.row["why"], self.robot.batch.row["rounds"][-1]["went"]), (False, "program", "unsure"))
        self.assertEqual((self.robot.n, self.robot.phase), (100, "ready"))
        self.world.things = ["table"] * 2
        self.press(on=True)  # but a person may
        self.assertEnds(self.robot.until_over(), "all done", "r" * 7 + "urr")

    def test_a_damaged_file_is_no_reason_not_to_start(self):
        self.run_it()
        for text in ("{", "[1]", "null", '{"state": "running"}'):
            (self.robot.batch.home / "20991231-000000-abcd.json").write_text(text)
            self.assertIsNone(self.world.robot(self.robot.home).batch.row)

    def test_a_batch_has_to_be_earned(self):
        robot = self.world.robot(self.folder, earned=False)
        self.assertIn("what one round is", robot.batch.missing())
        robot.job.path.write_bytes(b"\xff\xfe")  # nobody can read this
        self.assertIn("what one round is", robot.batch.state([])["missing"])
        robot.job.path.unlink()
        robot.job.write(do="Tidy", round="One", over="None left")
        words = robot._words()
        for rights, said in (([], "None yet"), ([True, True], "2 so far"), ([True, True, True, False], "None yet"), ([True, False, True, True], "2 so far"), ([False, True, True, True], "connect")):
            robot.rows = [dict(id="x", words=words, right=right) for right in rights] + [dict(id="y", words="other", right=True), dict(id="z", words=words)]
            self.assertIn(said, robot.batch.missing())
            with self.assertRaises(Trouble):
                robot.batch.start()
        check.keep(self.folder, dict(name="c", kind="gemini", url="https://example.com/v1beta", model="m"))
        self.assertIsNone(robot.batch.missing())
        robot.batch.start()
        robot.until_over()
        robot.job.write(do="Tidy up")  # other words: neither go on nor start
        for on in (True, False):
            with self.assertRaises(Trouble):
                robot.batch.start(on)

    def test_no_press_works_twice_or_with_an_open_guard(self):
        self.robot = self.world.robot(self.folder)
        self.world.shut = False
        with self.assertRaisesRegex(Trouble, "guard"):
            self.robot.batch.start()
        self.world.shut = True
        self.world.sees = lambda *_: time.sleep(0.05)
        self.robot.batch.start()
        with self.assertRaises(Trouble):
            self.robot.batch.start()
        self.robot.batch.halt("stop")
        self.robot.until_over()

    def test_a_robot_that_does_one_try_at_a_time_offers_none(self):
        from station.robot import Robot  # such as the arm on a desk, which makes itself without all of this
        never = Robot.batch
        self.assertEqual((never.running, never.halt("stop"), never.state([]), never.report()), (False, None, None, None))
        for press in (never.start, lambda: never.answer(True)):
            with self.assertRaisesRegex(Trouble, "one try at a time"):
                press()

    def test_a_full_disk_stops_no_batch_and_no_arm(self):
        with patch.object(batch, "write_json", side_effect=OSError("full")):
            self.assertEnds(self.run_it(), "all done", "r" * 8)


    def test_the_checker_also_sees_what_the_folded_arms_hide(self):
        got = []
        with patch.object(check, "look", lambda ai, job, now, before=None, again=False, during=None: (got.append(during), self.world.look(ai, job, now, before, again))[1]):
            self.world = World(2)
            self.robot = self.world.robot(tempfile.mkdtemp(dir=self.folder))
            self.robot.sight = {"above": b"\xff\xd8the arm is out"}
            self.robot.batch.start()
            self.assertEnds(self.robot.until_over(), "all done", "rr")
        self.assertEqual(got, [None, b"\xff\xd8the arm is out", b"\xff\xd8the arm is out"])  # before the first round nothing was out


class Checker(unittest.TestCase):
    ENTRY = dict(name="Second look", kind="gemini", url="https://example.com/v1beta", model="m", key="secret")

    def test_it_is_kept_like_the_other_ai_and_a_bad_one_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(check.current(folder))
            check.keep(folder, self.ENTRY)
            self.assertEqual((check.current(folder).key, check.current(folder).wait), ("secret", check.WAIT))
            for bad in ({}, dict(self.ENTRY, kind="chat"), dict(self.ENTRY, url="http://example.com"), "x"):
                with self.assertRaises(Trouble):
                    check.keep(folder, bad)
            self.assertEqual(check.current(folder).key, "secret")
            check.keep(folder, None)
            self.assertIsNone(check.current(folder))

    def test_every_question_can_be_asked_of_every_kind_and_the_lines_make_the_words(self):
        job = dict(do="Tidy", round="One", over="None left", right="In it", wrong="Out", lessons=["Gently"])
        for before, again in itertools.product((None, b"\xff\xd8then"), (False, True)):
            asked = check.asked(before, again)
            decide._check(asked)
            self.assertEqual("right" in asked, bool(before))
            answers = {name: {"yes": 0.5} for name in asked} | {"view": {"one": "clear", "chances": {"clear": 0.9}}, "left": None, "person": {"yes": 0.95}}
            got = []

            class Pretend:
                def decide(self, *given):
                    got.append(given)
                    return dict(answers=answers, tokens=[1, 0], usd=None, seconds=1)
            found = check.look(Pretend(), job, {"above": b"\xff\xd8now"}, before, again)
            says = found["says"]
            self.assertEqual((says["person"], says["view"], says["left"], says["strange"]), (True, False, None, None))
            _, pictures, words = got[0]
            self.assertEqual(list(pictures), (["before"] if before else []) + ["above"])
            for text in ("Over when: None left", "One round is: One", "Also: Gently"):
                self.assertIn(text, words)
            check.look(Pretend(), job, {"above": b"\xff\xd8now"}, before, again, b"\xff\xd8out")
            self.assertIn("a moment ago", got[1][1])
            self.assertIn("folded arms hide", got[1][2])


class Office(unittest.TestCase):
    """What goes to an Office that knows batches, and to one that does not."""

    def test_the_check_in(self):
        sent, answer = [], {"ai": None}
        with tempfile.TemporaryDirectory() as folder, patch.object(fullshift, "link", return_value={"key": "k"}), \
                patch.object(fullshift, "ask", side_effect=lambda *given, **_: (sent.append(given[3]), (200, answer))[1]):
            news = dict(id="b", state="over")
            self.assertTrue(brains.ask_office(folder, "between", [], batch=news))
            self.assertEqual(sent[-1], {"using": None, "phase": "running", "tries": []})  # an older one refuses every word that it does not know
            answer["checker"] = Checker.ENTRY
            brains.ask_office(folder, "ready", [], batch=news)
            self.assertEqual(check.current(folder).key, "secret")
            brains.ask_office(folder, "ready", [], batch=news)
            self.assertEqual(sent[-1]["batch"], news)
            answer["checker"] = None
            brains.ask_office(folder, "ready", [], batch=news)
            self.assertIsNone(check.current(folder))


if __name__ == "__main__":
    unittest.main()
