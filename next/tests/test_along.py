"""Who watches along: what follows from what it sees, for an arm on a desk and for arms behind a guard. A pretend service answers."""

import contextlib
import io
import json
import tempfile
import threading
import time
import unittest
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

try:
    import numpy as np
    from PIL import Image
except ImportError:
    raise unittest.SkipTest("Needs numpy and pillow")

from station import agent, along, brains, desk, watch
from station.along import Along
from station.files import read_lines, write_json
from tests.pretend_decide import KEY, Pretend
from tests.test_desk import DONE, ENTRY, Arm, Camera, Mind
from tests.test_watcher import hand

JOB = dict(do="Stack the red cube on the blue block.", right="", wrong="")
WELL = {"person": hand(0.01), "fell": 0.02, "camera": 0.02, "onward": 0.9, "view": {"clear": 0.99, "foggy": 0.01},
        **dict.fromkeys(along.COLOURS, 0.01), "red": 0.98, "blue": 0.95,
        "red-now": {"where it was": 0.98, "fallen or pushed": 0.02}, "blue-now": {"where it was": 0.98, "fallen or pushed": 0.02}}
COVERED = {"view": {"clear": 0.01, "covered": 0.99}, "worst": {"side": 0.9, "above": 0.1}}
FELL = {"fell": 0.97, "red-now": {"fallen or pushed": 0.97, "not to be seen": 0.03}, "where": {"beside its goal": 0.8, "off the table": 0.2}}


def answers(asked, says):
    """What a real one would give for these questions, if it says this."""
    found = {}
    for name, question in asked.items():
        value = {**WELL, **says}.get(name)
        if "one_of" not in question or value is None:
            found[name] = None if value is None else {"yes": value}
        else:
            found[name] = {"one": max(value, key=value.get), "chances": {one: value.get(one, 0.0) for one in question["one_of"]}}
    return found


class Eyes:
    def __init__(self, *views, on=()):
        self.views, self.cameras, self.stuck, self.gone = views, {view: {"on": "left"} if view in on else {} for view in views}, set(), []
        self.dice, self.first = np.random.default_rng(1), {}

    def frames(self):
        new = {view: self.dice.integers(80, 100, (48, 64, 3), np.uint8) for view in self.views}
        self.first = self.first or new
        return {view: self.first[view] if view in self.stuck else new[view] for view in self.views}

    def late(self, most):
        return self.gone


class Looks(unittest.TestCase):
    """One look after the other, without a clock."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder, self.told, self.asked, self.pictures, self.notes = Path(folder.name), [], [], [], []
        self.begin("above", "side", "wrist")

    def begin(self, *views, on=(), **more):
        self.hands = SimpleNamespace(words="left hand: here", went=0, result=None, asked=None)
        self.eyes, self.says = Eyes(*views, on=on), {}
        self.along = Along(self, JOB, self.eyes, self.hands, self.folder, hold=lambda why: self.told.append(("hold", why)),
                           end=lambda why: self.told.append(("end", why)), note=lambda **event: self.notes.append(event), **more)

    def decide(self, questions, pictures, words, fine=True):
        if self.says is None:
            raise watch.NoAnswer("The AI took too long.")
        self.asked.append(questions)
        self.pictures.append((sorted(pictures), words))
        return dict(answers=answers(questions, self.says), tokens=[2000, 0], usd=0.0002, seconds=0.5)

    def look(self, times=1, **says):
        self.says = says
        for _ in range(times):
            self.hands.went += 2
            self.along.step()

    def later(self, seconds):
        for name in ("began", "since", "mark"):
            setattr(self.along, name, getattr(self.along, name) - seconds)

    # ------------------------------------------------------------ a hand

    def test_a_hand_in_two_looks_running_holds_and_ends_the_watch(self):
        self.look(person=hand(0.98))
        self.look()
        self.look(person=hand(0.98))
        self.assertEqual((self.told, self.along.line), ([], None))
        self.look(person=hand(0.98))
        self.assertEqual([what for what, _ in self.told], ["hold"])
        self.assertIn("can miss you", self.told[0][1])
        self.look(2, person=hand(0.98))
        self.assertEqual((len(self.told), self.along.summary()["ended"], self.notes[-1]["what"]), (1, True, "person"))

    def test_behind_a_guard_any_hand_over_the_table_counts(self):
        away = {"away from them": 0.7, along.QUESTIONS["person"].yes: 0.2, "nowhere": 0.1}
        self.look(3, person=away)
        self.assertEqual(self.told, [])
        self.begin("above", inside=True)
        self.look(2, person={"in the background": 1.0})
        self.assertEqual(self.told, [])
        self.look(2, person=away)
        self.assertEqual([what for what, _ in self.told], ["hold"])

    def test_perhaps_a_hand_is_no_stop_but_after_a_while_a_person_reads_of_it(self):
        self.look(along.SEVERAL - 1, person=hand(0.45))
        self.says = None
        self.along.step()
        self.assertEqual((self.told, self.along.line), ([], None))
        self.look(person=hand(0.45))
        self.assertEqual((self.told, self.along.line), ([], along.UNSURE["person"]))
        self.look(2)
        self.assertIsNone(self.along.line)

    def test_a_hand_that_takes_the_things_away_after_the_end_stops_nothing(self):
        self.hands.result = {"done": True}
        self.look(3, person=hand(0.99))
        self.assertEqual(self.told, [])
        self.hands.result = None  # the second look did not agree, and the AI goes on
        self.look(person=hand(0.99))
        self.assertEqual([what for what, _ in self.told], ["hold"])

    def test_a_hand_that_helps_when_asked_stops_nothing_once_it_is_away_again(self):
        self.hands.asked = "Can you put the red cube back?"
        self.look(3, person=hand(0.99))
        self.hands.asked = None
        self.look()
        self.assertEqual(self.told, [])
        self.hands.asked = "And now?"
        self.look(3, person=hand(0.99))
        self.hands.asked = None
        self.look(person=hand(0.99))
        self.assertEqual([what for what, _ in self.told], ["hold"])

    # ------------------------------------------------------------ the cameras

    def test_a_covered_camera_halts_everything_until_it_is_clear(self):
        self.look(**COVERED)
        self.assertIsNone(self.along.why)
        self.look(**COVERED)
        self.assertEqual(self.along.why, "The camera from the side is covered.")
        self.assertEqual(self.along.heard(), "The watcher saw: the camera from the side is covered. Nothing moves until it is clear.")
        self.assertIsNone(self.along.heard())
        self.assertIn("Nothing moves", self.along.line)
        self.says = None
        self.along.step()
        self.assertTrue(self.along.why)  # no answer does not make it clear
        self.look()
        self.assertTrue(self.along.why)
        self.look()
        self.assertEqual((self.along.why, self.along.line, self.told), (None, None, []))
        self.assertIn("the cameras see well again", self.along.heard())

    def test_a_camera_that_stays_covered_ends_the_try_with_one_sentence(self):
        self.look(2, **COVERED)
        self.later(along.PATIENCE + 1)
        self.look(**COVERED)
        self.assertEqual(self.told, [("end", "The camera from the side is covered, so the robot stopped. See that all cameras have a clear view, then start again.")])

    def test_an_ai_that_hears_nothing_on_its_way_is_ended_at_once(self):
        self.begin("above", "side", "wrist", patience=0)
        self.look(2, **COVERED)
        self.assertEqual([what for what, _ in self.told], ["end"])

    def test_a_camera_that_was_moved(self):
        moved = dict(camera=0.97, shifted={"above": 0.9, "side": 0.1})
        self.look(2, **moved)
        self.assertEqual(self.along.why, "The camera from above was moved.")
        self.later(along.PATIENCE + 1)
        self.eyes.gone = ["side"]
        self.look(**moved)
        self.assertEqual((len(self.told), self.along.line), (1, self.told[0][1]))
        self.assertIn("The camera from above was moved, so the robot stopped. Put it back as it was", self.told[0][1])  # the first reason counts

    @unittest.skipUnless(find_spec("cv2"), "Needs OpenCV")
    def test_opencv_sees_a_camera_that_was_pushed_and_one_that_stands(self):
        dice, desk = np.random.default_rng(5), np.full((288, 384, 3), 120, np.uint8)
        for x, y, light in zip(dice.integers(10, 340, 30), dice.integers(10, 250, 30), dice.integers(0, 255, 30)):
            desk[y : y + 20, x : x + 25] = light
        self.begin("side")
        push, self.eyes.frames = [0], lambda: {"side": np.roll(desk, (push[0], push[0]), (0, 1))}
        self.look(3, camera=0.99)  # the AI is wrong
        self.assertIsNone(self.along.why)
        self.look(2)
        push[0] = 9
        self.look()
        self.assertIsNone(self.along.why)
        self.look()
        self.assertEqual(self.along.why, "The camera from the side was moved.")
        push[0] = 0
        self.look()
        self.assertIsNone(self.along.why)
        self.assertIsNone(along.stands(along.shrink(desk), along.shrink(np.full_like(desk, 90))))  # covered: nothing can be told

    def test_a_picture_that_never_changes_is_an_old_one(self):
        self.eyes.stuck = {"side"}
        self.look(3)
        self.assertIsNone(self.along.why)
        self.along.same = {view: (mark, went, at - 4) for view, (mark, went, at) in self.along.same.items()}
        self.look()
        self.assertEqual(self.along.why, "The camera from the side shows an old picture.")
        self.eyes.stuck = set()
        self.look()
        self.assertIsNone(self.along.why)
        self.eyes.gone = ["above"]
        self.look()
        self.assertEqual(self.along.why, "The camera from above shows an old picture.")

    def test_the_same_picture_of_a_robot_that_rests_is_fine(self):
        self.eyes.stuck = set(self.eyes.views)
        self.says = {}
        for _ in range(3):
            self.along.step()
            self.along.same = {view: (mark, went, at - 4) for view, (mark, went, at) in self.along.same.items()}
        self.assertIsNone(self.along.why)

    # ------------------------------------------------------------ what the AI at work hears

    def test_what_fell_is_told_in_one_sentence_with_where_and_stops_nothing(self):
        self.look()
        self.assertEqual({name for name in self.asked[-1] if name in along.COLOURS}, set(along.COLOURS))
        self.look()
        self.assertEqual(({name for name in self.asked[-1] if name.endswith("-now")}, {"where", "green"} & set(self.asked[-1])), ({"red-now", "blue-now"}, set()))
        self.look(2, **FELL)
        self.assertIn("where", self.asked[-1])
        self.assertIn("Where is the red cube now?", self.asked[-1]["red-now"]["ask"])
        self.assertEqual(self.along.heard(), "The watcher saw: the red cube fell, slipped out of the hand or was pushed away. Now it is beside its goal.")
        self.assertEqual((self.told, self.along.why, self.along.line[:12]), ([], None, "The red cube"))
        self.look(3, **FELL)
        self.assertIsNone(self.along.heard())  # once is enough
        self.look(2, **{**FELL, "blue-now": {"fallen or pushed": 0.95}, "where": None})
        self.assertEqual(self.along.heard(), "The watcher saw: the blue block fell, slipped out of the hand or was pushed away.")
        self.look(2)
        self.look(2, **{**FELL, "fell": 0.3})  # one of the two questions is enough
        self.assertIn("the red cube fell", self.along.heard())
        self.look(2)
        self.look(4, **{"red-now": {"fallen or pushed": 0.8}})  # not sure enough
        self.assertIsNone(self.along.heard())
        less = {"red-now": {"fallen or pushed": 0.75}, "fell": 0.65}
        self.look(2, **less)
        self.look()
        self.look(2, **less)
        self.assertIsNone(self.along.heard())
        self.look(**less)  # the third running in which both questions say so
        self.assertIn("the red cube fell", self.along.heard())
        self.look(5, **less)
        self.assertIsNone(self.along.heard())

    def test_what_it_cannot_name_stays_open(self):
        self.look()
        self.look(3, fell=0.97, where=None)
        self.assertEqual(self.along.heard(), "The watcher saw: one of the things fell, slipped out of the hand or was pushed away.")
        self.look(2)
        self.look(4, **{**FELL, "red-now": {"fallen or pushed": 0.6}})
        self.assertIn("the red cube fell", self.along.heard())
        self.look(3, **FELL)
        self.assertIsNone(self.along.heard())
        for colour, job, noun in (("red", "Put the red block there", "block"), ("red", "the red and blue cubes", None), ("blue", "all blue cubes", "cube"),
                                  ("red", "den roten Würfel", None), ("green", "the green glass", "glass")):
            self.assertEqual(along._noun(colour, job), noun)

    def test_a_job_that_does_not_move_on(self):
        self.look(3, onward=0.05)
        self.assertIsNone(self.along.heard())
        self.later(along.STALL + 1)
        self.look(onward=0.5)  # not sure is no reason
        self.assertIsNone(self.along.heard())
        self.look(onward=0.05)
        self.assertIn("nothing of the job has moved on for 9", self.along.heard())
        self.look(onward=0.05)
        self.assertIsNone(self.along.heard())
        self.look(2, onward=0.95)
        self.look()
        self.assertIn("above a while ago", self.pictures[-1][0])  # from now on it is compared with this
        self.later(along.STALL + 1)
        self.hands.asked = "Which one?"
        self.look(onward=0.05)
        self.assertIsNone(self.along.heard())  # it waits for a person

    def test_the_third_grip_that_fails_at_one_place(self):
        grip = lambda x: [{"x": x, "y": 0.1, "open": 100}, {"z": 0.02}, {"open": 20}]
        for x, held in ((0.2, []), (0.21, []), (0.3, []), (0.2, [""]), (0.2, []), (0.205, [])):
            self.along.gripped(grip(x), held)
        self.assertIsNone(self.along.heard())  # it held something in between
        self.along.gripped([{"open": 100}], [])
        self.along.gripped(grip(0.21), [])
        self.assertIn("closed on nothing 3 times at about x 0.21, y 0.10", self.along.heard())
        for _ in range(2):
            self.along.gripped([{"left": {"x": 0.2, "y": 0, "open": 90}, "right": {"x": 0.4}}, {"left": {"open": 0}}], ["right"])
        self.assertIsNone(self.along.heard())
        self.along.gripped([{"left": {"open": 90}}, {"left": {"open": 0}}], [])
        self.assertIn("x 0.20, y 0.00", self.along.heard())

    def test_a_thing_that_slips_out_on_the_way(self):
        for steps, held, said in (([{"open": 20}, {"z": 0.2}], [""], None), ([{"x": 0.3}], [""], None), ([{"x": 0.3, "y": 0.1}], [], "The watcher saw: the hand held something and lost it on the way."),
                                  ([{"z": 0.02}, {"open": 20}], [""], None), ([{"z": 0.02}, {"open": 100}], [], None),
                                  ([{"left": {"open": 0}, "right": {"open": 0}}], ["left", "right"], None), ([{"right": {"open": 90}}], [], "The watcher saw: the left hand held something and lost it on the way.")):
            self.along.gripped(steps, held)
            self.assertEqual(self.along.heard(), said, steps)

    # ------------------------------------------------------------ no answer, and what is kept

    def test_no_answer_is_no_stop_and_not_well_either(self):
        self.says = None
        for _ in range(along.SEVERAL - 1):
            self.along.step()
        self.assertIsNone(self.along.line)
        self.along.step()
        self.assertEqual((self.along.line, self.told, self.along.why), (along.NOBODY, [], None))
        self.look()
        self.assertIsNone(self.along.line)
        self.look(person=hand(0.98))
        self.says = None
        self.along.step()
        self.look()
        self.assertEqual(self.told, [])
        self.look(person=hand(0.98))
        self.says = None
        self.along.step()
        self.assertEqual(self.told, [])  # a look that failed is no second one
        self.look(person=hand(0.98))
        self.assertEqual([what for what, _ in self.told], ["hold"])  # but two answers running say so

    def test_every_look_is_kept_with_what_it_cost(self):
        self.look(2, **COVERED)
        self.says = None
        self.along.step()
        rows = read_lines(self.folder / "looks.jsonl")
        self.assertEqual([row["n"] for row in rows], [1, 2, 3])
        self.assertEqual((rows[1]["usd"], rows[1]["says"]["view"], rows[1]["says"]["person"], rows[1]["new"]), (0.0002, ["covered", 0.99], ["nowhere", 0.99], [["view", True]]))
        self.assertEqual((rows[2]["says"], rows[2]["why"]), ({}, "The AI took too long."))
        self.assertEqual({f.name for f in self.folder.glob("*.jpg")}, {f"look002-{view}.jpg" for view in ("above", "side", "wrist", "above-at-the-start", "side-at-the-start")})
        self.assertLess((self.folder / "looks.jsonl").stat().st_size, 1500)
        found = self.along.summary()
        self.assertEqual((found["looks"], found["lost"], found["usd"], [one["what"] for one in found["saw"]]), (3, 1, 0.0004, ["view"]))

    def test_one_camera_or_five_with_any_names(self):
        self.begin("hall")
        self.look()
        self.assertEqual((self.pictures[-1][0], set(self.asked[-1])), (["hall", "hall at the start"], {"person", "view", "fell", "camera", "onward", *along.COLOURS}))
        self.look(2, view={"too dark": 1.0})
        self.assertEqual(self.along.why, "The camera “hall” is covered or too dark.")
        self.begin("hand", on=("hand",))
        self.look(2, view={"covered": 1.0})
        self.assertEqual((self.pictures[-1][0], set(self.asked[-1])), (["hand"], {"person", "view"}))  # it moves with the arm, so there is nothing to compare
        self.begin("above", "front", "hall", "wrist", "wrist2")
        self.look()
        self.assertEqual(len(self.pictures[-1][0]), 8)
        watch.questions()

    def test_the_questions_are_ones_that_every_maker_takes(self):
        from station.decide import _check
        self.look()
        self.look(2, **{**COVERED, **FELL, "camera": 0.9, "person": hand(0.5)})
        _check(self.asked[-1])
        self.assertLessEqual({"worst", "shifted", "red-now", "where"}, set(self.asked[-1]))


@contextlib.contextmanager
def quickly(**more):
    with patch.multiple(along, EVERY=0.05, **more), patch.object(desk, "TAIL", 0):
        yield


class OnTheDesk(unittest.TestCase):
    """Whole tries with a pretend arm, a pretend AI at work and a pretend service over HTTP."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home, self.arm, self.maker = Path(folder.name), Arm(), Pretend("gemini", dict(WELL))
        self.addCleanup(self.maker.close)
        fast = quickly(PATIENCE=0.6)
        fast.__enter__()
        self.addCleanup(fast.__exit__, None, None, None)
        noise = np.random.default_rng(1)
        read = Camera.read

        def grainy(camera):
            picture, *rest = read(camera)
            return noise.integers(80, 100, picture.shape, np.uint8), None, None
        self.addCleanup(patch.stopall)
        patch.object(Camera, "read", grainy).start()
        self.desk = self.open(dict(name="Second", kind="gemini", url=self.maker.url, model="d", key=KEY, price={"million": [0.1, 0]}))

    def open(self, second):
        made = desk.Desk(self.home, self.arm, [{"source": one} for one in "ab"], [ENTRY], second, Camera)
        self.addCleanup(made.quit)
        made.cameras({"above": "camera1", "side": "camera2"} if "camera1" in made.eyes.views else {"above": "above", "side": "side"})
        made.job.write(title="Cubes", do="Stack the red cube on the blue block.", right="It stands.")
        if made.second:
            made.second.decide = lambda *_, **__: {"answers": {
                "outcome": {"one": "finished", "chances": {"finished": 0.99}}, "evidence": {"one": "clear", "chances": {"helped": 0.01}}}, "usd": 0, "tokens": [0, 0], "seconds": 0}
        return made

    def start(self, *calls):
        self.mind = Mind(*calls)
        with patch.object(brains, "current", return_value=self.mind):
            self.desk.start()

    def until(self, true, seconds=40):
        until = time.monotonic() + seconds
        while not true():
            self.assertLess(time.monotonic(), until, "It never came to that.")
            time.sleep(0.01)

    def end(self):
        self.until(lambda: not self.desk.now and self.desk.phase in ("ready", "held"))
        return self.desk.tries()[-1]

    def said(self):
        return json.dumps(self.mind.told[-1][0])

    def looks(self, n=3):
        """An AI at work that thinks until there were so many more looks."""
        many = len(self.maker.got) + n
        self.until(lambda: len(self.maker.got) >= many)

    def test_all_is_well_and_nothing_is_said(self):
        self.start(("move", {"steps": [{"z": 0.1}]}), lambda: (self.looks(), ("look", {}))[1], DONE)
        row = self.end()
        self.assertEqual((row["done"], row["ended"], self.desk.state()["watch"]), (True, "finished", None))
        self.assertGreaterEqual(row["watch"]["looks"], 3)
        self.assertEqual((row["watch"]["saw"], row["watch"]["lost"]), ([], 0))
        self.assertNotIn("The watcher saw: ", self.said())
        self.assertIn("Another AI watches along", self.said())
        self.assertAlmostEqual(row["usd"], 0.0047 + row["watch"]["usd"] - 0.0002, 3)
        self.assertGreater(row["watch"]["usd"], 0)
        self.assertGreaterEqual(len(read_lines(self.home / "tries" / row["id"] / "looks.jsonl")), 3)
        self.assertNotIn(KEY, "".join(f.read_text(errors="replace") for f in (self.home / "tries" / row["id"]).glob("*.json*")))

    def test_a_hand_stops_the_arm_in_the_middle_of_a_movement_and_a_person_has_to_press(self):
        def far():
            self.arm.pace = 8
            return "move", {"steps": [{"z": 0.3}, {"z": 0.2}]}
        self.start(("move", {"steps": [{"z": 0.1}]}), far, DONE)
        self.until(lambda: {"z": 0.3} in self.arm.went)
        begun, self.maker.says = time.monotonic(), dict(WELL, person=hand(0.97))
        row = self.end()
        self.assertLess(time.monotonic() - begun, 3)
        self.assertEqual((row["ended"], row["done"], row["note"], self.arm.went[-1]), ("stopped", False, along.HAND, {"z": 0.3}))
        state = self.desk.state()
        self.assertEqual((state["phase"], state["why"], state["watch"]), ("held", along.HAND, None))
        self.arm.pace, looks = 0.02, len(self.maker.got)
        self.desk.back(True)
        self.until(lambda: self.desk.phase == "ready")
        self.assertLessEqual(len(self.maker.got), looks + 1)  # it only looks during a try

    def test_the_persons_own_stop_is_not_blamed_on_the_watcher(self):
        self.arm.pace = 8
        self.start(("move", {"steps": [{"z": 0.3}]}))
        self.until(lambda: {"z": 0.3} in self.arm.went)
        self.desk.stop()
        self.maker.says = dict(WELL, person=hand(0.97))
        self.assertEqual(self.end()["note"], "It was stopped.")

    def test_a_covered_camera_keeps_the_arm_still_until_it_is_clear(self):
        def cover():
            self.maker.says = dict(WELL, **COVERED)
            self.until(lambda: self.desk.along.why)
            return "move", {"steps": [{"z": 0.3}]}

        def clear():
            self.assertIn("Nothing moved. The camera from the side is covered. It still is so.", self.said())
            self.maker.says = dict(WELL)
            self.until(lambda: not self.desk.along.why)
            return "move", {"steps": [{"z": 0.25}]}
        with patch.multiple(agent, PASSES=0.2), patch.multiple(along, PATIENCE=20):
            self.start(cover, clear, DONE)
            row = self.end()
        self.assertEqual((self.arm.went, row["ended"]), (["take", {"z": 0.25}, "rest"], "finished"))
        self.assertIn("The watcher saw: the camera from the side is covered", self.said())
        self.assertIn("see well again", self.said())

    def test_somebody_who_only_passes_by_costs_the_ai_no_second_question(self):
        def cover():
            self.maker.says = dict(WELL, **COVERED)
            self.until(lambda: self.desk.along.why)
            threading.Timer(0.5, lambda: self.maker.says.update(WELL)).start()
            return "move", {"steps": [{"z": 0.3}]}
        with patch.multiple(along, PATIENCE=20):
            self.start(cover, DONE)
            self.end()
        self.assertEqual(self.arm.went, ["take", "rest"])  # it decided from pictures of before, so it looks first
        self.assertIn("It is clear again now", self.said())

    def test_a_camera_that_stays_covered_ends_the_try(self):
        self.maker.says = dict(WELL, **COVERED)
        self.start(lambda: (self.until(lambda: self.desk.stopped.is_set()), DONE)[1])
        row = self.end()
        self.assertEqual((row["ended"], self.arm.went), ("stopped", ["take"]))
        self.assertIn("The camera from the side is covered, so the robot stopped.", row["note"])
        self.assertEqual((self.desk.phase, self.desk.state()["why"]), ("ready", row["note"]))  # the arm never left its rest pose

    def test_what_fell_reaches_the_ai_with_its_next_answer(self):
        def fall():
            self.until(lambda: self.desk.along.colours)
            self.maker.says = dict(WELL, **FELL)
            self.until(lambda: self.desk.along.news)
            self.shown = self.desk.state()["watch"]
            return "move", {"steps": [{"z": 0.3}]}
        self.start(("move", {"steps": [{"z": 0.1}]}), fall, DONE)
        row = self.end()
        self.assertEqual((row["ended"], self.arm.went), ("finished", ["take", {"z": 0.1}, {"z": 0.3}, "rest"]))
        self.assertIn("The watcher saw: the red cube fell, slipped out of the hand or was pushed away. Now it is beside its goal.", self.said())
        self.assertTrue(self.shown.startswith("The red cube fell"))
        self.assertIn("watch", [event["kind"] for event in read_lines(self.home / "tries" / row["id"] / "steps.jsonl")])

    def test_without_an_answer_or_a_key_the_robot_works_as_before(self):
        for second, says in ((None, along.NOBODY), (dict(name="S", kind="gemini", url="http://127.0.0.1:9/v1", model="d", key="k"), along.NOBODY)):
            self.desk.quit()
            self.arm.went, seen = [], []
            self.desk = self.open(second)

            def think():
                self.until(lambda: self.desk.state()["watch"])
                seen.append(self.desk.state()["watch"])
                return "move", {"steps": [{"z": 0.3}]}
            self.start(think, DONE)
            row = self.end()
            self.assertEqual((row["ended"], self.arm.went, seen), ("finished", ["take", {"z": 0.3}, "rest"], [says]))
            self.assertEqual("Another AI watches along" in self.said(), bool(second))
            self.assertEqual(row["watch"] and row["watch"]["saw"], [] if second else None)

    def test_a_watcher_that_breaks_breaks_no_job(self):
        with patch.object(along, "Along", side_effect=RuntimeError):
            self.start(("move", {"steps": [{"z": 0.3}]}), DONE)
        self.assertEqual((self.end()["ended"], self.arm.went), ("finished", ["take", {"z": 0.3}, "rest"]))
        with patch.object(Along, "_things", side_effect=RuntimeError):
            self.start(("move", {"steps": [{"z": 0.3}]}), lambda: (self.looks(), DONE)[1])
            self.assertEqual(self.end()["ended"], "finished")

    def test_a_slow_service_slows_nothing(self):
        def slow():
            time.sleep(3)
            return 200, {"answers": {}}
        self.maker.next = [slow] * 9
        begun = time.monotonic()
        self.start(("move", {"steps": [{"z": 0.1}] * 5}), DONE)
        self.end()
        self.assertLess(time.monotonic() - begun, 2.9)
        self.assertLessEqual(len(self.maker.got), 2)  # never a queue


if __name__ == "__main__":
    unittest.main()
