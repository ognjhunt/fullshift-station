"""One sentence and one press: what the AI fills in, what a person has to have seen, and that a Stop is never overheard."""

import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

try:
    from tests import test_desk
except unittest.SkipTest:
    raise unittest.SkipTest("Needs numpy and pillow") from None

from station import agent, brains, desk, fill, front, plain, robot, stops
from station.arms import YAM
from station.files import Trouble
from station.robot import Page

SAID = dict(says="I put the red cube on the blue one.", title="Red cube on the blue one", out="The red cube and the blue cube.", right="The red cube stands on the blue one.",
            wrong="The red cube lies beside the blue one.", round="", over="")
DO = "Put the red cube on the blue one."


def call(name, at=0, **given):
    return dict(kind="call", tool=name, given=given, at=at)


class Words(unittest.TestCase):
    def test_the_line_is_what_the_ai_says_it_does(self):
        for say, line in (("Going over the red cube.", "Going over the red cube"), ("I am going down to z 0.02 at the blue cube", "Going down at the blue cube"),
                          ("moving to x 0.27, y 0.135, z 0.15 with the cube", "Moving with the cube"), ("Stacking cube 3 on cube 2", "Stacking cube 3 on cube 2"),
                          ("Opening 3 boxes", "Opening 3 boxes")):
            self.assertEqual(plain.line([call("move", say=say, steps=[{}])]), line)
        self.assertLessEqual(len(plain.line([call("move", say="on and " * 40)])), plain.LINE)

    def test_without_its_words_the_steps_tell(self):
        for steps, line in (([{"x": .2, "open": 100}, {"z": .04}, {"open": 30}, {"z": .15}], "Picking something up"), ([{"z": .05}, {"open": 100}, {"z": .15}], "Putting something down"),
                            ([{"left": {"z": .1}}, {"left": {"z": .05}}, {"left": {"open": 80}}, {"left": {"z": .2}}], "Putting something down"),
                            ([{"open": 100}], "Opening my hand"), ([{"open": 0}], "Closing my hand"), ([{"x": .2}], "Moving"), (None, "Moving"), ([7], "Moving")):
            self.assertEqual(plain.line([call("move", steps=steps)]), line, steps)
        self.assertEqual([plain.line(events) for events in ([], [call("look")], [dict(kind="call", tool="look", given=None)], [call("move", say=7)], [call("look"), dict(kind="second")])],
                         ["Working", "Looking", "Looking", "Moving", "Looking at the result"])

    def test_it_says_when_it_thinks_since_it_can_move_at_any_moment(self):
        events = [call("look", 1, say="Looking for the jars"), dict(kind="answer", tool="look", at=2)]
        self.assertEqual((plain.line(events, 5), plain.left(events, 5)), ("Looking for the jars", ""))
        self.assertEqual((plain.line(events, 30), plain.left(events, 30)), ("I am thinking", "I can move at any moment."))
        self.assertEqual(plain.line([*events, call("move", 31, say="Going over a jar")], 60), "Going over a jar")

    def test_how_much_is_left_only_where_the_job_can_say_it(self):
        jar = lambda at, left: call("move", at, say="Putting a jar in", left=left)
        self.assertEqual(plain.left([jar(5, 3)], 6), "Three more after this one.")
        self.assertEqual(plain.left([jar(5, 5), jar(60, 4), jar(120, 3), jar(180, 2)], 182), "Two more after this one. About three minutes.")
        self.assertEqual(plain.left([jar(5, 2), jar(30, 1)], 31), "One more after this one. About one minute.")
        for odd in ([], [call("move")], [jar(5, 0)], [jar(5, -2)], [jar(5, True)], [jar(5, "2")], [call("move", given=None)]):
            self.assertEqual(plain.left(odd, 6), "", odd)

    def test_how_it_ended_in_plain_words(self):
        moved = [call("move", say="Moving")]
        for row, found in (
                (dict(done=True, note="I put the cube at (0.27, 0.13)."), ("done", "Done.", "I put the cube.")),
                (dict(done=False, ended="finished", note="I could not pack this jar. It has no lid. Put one on."), ("not", "I could not pack this jar.", "It has no lid. Put one on.")),
                (dict(done=False, ended="finished", note="It slipped twice"), ("not", "I could not do it.", "It slipped twice")),
                (dict(done=False, ended="finished", note="Please move this box closer to me."), ("not", "Please move this box closer to me.", "")),
                (dict(done=False, said=True, checked=False, note="It is in the tray"), ("unsure", "Is it done?", "It is in the tray. The pictures do not show it clearly, so please look.")),
                (dict(done=False, said=True, checked=None, note=""), ("unsure", "Is it done?", "Nobody could check it, so please look.")),
                (dict(done=False, ended="finished", checked=True, note="I lost it."), ("unsure", "Is it done?", "I lost it. By the pictures it looks done, so please look.")),
                (dict(done=None, ended="finished", note="The arms are back."), ("unsure", "Is it done?", "Please look.")),
                (dict(done=False, ended="stopped", note="It was stopped."), ("stopped", "Stopped.", "")),
                (dict(done=False, ended="out of time"), ("broke", "It took me too long.", "")),
                (dict(done=False, ended="ended"), ("broke", "I stopped in the middle.", ""))):
            end = plain.over(dict(row, id="x"), events=moved)
            self.assertEqual((end["how"], end["title"], end["words"]), found)
        self.assertEqual(plain.over(dict(done=False, ended="stopped"))["words"], "I had not moved yet.")
        self.assertEqual(plain.over(dict(done=False, ended="finished", note="It lies there."), events=[call("finish", done=True, note="")])["how"], "unsure")

    def test_each_thing_that_goes_wrong_says_what_to_do(self):
        for cause, title in (("sleep", "Please keep the computer open."), ("camera", "Please plug my camera in again."), ("page", "Please keep this page open.")):
            end = plain.over(dict(done=False, ended="stopped"), True, [call("move")], cause)
            self.assertEqual((end["how"], end["title"]), ("broke", title))
        row = dict(done=False, ended="failed", why="The AI's computer answered 402: Your credit is used up.")
        end = plain.over(row, desk=True)
        self.assertEqual((end["title"], end["words"]), ("Put money on your AI account.", "For Gemini: aistudio.google.com/billing."))
        site = plain.over(row)
        self.assertEqual((site["title"], site["words"]), ("Please check the internet.", "If that does not help, call Fullshift."))
        row["why"] = "The AI's computer answered 400: API key not valid. Please pass a valid API key."  # as Google says it
        end = plain.over(row, desk=True)
        self.assertEqual((end["title"], end["words"]), (plain.KEY, "Close Fullshift and open it again. Then I ask for a new one."))
        row["why"] = "The AI's computer answered 503: The model is overloaded. Please try again later."  # the internet works then
        end = plain.over(row, desk=True)
        self.assertEqual((end["title"], end["words"], plain.over(row)["title"]), ("The AI has too much to do now.", "Try again in a minute.", "Please check the internet."))
        self.assertNotRegex(json.dumps(site), "402|credit|account")
        for said, title in (("429: Your prepayment credits are depleted.", plain.MONEY), ("429: insufficient_quota", plain.MONEY), ("429: Resource has been exhausted (e.g. check quota).", plain.THEN["busy"])):
            self.assertEqual(plain.over(dict(row, why="The AI's computer answered " + said), desk=True)["title"], title, said)

    def test_an_end_by_the_program_itself_says_what_to_do(self):
        row = dict(done=False, ended="stuck", note="Say it in other words, or lay the things nearer.")
        for desk in (True, False):
            end = plain.over(row, desk)
            self.assertEqual((end["how"], end["title"], end["words"]), ("broke", "I stopped in the middle.", row["note"]))
        row = dict(done=False, ended="failed", why="MemoryError: ", note="This computer ran out of memory.")
        self.assertEqual((plain.over(row)["title"], plain.over(row)["words"]), ("I stopped in the middle.", row["note"]))

    def test_once_the_arms_are_back_nobody_is_asked_to_bring_them_back(self):
        for code, one in stops.STOPS.items():
            for how in (None, *one.get("also", ())):
                words = plain.over(dict(done=False, ended="ended", fault=stops.sentence(code, how)))["words"]
                self.assertNotRegex(words, "ring (them|the arms) back|stay where")
                self.assertRegex(words, r"^[A-Z].*\.$")
        self.assertEqual(plain.over(dict(ended="ended", fault=stops.sentence("interrupted", "withdrawn")))["words"], "Station withdrew the permit.")

        for row, wrong in ((dict(done=False, ended="finished"), True), (dict(done=False, ended="out of time"), True), (dict(done=False, ended="ended"), True), (dict(done=False, ended="stuck"), True),
                           (dict(done=True, ended="finished"), False), (dict(done=False, ended="finished", said=True, checked=False), False),
                           (dict(done=False, ended="finished", checked=True), False), (dict(done=False, ended="stopped"), False), (dict(done=None, ended="finished"), False),
                           (dict(done=False, ended="failed"), False), (dict(done=False, ended="ended", fault="The guard was opened."), False),
                           (dict(done=False, ended="finished", batch="b"), False)):
            self.assertEqual(plain.gave_up(row), {"right": False} if wrong else {}, row)
        self.assertEqual(plain.gave_up(dict(done=False, ended="finished"), [call("finish", done=True, note="")]), {})  # it still thinks so


class Sheet(unittest.TestCase):
    def test_what_nobody_said_is_thrown_away(self):
        found = fill.clean(dict(SAID, right="The red cube stands on the green one.", wrong="It stands 2 cm beside it."), DO)
        self.assertEqual((found["right"], found["wrong"], found["title"]), ("", "", SAID["title"]))
        six = "I pack six jam jars into each tray."
        self.assertEqual([fill.clean(dict(says=six), said)["says"] for said in ("we pack jam jars, 6 in a tray", "six in a tray", "we pack jam jars")], [six, six, ""])
        self.assertEqual(fill.clean(dict(SAID, round="Put one cube there."), DO)["round"], "")  # without an end it is of no use
        self.assertEqual(fill.clean(dict(right=["x"], wrong="n/a", title="x" * 99), DO), dict.fromkeys(fill.MOST, ""))
        both = fill.clean(dict(SAID, round="Put one jar in the box.", over="No jar is left on the table."), "Put all jars in the box.")
        self.assertEqual((both["round"], both["over"]), ("Put one jar in the box.", "No jar is left on the table."))

    def test_an_ai_that_answers_otherwise_fills_in_nothing(self):
        def broken():
            raise ValueError("The AI took too long.")
        for answer in (None, ("other", {}), ("sheet", "no")):
            self.assertEqual(fill.fill(test_desk.Mind(answer), DO)[0], dict.fromkeys(fill.MOST, ""))
        with self.assertRaises(fill.NoSheet):
            fill.fill(test_desk.Mind(broken), DO)

    def test_a_change_may_bring_only_numbers_that_somebody_said(self):
        job = {**dict.fromkeys(fill.MOST, ""), "do": "Put the jars into the tray, six in each."}
        for do, means in (("Put the jars into the tray, four in each.", "differently"), ("Put the jars into the tray, five in each.", None)):
            found, _ = fill.fill(test_desk.Mind(("sheet", dict(means="differently", do=do))), "only four in each tray today", job)
            self.assertEqual(found["means"], means, do)  # a change without the changed job is none
        self.assertIsNone(fill.fill(test_desk.Mind(("sheet", dict(means="maybe", do=job["do"]))), "x", job)[0]["means"])


class OnePress(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home, self.arm, self.held = Path(folder.name), test_desk.Arm(), None
        for quick in (patch.object(desk, "TAIL", 0), patch.object(brains, "current", lambda home: self.mind)):
            quick.start()
            self.addCleanup(quick.stop)
        self.mind = test_desk.Mind()
        self.open()

    def open(self):
        made = self.desk = desk.Desk(self.home, self.arm, [{"source": one} for one in "ab"], [test_desk.ENTRY, test_desk.OTHER],
                                     dict(name="Second", kind="gemini", url="https://an.ai/v1", model="d", key="very-secret"), test_desk.Camera)
        made.second.decide = lambda *_, **__: test_desk.second()
        made.cameras({"above": "camera1", "side": "camera2"} if "camera1" in made.eyes.views else {"above": "above", "side": "side"})
        self.addCleanup(made.quit)
        self.front = made.front
        return made

    def answers(self, *more, sheet=SAID):
        self.mind.calls[:] = [("sheet", sheet), *more]

    def until(self, what, seconds=15):
        end = time.monotonic() + seconds
        while not what():
            self.assertLess(time.monotonic(), end, "It never happened.")
            time.sleep(.01)

    def over(self):
        self.until(lambda: self.desk.phase != "running" and not self.desk.now and not self.front.now)
        return self.desk.state()["simple"]["over"]

    def test_the_whole_way_from_one_sentence(self):
        self.answers(("look", {"say": "Looking for the red cube"}), ("move", {"say": "Going over the red cube", "steps": [{"x": .25}]}), test_desk.DONE)
        with self.assertRaisesRegex(Trouble, "Say first"):
            self.front.start("  ", clear=True)
        with self.assertRaisesRegex(Trouble, "Look first"):
            self.front.start(DO)
        self.assertEqual((self.arm.went, self.mind.told), ([], []))
        self.front.start(DO, clear=True)
        self.assertEqual(self.over()["how"], "done")
        self.assertEqual(self.arm.went, ["take", {"x": .25}, "rest"])
        job, prompt = self.desk.job.read(), self.mind.told[1][0][0]["content"]
        self.assertEqual({key: job[key] for key in SAID}, SAID)
        self.assertIn(SAID["right"], prompt)
        state = self.desk.state()
        self.assertEqual((state["simple"]["clear"], state["job"]["says"]), (True, SAID["says"]))
        self.assertNotIn("very-secret", json.dumps(state))
        self.mind.calls[:] = [test_desk.DONE]
        self.front.start()  # Try again: no tick, and the AI is not asked about the sentence any more
        self.assertEqual(self.over()["how"], "done")
        self.assertEqual((len(self.desk.tries()), sum(tools[0]["name"] == "sheet" for _, tools in self.mind.told)), (2, 1))

    def tell(self, said, sheet=None, *more, **how):
        """Say it and press Start, with an AI that reads it like this and then says that it is done. What the job is then."""
        self.mind.calls[:] = [*([("sheet", sheet)] if sheet is not None else []), *(more or [test_desk.DONE])]
        self.front.start(said, clear=True, **how)
        self.over()
        return self.desk.job.read()

    def test_one_round_is_written_down_only_for_a_robot_that_works_in_rounds(self):
        many = dict(SAID, right="All jars are in the box.", wrong="", round="Put one jar in the box.", over="No jar is left on the table.")
        for said, round in (("Put every single jar into the box.", ""), ("Put all jars in the box.", many["round"])):
            if round:
                self.desk.batch = SimpleNamespace(rounds=True, missing=lambda: "not yet", state=lambda tries: None, aside=())
            job = self.tell(said, dict(many, means="another", do=said))
            self.assertEqual((job["right"], job["round"], bool(job["over"])), (many["right"], round, bool(round)))

    def test_an_ai_that_could_not_do_it_is_counted_and_nobody_is_asked(self):
        self.answers(("finish", {"done": False, "note": "The cube slipped."}))
        self.desk.second.decide = lambda *_, **__: test_desk.second(.02)
        self.front.start(DO, clear=True)
        over = self.over()
        self.assertEqual((over["how"], over["title"], over["right"]), ("not", "The cube slipped.", False))
        self.assertEqual(self.desk.state()["count"]["all"], 1)
        self.mind.calls[:] = [test_desk.DONE, ("finish", {"done": False, "note": "It lies there, but the check does not see it."})]
        self.front.start()
        over = self.over()  # it had said that it is done, so this is for a person to say
        self.assertEqual((over["how"], over.get("right"), self.desk.state()["count"]["all"]), ("unsure", None, 1))

    def test_a_silent_ai_does_not_keep_anybody_from_starting(self):
        def broken():
            raise urllib.error.URLError("no way out")
        self.mind.calls[:] = [broken, test_desk.DONE]
        self.front.start(DO, clear=True)
        self.over()
        self.assertEqual((self.desk.tries()[-1]["done"], self.desk.job.read()["do"], self.desk.job.read()["right"]), (True, DO, ""))
        gate = threading.Event()
        self.addCleanup(gate.set)
        self.mind.calls[:] = [lambda: gate.wait(5) and None, test_desk.DONE]
        with patch.object(fill, "WAIT", .3):  # and a slow one not for long
            begun = time.monotonic()
            self.front.start("Take all jars out of the box and wash them.")
            self.until(lambda: self.desk.phase == "running")
            self.assertLess(time.monotonic() - begun, 3)
        gate.set()
        self.over()

    def test_stop_while_the_ai_reads_the_sentence(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        self.mind.calls[:] = [lambda: gate.wait(5) and None, test_desk.DONE]
        self.front.start(DO, clear=True)
        self.assertTrue(self.desk.state()["simple"]["reading"])
        with self.assertRaisesRegex(Trouble, "Wait"):
            self.front.start(DO)
        self.desk.stop()  # the same Stop as always: the page, the Esc key, or ENTER in the window
        self.until(lambda: not self.front.now)
        gate.set()
        time.sleep(.3)
        self.assertEqual((self.arm.went, self.desk.phase, self.desk.tries()), ([], "ready", []))
        self.assertTrue(self.desk.state()["simple"]["unmoved"])  # "I had not moved yet."
        self.mind.calls[:] = [lambda: gate.wait(5) and None]
        gate.clear()
        self.front.start("Fold the towels.", clear=True)
        self.desk.stop()
        self.until(lambda: not self.front.now)
        self.assertEqual((self.arm.went, self.desk.job.read()["do"]), ([], "Fold the towels."))  # so the next press does not do the job before it

    def test_who_left_the_page_does_not_start_anything(self):
        gate = threading.Event()
        self.mind.calls[:] = [lambda: gate.wait(5) and None, test_desk.DONE]
        self.front.start(DO, clear=True)
        self.desk.seen -= 60
        gate.set()
        self.until(lambda: not self.front.now)
        self.assertEqual(self.arm.went, [])
        self.assertIn("closed this page", self.desk.state()["simple"]["trouble"])

    def test_who_shut_the_lid_after_the_press_does_not_start_anything(self):
        """The computer's own clock stands still meanwhile, so nothing but the clock on the wall knows."""
        gate, slept, ahead = threading.Event(), [0], front.ahead
        self.addCleanup(gate.set)
        self.mind.calls[:] = [lambda: gate.wait(5) and None, test_desk.DONE]
        with patch.object(front, "ahead", lambda: ahead() + slept[0]):
            self.front.start(DO, clear=True)
            slept[0] = 600
            gate.set()
            self.until(lambda: not self.front.now)
        state = self.desk.state()["simple"]
        self.assertEqual((self.arm.went, state["trouble"], state["unmoved"]), ([], front.ASLEEP, False))

    def test_the_page_never_shows_raw_words_of_the_program(self):
        for n, (problem, words) in enumerate(((ValueError("invalid literal for int() with base 10: 'x'"), plain.BROKEN), (OSError(28, "No space left on device", "/home/x"), plain.FULL), (Trouble("The motors are still warm."), "The motors are still warm."))):
            self.mind.calls[:] = [("sheet", dict(SAID, means="another", do=DO))]
            with patch.object(self.desk, "start", side_effect=problem):
                self.front.start(DO + " now" * n, clear=True)
                self.until(lambda: not self.front.now)
                self.assertEqual(self.desk.state()["simple"]["trouble"], words)
                with self.assertRaises(Trouble) as refused:  # and where no AI reads anything before it
                    self.front.start(clear=True)
            self.assertEqual(str(refused.exception), words)
            self.assertEqual(self.desk.state()["simple"]["trouble"], words)  # also when the page has drawn itself anew before the answer came
        self.assertEqual(self.arm.went, [])

    def test_a_piece_of_the_program_that_is_gone_does_not_end_a_press_in_silence(self):
        """The packed app reads itself from its own file. When that was moved or replaced meanwhile, it raises SystemExit."""
        gone = SystemExit("[Errno 2] No such file or directory: 'Fullshift Station'")
        self.answers(test_desk.DONE)
        with patch.object(self.desk, "start", side_effect=gone):
            self.front.start(DO, clear=True)
            self.until(lambda: not self.front.now)  # an AI has read it first
            self.assertEqual(self.desk.state()["simple"]["trouble"], plain.BROKEN)
            with self.assertRaisesRegex(Trouble, "Close Fullshift and open it again"):
                self.front.start(clear=True)
        with patch.object(self.desk, "_work", side_effect=gone):
            self.front.start(clear=True)
            self.until(lambda: self.desk.phase == "ready" and self.desk.trouble)
        self.assertEqual(self.desk.trouble, plain.BROKEN)

    def test_a_person_looks_again_after_a_long_pause_and_after_a_new_start_of_the_program(self):
        self.answers(test_desk.DONE)
        self.front.start(DO, clear=True)
        self.over()
        self.front.looked -= front.IDLE + 1
        self.desk.phase = "held"  # also when it was left on hold with the page open
        self.desk.state()
        self.desk.phase = "ready"
        self.assertFalse(self.desk.state()["simple"]["clear"])
        with self.assertRaisesRegex(Trouble, "Look first"):
            self.front.start()
        self.open()
        state = self.desk.state()["simple"]
        self.assertEqual((state["clear"], state["over"]), (False, None))  # nor does yesterday's try stand on the page
        with self.assertRaisesRegex(Trouble, "Look first"):
            self.front.start()

    def test_another_job_does_not_inherit_and_the_earlier_one_comes_back(self):
        self.tell(DO, SAID)
        self.desk.job.learn("Grip lower.")
        self.desk.job.add_photo("right", b"\xff\xd8\xff\xe0 a photo")
        other = dict(SAID, means="another", do="Put the pen into the cup.", says="I put the pen into the cup.", title="Pen in the cup", right="The pen stands in the cup.", wrong="", out="")
        job = self.tell("now the pen in the cup pls", other)
        self.assertEqual((job["do"], job["says"], job["right"], job["lessons"], job["photos"]), ("now the pen in the cup pls", other["says"], other["right"], [], []))  # a person's own words stay as they are
        asked = len(self.mind.told)
        job = self.tell("put the red cube on the blue one")
        self.assertEqual((job["right"], job["lessons"], job["photos"], len(self.mind.told) - asked), (SAID["right"], ["Grip lower."], ["right-1.jpg"], 1))  # and nobody had to read it again

    def test_after_another_job_came_as_a_file_nobody_tries_the_last_one_again(self):
        self.answers(test_desk.DONE)
        self.front.start(DO, clear=True)
        self.assertEqual(self.over()["how"], "done")
        self.desk.start = lambda: (_ for _ in ()).throw(Trouble("The motors are still warm."))
        with self.assertRaisesRegex(Trouble, "still warm"):
            self.front.start()
        self.assertEqual(self.over()["how"], "done")  # nothing has started, so the page stays as it was
        other = desk.JobFile(self.home / "elsewhere")
        other.write(title="Pen", do="Put the pen into the cup.", right="It stands in the cup.")
        self.desk.job.unpack(other.pack())
        self.assertIsNone(self.over())

    def test_do_it_differently(self):
        self.tell("Put the jars into the tray, six in each.", dict(SAID, says="I put the jars into the tray, six in each.", right="All six lids are on.", wrong=""))
        self.desk.job.learn("Grip lower.")
        self.desk.job.write(press="and the machine stands still")
        four = dict(SAID, means="differently", do="Put the jars into the tray, four in each.", says="Today I put four jars into each tray.", right="All four lids are on.", wrong="")
        job = self.tell("only four in each tray today", four, differently=True)
        self.assertEqual([job[key] for key in ("do", "says", "right", "lessons", "press")], [four["do"], four["says"], four["right"], ["Grip lower."], "and the machine stands still"])
        self.assertIn(four["do"], self.mind.told[-1][0][0]["content"])  # and that is what the AI at work reads
        job = self.tell("more gently please", dict(four, means="better"), differently=True)
        self.assertEqual((job["do"], job["lessons"]), (four["do"], ["Grip lower.", "more gently please"]))
        self.assertEqual(self.tell("Put the jars into the tray, six in each.")["right"], "All six lids are on.")  # tomorrow it is six again

    def test_what_a_person_says_counts_also_when_the_ai_does_not_read_it(self):
        def broken():
            raise ValueError("The AI took too long.")
        self.tell(DO, SAID)
        job = self.tell("only in the morning", None, broken, test_desk.DONE, differently=True)
        self.assertEqual((job["do"], job["lessons"]), (DO, ["only in the morning"]))
        job = self.tell("Put the red cube on the green one.", None, broken, test_desk.DONE)
        self.assertEqual((job["do"], job["right"], job["lessons"]), ("Put the red cube on the green one.", "", ["only in the morning"]))
        job = self.tell("Fold my towels and lay them on the chair", None, broken, test_desk.DONE)
        self.assertEqual((job["do"], job["right"], job["lessons"]), ("Fold my towels and lay them on the chair", "", []))

    def test_the_job_said_anew_is_the_job_also_when_the_ai_does_not_read_it(self):
        """The arm began on the job of last night, with the new words as a remark, and the second look judged a good tower of three by six cubes."""
        def broken():
            raise ValueError("The AI took too long.")
        self.desk.job.write(title="Six", do="Stack all six cubes into one tower.", right="All six cubes stand in one tower.")
        self.desk.job.learn("Grip lower.")
        job = self.tell("Stack the three cubes into one tower", None, broken, test_desk.DONE, differently=True)
        self.assertEqual((job["do"], job["right"], job["lessons"]), ("Stack the three cubes into one tower", "", ["Grip lower."]))

    def test_a_job_that_is_whole_is_not_filled_in_again(self):
        self.desk.job.write(title="From the Office", do=DO, right="The red one stands on top.")
        self.mind.calls[:] = [test_desk.DONE]
        self.front.start(clear=True)
        self.over()
        self.assertEqual((len(self.mind.told), self.desk.job.read()["right"]), (1, "The red one stands on top."))

    def test_the_page_starts_only_with_the_tick_and_takes_a_lesson_without_yes_or_no(self):
        page = Page(self.desk)
        threading.Thread(target=page.server.serve_forever, daemon=True).start()
        self.addCleanup(page.server.server_close)
        self.addCleanup(page.server.shutdown)

        def post(path, **body):
            with urllib.request.urlopen(urllib.request.Request(page.url + path, json.dumps(body).encode(), {"Content-Type": "application/json"}), timeout=10) as reply:
                return json.loads(reply.read())
        with self.assertRaises(urllib.error.HTTPError) as refused:
            post("start", do=DO)
        self.assertIn("Look first", refused.exception.read().decode())
        with patch.object(self.front, "start", side_effect=OSError(28, "No space left on device")), self.assertRaises(urllib.error.HTTPError) as refused:
            post("start", do=DO, clear=True)
        self.assertIn(plain.FULL, refused.exception.read().decode())
        self.answers(test_desk.DONE)
        post("start", do=DO, clear=True)
        over = self.over()
        found = post("judge", id=over["id"], right=None, lesson="gone lower")
        self.assertNotIn("right", found["simple"]["over"])
        self.assertEqual(found["job"]["lessons"], ["gone lower"])
        self.assertTrue(post("judge", id=over["id"], right=True)["simple"]["over"]["right"])
        with self.assertRaises(urllib.error.HTTPError):
            post("judge", id=over["id"], right=None)

    def test_a_lesson_and_a_yes_at_the_same_time_are_both_kept(self):
        self.answers(test_desk.DONE)
        self.front.start(DO, clear=True)
        name = self.over()["id"]
        for n in range(12):  # whoever leaves the field by pressing Yes sends both at once
            path = self.home / "tries" / name / "try.json"
            path.write_text(json.dumps({key: one for key, one in json.loads(path.read_text()).items() if key not in ("right", "lesson")}))
            both = [threading.Thread(target=self.desk.judge, args=given) for given in ((name, None, "gone lower"), (name, True, ""))]
            [one.start() for one in both], [one.join(10) for one in both]
            row = json.loads(path.read_text())
            self.assertEqual((row.get("right"), row.get("lesson")), (True, "gone lower"), n)

    def test_an_arm_that_hangs_gets_up_with_the_same_press(self):
        self.desk.job.write(do=DO, right=SAID["right"])
        self.arm.at["x"] = .3
        self.open()
        self.assertEqual((self.desk.phase, self.desk.state()["simple"]["hangs"], self.arm.went), ("held", True, []))
        self.mind.calls[:] = [test_desk.DONE]
        self.front.start(clear=True)
        self.until(lambda: self.desk.tries())
        self.over()
        self.assertEqual(self.arm.went[:3], ["take", "rest", "take"])
        self.assertTrue(self.desk.tries()[-1]["done"])

    def test_an_arm_that_hangs_goes_on_however_long_it_takes_to_say_where_it_is(self):
        """When it is back, the desk is on hold until it has read whether the arm rests. That is no reason to give up."""
        self.desk.job.write(do=DO, right=SAID["right"])
        self.arm.at["x"] = .3
        self.open()
        rests = self.arm.resting
        self.arm.resting = lambda: (time.sleep(.2), rests())[1]
        self.mind.calls[:] = [test_desk.DONE]
        self.front.start(clear=True)
        self.until(lambda: self.desk.phase == "ready" and not self.front.now)
        self.assertTrue(self.desk.tries() and self.desk.tries()[-1]["done"])

    def test_it_says_stopped_only_once_the_arm_stands_still(self):
        self.desk.job.write(do=DO, right=SAID["right"])
        self.arm.pace, slides = 5, iter([.03, .02, .01])
        self.mind.calls[:] = [("move", {"steps": [{"x": .3}]})]
        self.front.start(clear=True)
        self.until(lambda: {"x": .3} in self.arm.went)
        read = self.arm.read
        self.arm.read = lambda: {**read(), "x": .25 + next(slides, 0)}  # it goes on for a moment, as the real one does
        self.desk.stop()
        seen = []
        self.until(lambda: seen.append(self.desk.state()) or seen[-1]["phase"] == "held")
        self.assertTrue(all(one["ending"] for one in seen[:-1]), [one["phase"] for one in seen])
        self.assertIsNone(next(slides, None))
        self.assertEqual((seen[-1]["ending"], seen[-1]["simple"]["held"]), (False, "person"))

    def test_a_hand_that_the_watcher_saw_is_not_a_person_who_stopped_it(self):
        self.desk.job.write(do=DO, right=SAID["right"])
        self.mind.calls[:] = [("move", {"steps": [{"x": .3}]}), lambda: setattr(self.arm, "pace", 3) or ("move", {"steps": [{"x": .35}]})]
        self.front.start(clear=True)
        self.until(lambda: {"x": .35} in self.arm.went)
        self.desk.along, self.desk.trouble = SimpleNamespace(ended="It saw a hand.", line=None), "It saw a hand."
        self.desk.stopped.set()
        self.until(lambda: self.desk.phase == "held")
        said = self.desk.state()["simple"]
        self.assertEqual((said["held"], said["seen"]), ("program", "It saw a hand."))
        self.arm.pace = .02
        self.desk.back(True)
        self.until(lambda: self.desk.phase == "ready")
        self.assertIsNone(self.desk.state()["simple"]["seen"])

    def test_a_closed_page_is_not_a_person_who_stopped_it(self):
        self.desk.job.write(do=DO, right=SAID["right"])
        self.mind.calls[:] = [("move", {"steps": [{"x": .3}]}), lambda: setattr(self.arm, "pace", 3) or ("move", {"steps": [{"x": .35}]})]
        with patch.object(desk, "GONE", 1):
            self.front.start(clear=True)
            self.until(lambda: self.desk.phase == "held")
        self.arm.pace = .02
        self.assertEqual(self.desk.state()["simple"]["held"], "program")
        self.desk.back(True)
        self.until(lambda: self.desk.phase == "ready")
        self.assertEqual(self.desk.state()["simple"]["over"]["title"], "Please keep this page open.")

    def test_a_motor_that_gave_up_and_an_arm_that_is_lost_are_not_the_same(self):
        for lost in (False, True):
            self.arm.fault, self.arm.gone, self.arm.pace = None, False, .3
            self.arm.at = dict(test_desk.REST)
            self.open()
            self.desk.job.write(do=DO, right=SAID["right"])
            self.mind.calls[:] = [("move", {"steps": [{"x": .3}]})]
            self.front.start(clear=True)
            self.until(lambda: {"x": .3} in self.arm.went)
            self.arm.went.clear()
            if lost:
                self.arm.gone = True
            else:
                self.arm.fault = "Motor 2 does not move."
                self.desk.stop()
            self.until(lambda: self.desk.state()["desk"]["broken"])
            self.assertEqual(self.desk.state()["desk"]["broken"], "lost" if lost else "motor")
        self.assertEqual(self.desk.state()["desk"]["broken"], "lost")

    def test_nobody_is_asked_to_hold_an_arm_that_still_moves(self):
        """After a fault nothing more is sent, and the last movement may go on for some seconds. "Hold my arm" is only for one that stands still."""
        self.desk.job.write(do=DO, right=SAID["right"])
        self.arm.pace, places = .3, iter([.23, .25, .27, .29, .31])
        self.mind.calls[:] = [("move", {"steps": [{"x": .3}]})]
        self.front.start(clear=True)
        self.until(lambda: {"x": .3} in self.arm.went)
        read, last = self.arm.read, []

        def slides():
            last.append(next(places, .31))
            return {**read(), "x": last[-1]}
        self.arm.read, self.arm.fault = slides, "Motor 2 does not move."
        with patch.object(desk, "SETTLES", .1):
            self.desk.stop()
            self.until(lambda: self.desk.state()["desk"]["broken"])
        self.assertEqual((self.desk.state()["desk"]["broken"], last[-2:]), ("motor", [.31, .31]))

    def test_an_arm_that_asks_waits_for_as_long_as_it_takes(self):
        self.desk.job.write(do=DO, right=SAID["right"])
        self.mind.calls[:] = [("ask", {"question": "Where should it go?", "answers": ["Leave it", "In the left box", "x"]}), test_desk.DONE]
        with patch.object(agent.Hands, "patience", 1):  # behind a guard it would go on after that
            self.front.start(clear=True)
            self.until(lambda: self.desk.state()["question"])
            time.sleep(.6)
            self.assertEqual((self.desk.state()["question"], self.desk.state()["answers"]), ("Where should it go?", ["Leave it", "In the left box"]))
        self.desk.tell("Leave it")
        self.over()
        self.assertIn("The person answers: Leave it", json.dumps(self.mind.told))

    # ------------------------------------------------------------ which camera is which

    def cameras(self, *answers, found=("mac:1", "mac:2"), names=None):
        """A desk that starts now, and what the AI says of its cameras."""
        self.mind = test_desk.Mind(*answers)
        with patch.object(time, "sleep", lambda s, real=time.sleep: real(min(s, .05))):
            made = desk.Desk(self.home, self.arm, [dict(source=one, **({"name": names[one]} if names else {})) for one in found], [test_desk.ENTRY], None, test_desk.Camera)
            self.addCleanup(made.quit)
            self.until(lambda: not made.looking)
        return made

    def test_nobody_has_to_say_which_camera_is_which(self):
        (self.home / "cell.json").unlink()
        made = self.cameras(("cameras", {"camera1": "side", "camera2": "above"}))
        self.assertTrue(made.confirmed)
        self.assertEqual({role: one["source"] for role, one in made.eyes.cameras.items()}, {"side": "mac:1", "above": "mac:2"})
        self.assertEqual(len(self.cameras().eyes.views), 2)
        self.assertTrue(self.cameras().confirmed)  # no answer, but the same cameras by names that stay
        self.assertTrue(self.cameras(("cameras", {"side": "side", "above": "above"})).confirmed)
        doubt = self.cameras(("cameras", {"side": "above", "above": "side"}))  # somebody has moved them
        self.assertFalse(doubt.confirmed)
        self.assertEqual(doubt.state()["desk"]["guess"], {"above": "side", "side": "above"})
        doubt.cameras({"above": "above", "side": "side"})  # a person says that it is wrong, once
        for answer in (("cameras", {"side": "above", "above": "side"}), None, ("cameras", {"side": "above", "above": "side"})):
            made = self.cameras(answer)
            self.assertEqual((made.confirmed, made.eyes.cameras["above"]["source"]), (True, "mac:2"))

    def test_an_ai_that_cannot_tell_leaves_it_to_a_person(self):
        for answer in (None, ("cameras", {"camera1": "above", "camera2": "above"}), ("cameras", {"camera1": "none", "camera2": "none"}), ("cameras", {"camera1": 7})):
            (self.home / "cell.json").unlink(missing_ok=True)
            self.assertFalse(self.cameras(answer).confirmed, answer)

    def test_it_asks_for_a_camera_above_until_there_is_one(self):
        (self.home / "cell.json").unlink()
        light = [10]

        class Room(test_desk.Camera):
            def read(self):
                time.sleep(.02)
                return test_desk.np.full((48, 64, 3), light[0], test_desk.np.uint8), None, None
        self.mind = test_desk.Mind(("cameras", {"camera1": "side"}), ("cameras", {"camera1": "above"}))
        made = desk.Desk(self.home, self.arm, [dict(source="mac:1")], [test_desk.ENTRY], None, Room)
        self.addCleanup(made.quit)
        self.until(lambda: made.state()["desk"]["needs"])
        time.sleep(.3)
        self.assertEqual((made.confirmed, len(self.mind.told)), (False, 1))  # and the AI is not asked again as long as nothing changes
        light[0] = 200  # somebody hangs it up over the desk
        self.until(lambda: made.confirmed)
        self.until(lambda: not made.looking)
        self.assertEqual((made.eyes.views, len(self.mind.told), made.state()["desk"]["needs"]), (("above",), 2, None))

    def test_the_computers_own_camera_and_phones_are_never_opened_and_unknown_ones_go_to_no_ai(self):
        (self.home / "cell.json").unlink()
        made = self.cameras(("cameras", {"camera1": "above"}), found=("0", "1", "2"), names={"0": "FaceTime HD Camera", "1": "HD USB Camera", "2": "Anna's iPhone Camera"})
        self.assertEqual([one["source"] for one in made.eyes.cameras.values()], ["1"])
        (self.home / "cell.json").unlink()
        made = self.cameras(("cameras", {"camera1": "above"}), found=("0", "1"))
        self.assertEqual((made.confirmed, self.mind.told), (False, []))
        (self.home / "cell.json").unlink(missing_ok=True)
        made = self.cameras(("cameras", {"camera1": "above"}), found=("0",), names={"0": "Integrated Webcam"})  # there is no other
        self.assertEqual((made.confirmed, self.mind.told), (False, []))


class Pair:
    """Two arms on hold or not, and nothing that moves."""

    def __init__(self, *_, **__):
        self.fault = self.reason = self.attempt = self.finished = None

    run = lambda self: self
    protected = resting = lambda self: True
    report = close = lambda self: None
    done = lambda self, attempt: True
    renew = lambda self, attempt, lease: not self.fault

    def start(self, kind, name, lease):
        self.attempt = name
        return True

    def stop(self, attempt, code=None):
        self.fault = self.fault or self.reason or "The arms hold."

    def again(self, confirmed):
        self.fault = self.reason = None
        self.attempt = "back"
        return "back" if confirmed else None


class BehindAGuard(unittest.TestCase):
    """The same press on a robot of a site: two arms, a guard, and the AI that Fullshift chose."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.mind, self.began = test_desk.Mind(("sheet", SAID)), threading.Event()
        reach = SimpleNamespace(arm=YAM, range=[[(-1, 1)] * 6] * 2, one=False)
        eyes = SimpleNamespace(views=("above",), alive=lambda: (0, {}), look=lambda: {"above": b""}, words="", close=lambda: None)
        for one in (patch.object(robot, "Pair", Pair), patch.object(agent, "work", self.work), patch.object(agent, "Hands", lambda *_, **__: SimpleNamespace(
                asked=None, closed=True, sides=(), saw=[], home=lambda slow: None, tell=lambda words: None))):
            one.start()
            self.addCleanup(one.stop)
        self.robot = robot.Robot(folder.name, [SimpleNamespace(heat=lambda: 30)] * 2, eyes, None, reach, lambda: True, right=(0, 0, 0), brain=self.mind)
        self.addCleanup(self.robot.quit)

    def work(self, hands, brain, *, stopped, **_):
        self.robot._note(kind="call", tool="move", given={"say": "Going over the red cube", "steps": [{}]})
        self.began.set()
        stopped.wait(10)
        return dict(done=False, note="It was stopped.", ended="stopped", tokens=[0, 0])

    def until(self, phase):
        end = time.monotonic() + 10
        while self.robot.phase != phase or self.robot.now:
            self.assertLess(time.monotonic(), end, self.robot.phase)
            time.sleep(.01)

    def test_start_stop_and_back(self):
        with self.assertRaisesRegex(Trouble, "Look first"):
            self.robot.front.start(DO)
        self.robot.front.start(DO, clear=True)
        self.assertTrue(self.began.wait(10))
        state = self.robot.state()
        self.assertEqual((state["simple"]["line"], state["job"]["right"], state["simple"]["usd"]), ("Going over the red cube", SAID["right"], None))
        self.robot.stop()
        self.until("held")
        self.assertIsNone(self.robot.state()["simple"]["over"])
        self.robot.back(True)
        self.until("ready")
        self.assertEqual(self.robot.state()["simple"]["over"]["how"], "stopped")
        self.assertTrue(self.robot.state()["simple"]["clear"])

    def test_the_page_and_its_stop_go_on_while_arms_are_connected_again(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        self.robot.job.write(do=DO, right=SAID["right"])
        began, start = self.began, self.robot.start
        self.robot.start = lambda: (gate.wait(10), start())  # as when a guard has cut the power, and each hand opens and closes once
        threading.Thread(target=self.robot.front.start, kwargs=dict(clear=True), daemon=True).start()
        end = time.monotonic() + 5
        while not self.robot.front.now and time.monotonic() < end:
            time.sleep(.01)
        begun = time.monotonic()
        state = self.robot.state()["simple"]
        self.assertEqual((state["reading"], state["line"]), (True, "Getting ready"))
        self.robot.stop()
        self.assertLess(time.monotonic() - begun, 2)
        gate.set()
        self.assertTrue(began.wait(10))
        self.until("held")  # the Stop that came before it had started still counts

    def test_stop_while_it_looks_at_the_cameras_is_at_once_and_nothing_starts(self):
        """That look takes a third of a second, and some seconds when a camera hangs."""
        looks, gate = threading.Event(), threading.Event()
        self.addCleanup(gate.set)
        self.robot.job.write(do=DO, right=SAID["right"])
        self.robot.health.look = lambda: (looks.set(), gate.wait(10), [])[2]
        start = threading.Thread(target=self.robot.front.start, kwargs=dict(clear=True), daemon=True)
        start.start()
        self.assertTrue(looks.wait(5))
        begun = time.monotonic()
        threading.Timer(1.5, gate.set).start()
        self.robot.stop()
        self.assertLess(time.monotonic() - begun, 1)
        self.assertTrue(self.robot.state()["simple"]["reading"])  # the page shows Stop meanwhile
        start.join(10)
        self.assertEqual((self.began.is_set(), self.robot.phase, self.robot.state()["simple"]["unmoved"]), (False, "ready", True))
        self.robot.front.start(clear=True)  # and the next press is a new one
        self.assertTrue(self.began.wait(10))
        self.robot.stop()


if __name__ == "__main__":
    unittest.main()
