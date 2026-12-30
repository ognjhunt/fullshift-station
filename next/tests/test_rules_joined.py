"""The rules together with what stands beside them: the watcher, the bell and its Office, a batch, and the front of the page.

No AI, no arm and no Office is real here. The watcher's answers, the arms and the check-in are pretended."""

import io
import json
import tempfile
import threading
import time
import unittest
import zipfile
from types import SimpleNamespace
from unittest.mock import patch

try:
    import numpy  # noqa: F401
    import PIL  # noqa: F401
except ImportError:
    raise unittest.SkipTest("Needs numpy and pillow")

from station import along, batch, brains, check, plain, rules
from station.files import Trouble
from tests import test_stops, toy
from tests.pretend_batch import World, quick
from tests.test_along import FELL, Looks
from tests.test_batch import CLEAN

STRANGE, DENTED = {"strange": 0.97}, {"damaged": 0.97, "danger": 0.05}


class Watcher(Looks):
    """One look after the other, at a robot that has rules."""

    def begin(self, *views, on=(), **more):
        super().begin(*views, on=on, **more)
        self.reports = []
        self.hands.watch = self.watch = rules.Watch([[], []], lambda one, what, note="": self.reports.append((one["word"], what)))
        self.watch.hands = SimpleNamespace(note=lambda **event: self.notes.append(event), result=None)
        self.along = along.Along(self, dict(do="Stack the red cube on the blue block.", right="", wrong=""), self.eyes, self.hands, self.folder,
                                 hold=lambda why: self.told.append(("hold", why)), end=lambda why: self.told.append(("end", why)), note=lambda **event: self.notes.append(event), **more)

    def look(self, times=1, **says):
        super().look(times, **{"strange": 0.02, "damaged": 0.02, "danger": 0.02, **says})

    def test_what_fell_is_told_in_one_sentence_with_where_and_stops_nothing(self):
        """The rule of the site counts, and the AI at work hears of it once and from there."""
        self.look(2)
        self.look(4, **FELL)
        self.assertEqual((self.told, self.along.heard(), self.reports), ([], None, [("Dropped", "begun")]))
        self.assertTrue(self.watch.stops)
        said = self.watch.first()[0]
        self.assertIn("TROUBLE 1: Dropped. The watcher saw: The red cube fell, slipped out of the hand or was pushed away. Now it is beside its goal. The rule here: Set it aside.", said)
        self.assertIn('call settle with "not so"', said)
        self.assertEqual([note["kind"] for note in self.notes], ["trouble"])  # the page says it once, too
        self.assertEqual([one["what"] for one in self.along.summary()["saw"]], ["fell"])

    def test_what_it_cannot_name_stays_open(self):
        self.look()
        self.look(3, fell=0.97, where=None)
        self.assertIn("One of the things fell", self.watch.first()[0])

    def test_the_third_grip_that_fails_at_one_place(self):
        """The hands' own feeling tells the rules of it, and of what slips out."""
        for _ in range(4):
            self.along.gripped([{"left": {"x": 0.3, "y": 0.1, "open": 90}}, {"left": {"open": 0}}], [])
        self.assertIsNone(self.along.heard())

    test_a_thing_that_slips_out_on_the_way = test_the_third_grip_that_fails_at_one_place

    def test_a_strange_thing_and_a_damaged_one(self):
        self.look(2)
        self.assertTrue({"strange", "damaged"} <= set(self.asked[-1]) and "danger" not in self.asked[-1])
        self.look(1, **STRANGE)
        self.assertEqual(self.reports, [])  # one look is no look
        self.look(3, **STRANGE)
        self.assertEqual([(one["word"], one["rule"], one["state"]) for one in self.watch.troubles], [("Strange", "Leave it. Tell the person here.", "open")])
        self.look(2)
        self.look(3, **DENTED)
        self.assertIn("danger", self.asked[-1])
        self.assertEqual((self.watch.troubles[1]["word"], self.watch.troubles[1]["state"]), ("Doubt", "open"))
        self.assertEqual(self.told, [])

    def test_a_broken_thing_is_a_stop(self):
        self.look(2)
        self.look(2, damaged=0.97, danger=0.6)
        self.assertEqual([(one["word"], one["state"]) for one in self.watch.troubles], [("Broken", "person")])

    def test_not_sure_stops_nothing_and_is_written_down(self):
        self.look(2)
        self.look(5, strange=0.7, damaged=0.6, fell=0.8, **{"red-now": {"fallen or pushed": 0.6, "hard to tell": 0.4}})
        self.assertEqual((self.watch.troubles, self.told, self.along.heard()), ([], [], None))
        rows = (self.folder / "looks.jsonl").read_text()
        self.assertIn('["strange", false]', rows)
        self.assertIn('["damaged", false]', rows)

    def test_what_looked_so_from_the_start_is_how_it_is_here(self):
        self.look(6, **STRANGE, **DENTED)  # such as an open box that the things go into
        self.assertEqual(self.watch.troubles, [])

    def test_one_thing_is_one_trouble(self):
        self.look(2)
        self.watch._begin("Dropped", "The left hand lost what it held.", "program", "", False)
        self.watch.first()
        self.look(3, **FELL)
        self.assertEqual((len(self.watch.troubles), self.along.heard()), (1, None))  # the hand had felt it
        self.watch.troubles[0].update(state="settled", how="set aside")
        self.look(2)
        self.look(3, **FELL)  # where a rule wanted it to be
        self.assertEqual(len(self.watch.troubles), 1)
        self.assertIn("the red cube fell", self.along.heard())  # the AI at work hears it as before, and decides

    def test_after_the_end_nothing_begins(self):
        self.look(2)
        self.watch.close()
        self.look(3, **FELL)
        self.assertEqual(self.watch.troubles, [])


for name in [name for name in dir(Looks) if name.startswith("test_") and name not in vars(Watcher)]:
    if "opencv" in name or "with_any_names" in name:  # long and the same with rules, and one that counts the questions
        setattr(Watcher, name, None)


class OneTry(unittest.TestCase):
    def saw(self, act, word="Dropped", words="The green block fell.", danger=False, house=()):
        """A try in which the watcher reports this, once `act` asks for it."""
        self.robot = toy.make(self, lambda call: act(call, lambda: self.robot.hands.watch.saw(word, words, danger)), house=house)
        last = toy.run(self.robot)
        self.desk = self.robot.desk
        return last

    def test_it_ends_the_movement_and_the_rule_counts(self):
        """The hand picks up what fell, sets it aside, and only then the job goes on."""
        said = []

        def act(call, saw):
            threading.Timer(0.15, saw).start()
            said.append(call("move", steps=[{"left": dict(x=0.3 + 0.05 * (n % 2), y=0.0, z=0.2)} for n in range(12)]))
            said.append(call("finish", done=True, note="Fine"))
            call("move", steps=toy.take(toy.GREEN))
            call("move", steps=toy.put(0.2, 0.4))
            said.append(call("settle", trouble=1, how="set aside", note="On the left"))
            call("finish", done=True, note="Fine")
            call("finish", done=True, note="Fine")
        last = self.saw(act)
        self.assertIn("because something went wrong", said[0])
        self.assertIn("TROUBLE 1: Dropped. The watcher saw: The green block fell. The rule here: Set it aside.", said[0])
        self.assertIn("job is not done", said[1])
        self.assertIn("is settled", said[2])
        self.assertEqual((last["done"], last["but"]), (True, ["Dropped: something was set aside."]))
        front = self.robot.front.state(self.robot.tries(), self.robot.job.read())
        self.assertEqual((front["news"], front["waits"], front["wrong"]), (["Something fell down. I set it aside."], None, None))

    def test_where_the_watcher_is_wrong_good_work_goes_on_and_it_is_written_down(self):
        def act(call, saw):
            saw()
            self.assertIn('"not so"', call("look"))
            self.assertIn("is settled", call("settle", trouble=1, how="not so", note="It stands where it was"))
            call("finish", done=False, note="Fine")
        self.saw(act)
        row = self.desk.rows[0]
        self.assertEqual((row["how"], row["kept"], row["by"]), ("not so", "not sure", "watcher"))
        event = self.desk.more()["events"][0]
        self.assertEqual((event["how"], event["by"]), ("noted", "AI"))  # words that the Office knows
        self.assertNotIn("but", self.robot.tries()[-1])

    def test_nobody_gets_past_what_a_hand_has_felt_or_past_a_danger_in_that_way(self):
        def act(call, saw):
            self.robot.cell_.slippery.add("red")
            call("move", steps=toy.take(toy.RED))
            self.assertIn("not what the rule says", call("settle", trouble=1, how="not so", note="All is well"))
            call("finish", done=False, note="Fine")
        self.saw(act)

        def other(call, saw):
            saw()
            self.assertIn("A person takes over", call("settle", trouble=1, how="not so", note="All is well"))
            call("finish", done=False, note="Fine")
        self.saw(other, "Broken", "One of the things looks broken.", True)
        self.assertEqual(self.desk.rows[-1]["state"], "person")
        with self.assertRaisesRegex(Trouble, "Broken"):
            self.robot.start()

    def test_what_the_page_says_while_and_after(self):
        lines = []

        def act(call, saw):
            saw()
            lines.append(self.robot.front.state([], self.robot.job.read())["wrong"])
            call("settle", trouble=1, how="left", note="It lies there")
            lines.append(self.robot.front.state([], self.robot.job.read())["wrong"])
            call("finish", done=False, note="Fine")
        self.saw(act, "Strange", "A phone lies there.")
        self.assertEqual(lines, ["Something lies here that is not part of the job. I leave it where it is.", None])
        name = self.desk.own("Broken", "A jar lies in pieces.")
        front = self.robot.front.state(self.robot.tries(), self.robot.job.read())
        self.assertEqual({key: front["waits"][key] for key in ("title", "words", "care", "tell", "sent")},
                         dict(title="Something is broken.", words="A jar lies in pieces.", care="Use a brush and a dustpan, not your hands.", tell=["manager"], sent=False))
        self.assertEqual(front["news"], ["Something lies here that is not part of the job. I left it where it is."])
        self.desk.pressed()  # somebody pressed for the next thing: that is seen now, and what somebody has to deal with is not dealt with by it
        front = self.robot.front.state(self.robot.tries(), self.robot.job.read())
        self.assertEqual((front["news"], front["waits"]["id"]), ([], name))
        self.desk.dealt(name)
        self.assertIsNone(self.robot.front.state(self.robot.tries(), self.robot.job.read())["waits"])

    def test_the_name_of_an_ai_stays_out_of_the_list(self):
        def act(call, saw):
            call("trouble", what="Strange", words="Claude sees a phone here", danger=False)
            call("settle", trouble=1, how="left", note="GPT-5 left it")
            call("finish", done=False, note="Fine")
        self.saw(act)
        text = json.dumps(self.desk.log.lines()) + json.dumps(self.desk.shown()) + json.dumps(self.desk.more())
        self.assertIn("the robot sees a phone here", text)
        self.assertNotIn("Claude", text)
        self.assertNotIn("GPT", text)

    def test_every_word_of_a_basic_has_a_plain_sentence(self):
        for word in rules.BASICS:
            if word not in plain.OWN:
                self.assertIn(word, plain.WRONG)
        for how in rules.HOW:
            self.assertTrue(how == "cannot" or how in plain.DID, how)


class Office(test_stops.Told):
    """One check-in for the bell and the rules, at an Office that knows the rules, only the bell, or neither."""

    def make(self, listen=0.3):
        return super().make(listen)

    def last(self, key):
        return next((body[key] for _, body in reversed(self.office.heard) if key in body), None)

    def told(self, word):
        """Whom the rules let the Office call for it, over all check-ins."""
        return {who for _, body in self.office.heard for event in body.get("events", []) if event["what"] == word for who in event["to"]}

    def knows(self, *words):
        self.office.known = test_stops.Office.NEW | set(words)

    def test_a_hold_is_called_for_once(self):
        self.knows("events")
        (self.robot.home / "house.md").write_text("## If something goes wrong\n\n- On hold: stop. Tell the manager and Fullshift.\n")
        self.out()
        self.shut = False
        self.until(lambda: self.last("events") and self.office.stops())
        self.assertEqual((self.office.stops()[0]["code"], self.last("needs")), ("guard", "site"))
        self.assertEqual(self.told("On hold"), {"fullshift"})  # the stop itself calls somebody of the site
        with patch.object(rules, "WAIT", -1):
            self.robot.desk.look()
        self.assertEqual(self.robot.desk.rows[-1]["to"], ["manager", "fullshift"])

    def test_what_the_manager_has_seen_is_heard_also_when_there_is_nothing_new_to_tell(self):
        self.knows("events")
        name = self.robot.desk._begin("Dropped", "It lies there.", "program", "Leave it. Tell the manager.", ["manager"], "settled", "left")
        self.until(lambda: self.told("Dropped") and not self.robot.desk.owed)
        self.office.answer["seen"] = [name]
        self.until(lambda: self.robot.desk._row(name)["seen"])
        self.until(lambda: any(event["seen"] for _, body in self.office.heard for event in body.get("events", [])))  # and the Office hears that the page knows

    def test_an_office_that_knows_the_bell_but_no_rules_hears_the_bell(self):
        self.out()
        self.shut = False
        self.until(lambda: self.office.stops())
        self.assertFalse(any("events" in body for _, body in self.office.heard))
        self.until(lambda: self.robot.desk.shown()["rules"]["mute"])
        self.assertFalse(self.robot.bell.old)
        self.assertEqual(brains.current(self.robot.home).name, test_stops.AI["name"])

    def test_rules_that_break_cost_no_stop_its_words(self):
        self.knows("events")
        with patch.object(self.robot.desk, "more", side_effect=RuntimeError):
            self.out()
            self.shut = False
            self.until(lambda: self.office.stops())
        self.assertEqual(self.office.stops()[0]["code"], "guard")

    def test_an_office_that_knows_neither_still_names_the_ai(self):
        self.office.known = test_stops.Office.OLD
        self.out()
        self.shut = False
        self.until(lambda: self.robot.bell.old)
        self.assertEqual(brains.current(self.robot.home).name, test_stops.AI["name"])
        self.assertEqual(self.robot.desk.more(), {})

    def ended(self, *rules_):
        """A batch whose last round left something for a person."""
        robot = self.robot
        (robot.home / "house.md").write_text("## If something goes wrong\n\n" + "".join(f"- {one}\n" for one in rules_))
        name = robot._name()
        robot.now = dict(id=name)
        robot.desk.own("Broken" if not rules_ else rules_[0].partition(":")[0], "It lies there.")
        robot.now = None
        robot.batch.row = dict(id=robot._name(), at=time.time(), words="w", seconds=5, rounds=[dict(id=name, went="wrong")], events=[], state="running", why=None, say=None)
        robot.batch.running, robot.phase = True, "between"
        robot.batch._over("trouble", robot.batch._wrong())
        self.assertIn("Take it away or put it right", robot.batch.row["say"])
        return name

    def test_a_batch_that_a_rule_ended_calls_the_manager_once(self):
        self.knows("events")
        self.ended()  # broken: the manager hears of it by the rule
        self.until(lambda: self.told("Broken"))
        time.sleep(0.8)
        self.assertEqual((self.told("Broken"), self.office.stops()), ({"manager"}, []))

    def test_or_by_the_end_of_the_batch_where_the_rule_tells_nobody_who_is_not_here(self):
        self.knows("events")
        self.ended("The box is full: stop. Tell the person here.")
        self.until(lambda: self.office.stops())
        self.assertEqual((self.office.stops()[0]["code"], self.last("needs")), ("waits", "site"))
        with patch.object(rules, "WAIT", -1):
            self.robot.desk.look()
        time.sleep(0.5)
        self.assertEqual(self.told("The box is full"), {"here"})

    def test_an_older_office_calls_somebody_for_it_all_the_same(self):
        self.ended()
        self.until(lambda: self.office.stops())
        self.assertEqual((self.office.stops()[0]["code"], self.last("why")), ("waits", "Something is broken. Take it away or put it right, then go on."))
        time.sleep(0.5)
        self.assertEqual(len({stop["id"] for stop in self.office.stops()}), 1)


for name in [name for name in dir(test_stops.Told) if name.startswith("test_")]:  # they have run in their own file
    setattr(Office, name, None)


class Rounds(unittest.TestCase):
    """In a batch a rule counts as in a single try."""

    def test_a_round_with_trouble_is_no_good_round(self):
        well = {**CLEAN, "right": True, "left": True, "wrong": False, "over": False}
        turn = dict(end="finished", done=True, left=True)
        self.assertEqual(batch.decide(turn, [well]), ("go on", "right", None))
        self.assertEqual(batch.decide(dict(turn, wrong=True), [well]), ("go on", "wrong", None))
        self.assertEqual(batch.decide(dict(turn, wrong=True), [well], ["right", "wrong"]), ("end", "wrong", "twice"))
        self.assertEqual(batch.decide(dict(turn, wrong=True), [well], ["wrong", "right", "wrong", "right"]), ("end", "wrong", "too many"))
        none = {**well, "left": False, "over": True}
        self.assertEqual(batch.decide(dict(turn, wrong=True, left=False), [none]), ("end", "wrong", "all done"))
        self.assertEqual(batch.decide(dict(turn, end="trouble", wrong=True), []), ("end", "wrong", "trouble"))
        aside = dict(turn, wrong=True, done=False)  # the thing of this round lies aside, and no other one was done
        self.assertEqual(batch.decide(aside, [dict(well, right=False)]), ("go on", "wrong", None))
        self.assertEqual(batch.decide(dict(aside, left=False), [dict(none, right=False)]), ("end", "wrong", "all done"))
        self.assertEqual(batch.decide(aside, [dict(well, right=False)], ["wrong"]), ("end", "wrong", "twice"))
        self.assertEqual(batch.decide(dict(turn, wrong=True), [dict(well, right=False)] * 2), ("ask", "unsure", "is it right"))  # it says that it did one, and nobody sees it
        for sign in ("person", "strange"):  # whatever ends it there, such a round is not right
            self.assertEqual(batch.decide(dict(turn, wrong=True), [dict(well, **{sign: True})] * 2), ("end", "wrong", sign))

    def run_(self, troubles, rounds=(2,)):
        """A batch of four, with this in its second round, or in these."""
        world, folder = World(4), tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for one in quick(lambda: world):
            one.start()
            self.addCleanup(one.stop)
        self.robot = robot = world.robot(folder.name)
        self.hidden = []  # what the checker is told
        world.sees = lambda says, again, begun: self.hidden.append(list(robot.batch.aside))
        troubles = [dict(one, id=n) for n, one in enumerate(troubles)]
        rows = [dict(one, words="", **{"try": None}) for one in troubles]
        robot.desk = SimpleNamespace(rows=rows, check=lambda: None)
        work = robot._try

        def try_(this):
            if this["round"] in rounds:
                for row in rows:
                    row["try"] = robot.now["id"]
            work(this)
        robot._try = try_
        old = type(robot).__setattr__

        class With(type(robot)):
            def __setattr__(self, key, value):
                if key == "last" and value and value.get("round") in rounds:
                    value["troubles"] = troubles
                old(self, key, value)
        robot.__class__ = With
        robot.batch.start()
        return robot.until_over()

    def test_what_was_picked_up_again_goes_on_and_counts_as_not_right(self):
        row = self.run_([dict(word="Dropped", rule="Pick it up first.", state="settled", how="picked up")])
        self.assertEqual((row["why"], [one["went"] for one in row["rounds"]]), ("all done", ["right", "wrong", "right", "right"]))

    FELL = dict(word="Dropped", rule="Set it aside.", state="settled", how="set aside", note="The red can, on the left.", at=[0.2, 0.3])

    def test_it_goes_on_beside_what_fell_and_says_at_the_end_what_lies_there(self):
        row = self.run_([self.FELL])
        self.assertEqual((row["state"], row["why"], [one["went"] for one in row["rounds"]]), ("over", "all done", ["right", "wrong", "right", "right"]))
        self.assertEqual(row["aside"], [dict(id=0, word="Dropped", note="The red can, on the left.", at=[0.2, 0.3], **{"try": row["rounds"][1]["id"]})])
        self.assertEqual((row["rounds"][1]["trouble"], "trouble" in row["rounds"][0]), (["Dropped"], False))
        self.assertEqual(self.robot.batch.state([])["say"], "Nothing is left. One thing lies aside: the red can, on the left (it fell down).")
        self.assertEqual([len(one) for one in self.hidden], [0, 0, 1, 1, 1])  # the checker knows from that round on
        self.robot.batch.start()  # the next batch begins without it: who presses has read what lies there
        self.robot.until_over()
        self.assertEqual(self.robot.batch.aside, [])

    def test_twice_in_a_row_ends_it_and_what_is_strange_or_for_a_person_at_once(self):
        row = self.run_([self.FELL], rounds=(2, 3))
        self.assertEqual((row["why"], [one["went"] for one in row["rounds"]]), ("twice", ["right", "wrong", "wrong"]))
        self.assertIn("Two things lie aside: ", self.robot.batch.state([])["say"])
        for one in (dict(word="Strange", state="settled", how="left"), dict(word="Strange", state="settled", how="set aside"), dict(word="Dropped", state="person", how="cannot"),
                    dict(word="The box is full", state="settled", how="left")):
            row = self.run_([dict(one, rule=""), self.FELL])
            self.assertEqual((row["state"], row["why"], len(row["rounds"])), ("stopped", "trouble", 2), one)
            self.assertNotIn("fell down. I set it aside", row["say"])  # that is said with where it lies

    def test_a_yes_does_not_make_a_round_right_in_which_something_fell(self):
        row = self.run_([self.FELL])
        row.update(state="asks", rounds=row["rounds"][:2])
        self.robot.batch.answer(True)
        self.assertEqual(row["rounds"][1]["went"], "wrong")

    def test_a_note_changes_nothing(self):
        row = self.run_([dict(word="Slow", rule="Go on.", state="settled", how="noted")])
        self.assertEqual([one["went"] for one in row["rounds"]], ["right"] * 4)


class WholeBatch(unittest.TestCase):
    """The real program with its batch, its rules and its page's words. Only the arms, the AI and the checker are pretended."""

    def batch(self, act, house=(), last=3):
        self.rounds, self.robot, self.asked = 0, None, []

        def one(call):
            self.rounds += 1
            act(call, self.rounds)
        with patch.object(toy.Cell, "cameras", dict.fromkeys(toy.VIEWS, {}), create=True):
            self.robot = robot = toy.make(self, one, house=house)
            robot.job.write(round="Put one block in the tray.", over="No block is left.")
            says = lambda ai, job, *given, **more: self.asked.append(job) or dict(
                says={**CLEAN, "left": self.rounds < last, "right": True, "wrong": False, "over": self.rounds >= last}, chances={}, tokens=[1, 0], usd=0.0, seconds=0.1)
            with patch.object(batch.Batch, "missing", lambda *_: None), patch("station.batch.check.look", says), patch.object(batch, "STILL", 0):
                robot.front.start(None, True)
                self.until(lambda: not robot.batch.running)
        self.assertIsNone(robot.fixed.wrong)
        return robot.batch.row

    def until(self, test, seconds=50):
        end = time.monotonic() + seconds
        while not test():
            self.assertLess(time.monotonic(), end, (self.robot.phase, self.robot.pair.fault, self.robot.batch.row))
            time.sleep(0.02)

    def drop(self, call):
        self.robot.cell_.slippery.add("red")
        call("move", steps=toy.take(toy.RED))

    def test_set_aside_in_the_first_round_and_left_alone_in_the_next_one(self):
        said = []

        def act(call, n):
            if n == 1:
                self.drop(call)
                call("move", steps=toy.take(self.robot.cell_.where("red")))
                call("move", steps=toy.put(0.2, 0.3))
                call("settle", trouble=1, how="set aside", note="The red block, on the left")
                return call("finish", done=False, note="It fell", left=True)
            said.extend([self.robot.fixed.prompt, call("move", steps=toy.take(self.robot.cell_.where("red")))])
            call("move", steps=toy.take(toy.GREEN))
            call("move", steps=toy.put(0.4, -0.2))
            call("finish", done=True, note="It is in the tray", left=False)
        row = self.batch(act, last=2)
        self.assertEqual((row["state"], row["why"], [one["went"] for one in row["rounds"]]), ("over", "all done", ["wrong", "right"]))
        self.assertIn("something went wrong with it: The red block, on the left (near x 0.20, y 0.30). Leave it where it lies.", said[0])
        self.assertIn("An earlier round has put aside what lies there", said[1])
        self.assertEqual(self.robot.cell_.taken, ["red", "red", "green"])
        self.assertEqual([job["aside"] for job in self.asked], [[], ["The red block, on the left"], ["The red block, on the left"]])
        self.assertIn("nothing of it is left to do", check.notes(self.asked[-1], b"before"))
        first = self.robot.tries()[0]
        self.assertEqual(([(one["how"], one["note"], one["at"]) for one in first["troubles"]], first["went"], first["but"]),
                         ([("set aside", "The red block, on the left", [0.2, 0.3])], "wrong", ["Dropped: something was set aside."]))
        front = self.robot.front.state(self.robot.tries(), self.robot.job.read())
        self.assertEqual((front["news"], front["waits"]), ([], None))  # the end of the batch says it already
        self.assertEqual(self.robot.batch.state([])["say"], "Nothing is left. One thing lies aside: the red block, on the left (it fell down).")

    def test_something_strange_in_the_first_round(self):
        def act(call, n):
            call("trouble", what="Strange", words="A phone lies there.", danger=False)
            call("settle", trouble=1, how="left", note="A phone, at the edge")
            for _ in range(2):
                call("finish", done=True, note="It is in the tray", left=True)
        row = self.batch(act)
        self.assertEqual((row["state"], row["why"], [one["went"] for one in row["rounds"]]), ("stopped", "trouble", ["wrong"]))
        self.assertEqual(row["say"], "Something lies here that is not part of the job. I left it where it is. Take it away or put it right, then go on.")
        self.assertEqual((self.robot.phase, self.robot.pair.fault), ("ready", None))
        self.assertFalse(self.robot.desk.calls(row["rounds"][-1]["id"]))  # the rule tells only the person here, so the end of the batch calls somebody
        self.assertEqual(self.robot.desk.rows[0]["called"], ["manager"])
        with zipfile.ZipFile(io.BytesIO(self.robot.desk.pack())) as pack:
            text = pack.read("what-went-wrong.txt").decode()
        self.assertIn("Fullshift hears that it waits, and calls the site if nobody comes.", text)
        self.assertNotIn("called: manager", text)  # no program has called the manager

    def test_picked_up_again_and_on_it_goes(self):
        def act(call, n):
            if n == 1:
                self.drop(call)
                call("move", steps=toy.take(self.robot.cell_.where("red")))
                call("move", steps=toy.put(0.4, -0.2))
                call("settle", trouble=1, how="picked up", note="It is in the tray now")
            for _ in range(2):
                call("finish", done=True, note="It is in the tray", left=n < 3)
        row = self.batch(act, house=["Dropped: pick it up first. Tell nobody."])
        self.assertEqual((row["why"], [one["went"] for one in row["rounds"]]), ("all done", ["wrong", "right", "right"]))


class Chosen(unittest.TestCase):
    def test_the_rules_of_a_job_stay_when_the_office_sends_a_newer_one(self):
        from station import approved

        robot = toy.make(self, lambda call: None, job=["Dropped glass: leave it."])
        robot.job.learn("Gently")
        words = dict(title="Tidy", do="Put both blocks in the tray.")
        with patch.object(approved, "_new", lambda robot: dict(id="a", version=2, by="D", at=1, words=words, photos={})), patch.object(approved, "_have", lambda robot: dict(id="a", version=1)):
            approved._use(robot)
        job = robot.job.read()
        self.assertEqual((job["do"], job["trouble"], job["lessons"]), (words["do"], ["Dropped glass: leave it."], ["Gently"]))


if __name__ == "__main__":
    unittest.main()
