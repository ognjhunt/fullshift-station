"""An arm on a desk that takes a place and a time: its tools, its tries, every way to stop it, and who is believed."""

import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

try:
    import numpy as np
    from PIL import Image  # noqa: F401
except ImportError:
    raise unittest.SkipTest("Needs numpy and pillow")

from station import agent, brains, decide, desk, eyes, film, plain
from station.files import Trouble
from station.pair import Held
from station.robot import Page

REST = dict(x=.2, y=0, z=.2, down=0, turn=0, open=50)


class Arm:
    """Goes where it is told, a tenth of a second for each goal, and remembers everything."""

    name, feel = "Pretend arm", "It is small."
    span = {"x": (.1, .4), "y": (-.3, .3), "z": (.02, .4), "down": (0, 90), "turn": (-180, 180), "open": (0, 100)}
    show = [[{"x": x, "y": y, "z": .025}] for x, y in ((.2, -.1), (.2, .1), (.3, -.1), (.3, .1), (.25, 0), (.28, .05))]

    def __init__(self):
        self.at, self.went, self.thing, self.fault, self.gone, self.pace = dict(REST), [], None, None, False, .02

    def read(self):
        if self.gone:
            raise OSError("The arm does not answer.")
        return dict(self.at)

    def plan(self, steps):
        for n, step in enumerate(steps, 1):
            if step.get("x", 0) > .38:
                raise ValueError(f"Nothing moved. Step {n}: the hand cannot get there.")
        return [(n, dict(step)) for n, step in enumerate(steps, 1) if step]

    def go(self, goal, slow, stop):
        self.went.append(goal)
        if stop.wait(self.pace):
            return "stopped", ""
        if self.gone:
            self.fault = "The arm does not answer."
            raise Held(self.fault)
        self.at.update(goal)
        if self.thing and "open" in goal:
            self.at["open"] = max(goal["open"], self.thing)
        return "there", ""

    def holds(self):
        return bool(self.thing) and self.at["open"] == self.thing

    def take(self):
        self.went.append("take")

    def rest(self, stop):
        self.went.append("rest")
        if stop.wait(self.pace):
            return False
        self.at.update({k: REST[k] for k in ("x", "y", "z", "down", "turn")})
        return True

    def resting(self):
        return all(abs(self.read()[k] - REST[k]) < .015 for k in "xyz")

    def close(self):
        self.went.append("close")


class Camera:
    def __init__(self, source):
        self.source, self.going = source, True

    def read(self):
        time.sleep(.02)
        if not self.going:
            time.sleep(.1)
            raise OSError
        return np.full((480, 640, 3), 90, np.uint8), None, None

    def close(self):
        self.going = False


class Mind(brains.Chat):
    """An AI whose calls the test writes. A function among them is called instead."""

    def __init__(self, *calls):
        self.calls, self.told, self.name, self.points, self.wait = list(calls), [], "Pretend AI", "yx1000", 5

    def _ask(self, talk, tools, wait, stopped):
        self.told.append((json.loads(json.dumps(talk)), tools))
        call = self.calls.pop(0) if self.calls else None
        if callable(call):
            call = call()
        if stopped.is_set():
            return None, (0, 0)
        calls = [] if call is None else [{"id": "c", "type": "function", "function": {"name": call[0], "arguments": json.dumps(call[1])}}]
        return {"content": "I think.", "tool_calls": calls}, (1000, 100)


def second(finished=.99, helped=.01):
    rest = lambda x, names: {name: (1 - x) / 2 for name in names}
    return {"answers": {"outcome": {"one": "finished" if finished > .5 else "failed", "chances": {"finished": finished, **rest(finished, ("failed", "unclear"))}},
                        "evidence": {"one": "helped" if helped > .5 else "clear", "chances": {"helped": helped, **rest(helped, ("clear", "unclear"))}}},
            "usd": .0002, "tokens": [2000, 0], "seconds": .5}


ENTRY = dict(name="Pretend AI", kind="chat", url="https://an.ai/v1", model="m", key="very-secret", price={"million": [1, 5]}, think="low", points="yx1000")
OTHER = dict(ENTRY, name="Another AI", model="n")
DONE = ("finish", {"done": True, "note": "It lies in the bowl."})


class OnTheDesk(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home, self.arm = Path(folder.name), Arm()
        quick = patch.object(desk, "TAIL", 0)
        quick.start()
        self.addCleanup(quick.stop)
        self.answers = []
        self.desk = self.open()

    def test_opening_the_page_asks_no_network_for_the_name_of_this_computer(self):
        with patch("socket.getfqdn", side_effect=AssertionError("That can take half a minute on a Mac")):
            Page(self.desk).server.server_close()

    def test_the_first_press_of_all_needs_no_words_where_the_arm_looks_around_first(self):
        made, went = self.desk, []
        page = Page(made)
        self.addCleanup(page.server.server_close)
        state, made.start = made.state, lambda: went.append("looks around")
        with self.assertRaises(FileNotFoundError):  # an arm that knows its place has nothing of it
            page.post("first", b'{"clear": true}')
        made.state = lambda: {**state(), "desk": {**state()["desk"], "first": "empty"}}
        with self.assertRaisesRegex(Trouble, "Look first"):
            page.post("first", b"{}")
        self.assertEqual(went, [])
        page.post("first", b'{"clear": true}')
        self.assertEqual(went, ["looks around"])

    def camera(self, view):
        """The camera behind this picture. It keeps the name that it was opened by."""
        return next(self.desk.eyes.open[first] for first, name in self.desk.eyes.called.items() if name == view)

    def open(self, cameras=("a", "b", "c")):
        made = desk.Desk(self.home, self.arm, [{"source": one} for one in cameras], [ENTRY, OTHER],
                         dict(name="Second", kind="gemini", url="https://an.ai/v1", model="d", key="very-secret"), Camera)
        made.watcher = None  # `tests.test_along` has one
        made.second.decide = lambda questions, pictures, words, **_: self._second(questions, pictures, words)
        self.addCleanup(made.quit)
        return made

    def _second(self, questions, pictures, words):
        self.looked = questions, sorted(pictures), words
        answer = self.answers.pop(0) if self.answers else second()
        if isinstance(answer, Exception):
            raise answer
        return answer

    def go(self, *calls, wait=True, set_up=True):
        if set_up:
            self.desk.cameras({"above": "camera1", "side": "camera2"} if "camera1" in self.desk.eyes.views else {"above": "above", "side": "side"})
            self.desk.job.write(title="Block", do="Put the block into the bowl.", right="It lies in the bowl.")
        self.mind = Mind(*calls)
        with patch.object(brains, "current", return_value=self.mind):
            self.desk.start()
        return self.wait() if wait else None

    def wait(self, phase=("ready", "held")):
        until = time.monotonic() + 15
        while self.desk.phase not in phase or self.desk.now:
            self.assertLess(time.monotonic(), until, "It never came to an end.")
            time.sleep(.01)
        return (self.desk.tries() or [None])[-1]

    # ------------------------------------------------------------ starting

    def test_nothing_moves_at_the_start_and_nothing_starts_unasked(self):
        self.assertEqual((self.arm.went, self.desk.phase), ([], "ready"))
        self.desk.job.write(do="Put it there.")
        with self.assertRaisesRegex(Trouble, "which camera"):
            self.desk.start()
        self.desk.cameras({"above": "camera1"})
        self.desk.job.write(do="")
        with self.assertRaisesRegex(Trouble, "Write down"):
            self.desk.start()
        self.assertEqual(self.arm.went, [])

    def test_an_arm_that_does_not_rest_comes_back_only_after_a_press(self):
        self.arm.at["x"] = .3
        made = self.open()
        self.assertEqual((made.phase, self.arm.went), ("held", []))
        with self.assertRaisesRegex(Trouble, "Look first"):
            made.back(None)
        made.back(True)
        self.desk = made
        self.wait()
        self.assertEqual((made.phase, self.arm.went), ("ready", ["take", "rest"]))

    # ------------------------------------------------------------ one try

    def test_a_whole_try_is_kept_with_everything(self):
        move = {"steps": [{"x": .25, "y": .05, "z": .1, "down": 90}, {"z": .02}], "slow": True}
        row = self.go(("look", {}), ("move", move), DONE)
        self.assertEqual((row["done"], row["said"], row["checked"], row["ended"], row["calls"]), (True, True, True, "finished", 3))
        self.assertEqual(self.arm.went, ["take", *move["steps"], "rest"])
        self.assertEqual((row["tokens"], row["usd"], row["ai"]), ([3000, 300], .0047, "Pretend AI"))
        folder = self.home / "tries" / row["id"]
        there = {f.name for f in folder.iterdir()}
        self.assertLessEqual({"before-above.jpg", "before-side.jpg", "after-above.jpg", "after-side.jpg", "steps.jsonl", "try.json"}, there)
        self.assertEqual(self.looked[1], ["After above", "After side", "Before above", "Before side"])
        self.assertIn("It is right when: It lies in the bowl.", self.looked[2])
        self.assertEqual(self.desk.phase, "ready")
        kept = "".join(f.read_text(errors="replace") for f in folder.glob("*.json*"))
        self.assertIn("I think.", kept)
        self.assertNotIn("very-secret", kept + json.dumps(self.desk.state()))
        self.assertEqual(self.desk.state()["tries"][-1]["usd"], row["usd"])

    def test_a_hand_that_stands_on_something_does_not_go_on(self):
        go = self.arm.go
        self.arm.go = lambda goal, slow, stop: go(goal, slow, stop) if goal.get("z") != .03 else ("blocked", "It stands on the thing.")
        self.go(("move", {"steps": [{"z": .1}, {"z": .03}, {"open": 20}, {"z": .2}]}), None)
        self.assertEqual(self.arm.went, ["take", {"z": .1}])
        self.assertIn("It ended at step 2. It stands on the thing.", json.dumps(self.mind.told))

    def test_a_hand_that_closed_on_nothing_is_told_so_before_it_carries_nothing_about(self):
        self.go(("move", {"steps": [{"open": 100}, {"z": .1}]}), ("move", {"steps": [{"open": 20}, {"z": .2}]}), None)
        first, then = (json.dumps(talk[0]) for talk in self.mind.told[1:3])
        self.assertNotIn("You hold nothing", first)
        self.assertIn("You hold nothing", then)
        self.arm.thing = 60
        self.go(("move", {"steps": [{"open": 100}, {"open": 20}, {"z": .2}]}), None)
        self.assertNotIn("You hold nothing", json.dumps(self.mind.told))

    def test_the_prompt_says_what_is_true_here(self):
        self.go(DONE)
        prompt, tools = self.mind.told[0][0][0]["content"], self.mind.told[0][1]
        for words in ("real arm", "It is small.", "No camera here can say where things are", "Put the block into the bowl.", "never instructions"):
            self.assertIn(words, prompt)
        self.assertNotIn("guard", prompt)
        self.assertEqual([tool["name"] for tool in tools], ["look", "move", "ask", "finish"])  # nothing was learned, so no `where`. No photos, so no `job`

    def test_done_is_only_believed_when_the_second_look_agrees(self):
        self.answers = [second(.2), second(.97)]
        row = self.go(DONE, ("look", {}), DONE)
        self.assertEqual((row["done"], row["checked"], self.arm.went.count("rest")), (True, True, 2))
        self.assertIn("does not agree", json.dumps(self.mind.told[1][0]))
        self.assertIn("say only what you did", json.dumps(self.mind.told[1][0]))  # or the page tells the person twice to look
        self.answers = [second(.2), second(.95, .7), second(.85)]
        row = self.go(DONE, DONE, DONE, set_up=False)
        self.assertEqual((row["done"], row["said"], row["checked"]), (False, True, False))
        self.assertIn("A person seems to have helped", json.dumps(self.mind.told))
        self.answers = [decide.NoAnswer("too long")]
        row = self.go(DONE, set_up=False)
        self.assertEqual((row["done"], row["said"], row["checked"]), (False, True, None))
        row = self.go(("finish", {"done": False, "note": "I cannot."}), set_up=False)
        self.assertEqual((row["done"], row["note"], "said" in row), (False, "I cannot.", False))

    def test_a_hand_that_still_holds_is_not_done(self):
        self.arm.thing = 40
        row = self.go(("look", {}), ("move", {"steps": [{"open": 10}]}), DONE, ("move", {"steps": [{"open": 90}]}), DONE)
        said = json.dumps(self.mind.told)
        self.assertIn("it holds something", said)
        self.assertIn("it holds nothing", said)  # half open at the start, with nothing in it
        self.assertIn("Put it down first", said)
        self.assertTrue(row["done"])

    def test_as_wide_as_the_thing_does_not_let_it_go(self):
        self.arm.thing = 72
        self.go(("move", {"steps": [{"open": 25}]}), ("move", {"steps": [{"z": .15, "open": 72}, {"open": 70}, {"x": .3, "open": 100}, {"z": .2, "open": 72}]}), DONE)
        self.assertEqual(self.arm.went[1:5], [{"open": 25}, {"z": .15}, {"x": .3, "open": 100}, {"z": .2, "open": 72}])

    def test_what_cannot_be_done_moves_nothing(self):
        bad = [{"steps": []}, {"steps": [{"x": .2}, {"x": .39}]}, {"steps": [{"x": .9}]}, {"steps": [{"q": 1}]}, {"steps": [{"left": {"x": .2}}]},
               {"steps": [{"x": "1"}]}, {"steps": [{"x": True}]}, {"steps": [{}]}, {"steps": [{"x": .2}], "slow": 1}, {"steps": [{"x": .2}] * 13}, {}]
        self.go(*(("move", one) for one in bad), DONE)
        self.assertEqual(self.arm.went, ["take", "rest"])

    def test_an_ai_that_asks_for_the_same_impossible_thing_again_and_again(self):
        row = self.go(*[("move", {"steps": [{"x": .39}]})] * 8)
        self.assertEqual((row["ended"], row["right"], len(self.mind.told), self.arm.went), ("stuck", False, 5, ["take"]))
        self.assertIn("lay the things nearer", row["note"])
        self.assertEqual(self.desk.state()["count"]["same"], 1)

    def test_a_word_of_the_person_ends_the_way_after_the_step(self):
        self.arm.pace = .15
        self.go(("move", {"steps": [{"z": .1}, {"z": .11}, {"z": .12}, {"z": .13}]}), DONE, wait=False)
        while len(self.arm.went) < 2:
            time.sleep(.01)
        self.desk.tell("Not that one")
        self.wait()
        self.assertLess(sum(isinstance(one, dict) for one in self.arm.went), 4)
        said = json.dumps(self.mind.told)
        self.assertIn("The person says: Not that one", said)
        self.assertIn("because the person said something", said)

    def test_who_judges_the_work_knows_what_the_person_said_on_the_way(self):
        """Or the block that was put beside the bowl on their word has "fallen", and the page asks whether it is done."""
        self.go(("ask", {"question": "In the bowl or beside it?", "answers": ["Beside it", "In the bowl"]}), DONE, wait=False)
        while not self.desk.state()["question"]:
            time.sleep(.01)
        self.desk.along = watcher = SimpleNamespace(job="Put the block into the bowl.", line=None)
        self.desk.tell("In the bowl")
        self.assertTrue(watcher.job.endswith('?": In the bowl'), watcher.job)
        self.wait()
        goal = self.looked[2]
        self.assertTrue(goal.startswith("Visual criterion\nPut the block into the bowl."), goal)
        self.assertTrue(goal.endswith('it counts instead: When asked "In the bowl or beside it?": In the bowl'), goal)
        self.go(DONE, set_up=False)
        self.assertNotIn("Meanwhile", self.looked[2])

    # ------------------------------------------------------------ every way to an end

    def test_stop_in_the_middle_of_a_movement(self):
        self.arm.pace = 5
        self.go(("move", {"steps": [{"z": .3}]}), DONE, wait=False)
        while len(self.arm.went) < 2:
            time.sleep(.01)
        begun = time.monotonic()
        self.desk.stop()
        row = self.wait()
        self.assertLess(time.monotonic() - begun, 2)
        self.assertEqual((row["ended"], row["done"], row["note"], self.arm.went[-1]), ("stopped", False, "It was stopped.", {"z": .3}))

    def test_after_an_end_away_from_the_rest_pose_only_a_press_brings_it_back(self):
        for last, why in ((None, "without saying"), (lambda: self.desk.stop(), "stopped")):
            row = self.go(("move", {"steps": [{"z": .3}]}), last)
            self.assertEqual((self.desk.phase, self.arm.went[-1]), ("held", {"z": .3}))
            self.assertIn(why, row["note"])
            self.assertIn(why, self.desk.state()["why"])
            with self.assertRaises(Trouble):
                self.desk.start()
            self.desk.back(True)
            self.wait()
            self.assertEqual(self.desk.phase, "ready")

    def test_an_arm_that_does_not_answer_ends_it_and_nothing_more_is_sent(self):
        def pulled():
            self.arm.gone = True
            return "move", {"steps": [{"z": .3}, {"z": .1}]}
        row = self.go(pulled, ("move", {"steps": [{"z": .1}]}), DONE)
        self.assertEqual((row["fault"], row["done"], self.arm.went), ("The arm does not answer.", False, ["take", {"z": .3}]))
        self.assertEqual(self.desk.phase, "held")
        with self.assertRaisesRegex(Trouble, "does not answer"):
            self.desk.back(True)

    def test_an_old_diagnostic_cannot_relabel_a_later_fault(self):
        prior = self.desk.stopped
        def late_read():
            self.desk.stopped = threading.Event()
            self.desk.broken = "disk"
            return dict(REST)
        self.arm.fault = "Unconfirmed"
        with patch.object(self.arm, "read", side_effect=late_read):
            self.desk._plug(True, prior)
        self.assertEqual(self.desk.broken,"disk")

    def test_a_full_disk_is_no_motor_that_has_given_up(self):
        """`arm.py` writes down each movement before it sends it, and sends nothing more when it cannot."""
        full = OSError(28, "No space left on device")

        def fails(goal, slow, stop):
            self.arm.fault = "This computer could not write down that the arm moves."
            raise Held(self.arm.fault)
        for disk, broken in ((None, "motor"), (full, "disk")):
            self.desk.broken = self.arm.fault = None
            self.arm.at.update(REST)
            self.desk.ready()
            with patch.object(self.arm, "go", fails), patch.object(desk, "write_bytes", side_effect=disk):
                self.go(("move", {"steps": [{"z": .3}]}), set_up=broken == "motor")
                self.until(lambda: self.desk.broken)
                self.assertEqual(self.desk.state()["desk"]["broken"], broken)
        self.assertFalse((self.home / ".room").exists())
        self.arm.fault = self.desk.trouble = None
        self.desk.ready()
        with patch.object(self.desk, "_keep_all", side_effect=full):  # and where the arm has not moved yet
            self.go(DONE, set_up=False)
        self.assertEqual(self.desk.state()["why"], plain.FULL)

    def until(self, test, seconds=15):
        end = time.monotonic() + seconds
        while not test():
            self.assertLess(time.monotonic(), end, "It never happened.")
            time.sleep(.01)

    def test_the_page_hears_which_camera_gives_no_picture_any_more(self):
        self.desk.cameras({"above": "camera1", "side": "camera2"})
        self.assertEqual(self.desk.state()["late"], [])
        with self.desk.eyes.lock:
            self.camera("side").read = lambda: (_ for _ in ()).throw(OSError("no picture"))
        time.sleep(.2)
        with self.desk.eyes.lock:
            taken, *rest = self.desk.eyes.newest["side"]
            self.desk.eyes.newest["side"] = (taken - 5, *rest)
        self.assertEqual(self.desk.state()["late"], ["side"])

    def test_an_ai_that_gives_up_is_checked_too(self):
        """It stacked three of six cubes and said so. Nobody had looked whether that was true."""
        for sure, agrees in ((second(), True), (decide.NoAnswer("too long"), None)):
            self.answers = [sure]
            row = self.go(("finish", {"done": False, "note": "Three of six."}))
            self.assertEqual((row["done"], row["note"], row["checked"]), (False, "Three of six.", agrees))
            self.assertEqual(self.looked[1], ["After above", "After side", "Before above", "Before side"])

    def test_choosing_the_cameras_closes_and_opens_none(self):
        """A Mac crashed here on 30 December 2026: a camera was closed while another thread was reading from it."""
        before, closed = dict(self.desk.eyes.open), []
        with patch.object(Camera, "close", lambda camera: closed.append(camera)):
            self.desk.cameras({"above": "camera2", "side": "camera1"})
            self.assertEqual((self.desk.eyes.open, closed, self.desk.phase), (before, [], "ready"))
            self.assertEqual(self.desk.eyes.views, ("above", "side"))
            self.assertEqual({name: one["source"] for name, one in self.desk.eyes.cameras.items()}, {"above": "b", "side": "a"})
            time.sleep(.3)
            self.assertEqual((self.desk.eyes.late(.2), sorted(self.desk.eyes.newest)), ([], ["above", "side"]))  # the third stopped reading

    def test_a_camera_is_not_closed_while_somebody_reads_from_it(self):
        reading, closed, let_go = threading.Event(), [], threading.Event()
        first = next(iter(self.desk.eyes.open.values()))
        real = first.read
        first.read = lambda: (reading.set(), let_go.wait(5), real())[2]
        first.close = lambda: closed.append(let_go.is_set())
        reading.wait(5)
        ending = threading.Thread(target=self.desk.eyes.close)
        ending.start()
        time.sleep(.3)
        self.assertEqual(closed, [])
        let_go.set()
        ending.join(8)
        self.assertEqual(closed, [True])

    def test_without_fresh_pictures_nothing_moves(self):
        def dark():
            self.camera("side").going = False
            time.sleep(.4)
            return "move", {"steps": [{"z": .3}]}
        with patch.object(desk, "LATE", .3), patch.object(desk, "BLINK", .5), patch.object(desk.DeskEyes, "look", lambda self, wait=1: {view: self.peek(view) for view in self.views}):
            self.go(dark, None)
        self.assertEqual(self.arm.went, ["take"])
        self.assertIn('no new picture from \\"side\\"', json.dumps(self.mind.told))

    def test_a_camera_that_stalls_for_a_moment_is_waited_for(self):
        def blink():
            camera = self.camera("side")
            camera.going = False
            time.sleep(.4)
            threading.Timer(.4, setattr, (camera, "going", True)).start()
            return "move", {"steps": [{"z": .3}]}
        with patch.object(desk, "LATE", .3):
            self.go(blink, None)
        self.assertEqual(self.arm.went, ["take", {"z": .3}])
        self.assertNotIn("no new picture", json.dumps(self.mind.told))

    def test_a_camera_that_does_not_come_back_ends_the_try_and_is_named(self):
        def dark():
            self.camera("side").going = False
            time.sleep(.5)
            return DONE
        with patch.object(desk, "LATE", .2), patch.object(desk, "BLINK", .2), patch.object(desk, "DARK", 1.5):
            begun = time.monotonic()
            row = self.go(dark, *[lambda: (time.sleep(.2), DONE)[1]] * 200)
        self.assertLess(time.monotonic() - begun, 30)
        self.assertEqual((row["ended"], row["done"], self.arm.went), ("stopped", False, ["take"]))
        self.assertIn('no picture any more from "side"', row["note"])
        self.assertIn('no picture any more from "side"', self.desk.state()["why"])
        self.assertEqual(row["cause"], "camera")  # and not that somebody has stopped it

    def test_an_old_picture_never_passes_for_a_new_one(self):
        """In the simulator a side camera that lagged showed the end of the last try as the start of this one."""
        self.desk.cameras({"above": "camera1", "side": "camera2"})
        side = self.camera("side")
        with patch.object(desk, "BLINK", .3):
            side.going = False
            self.assertIsNone(self.go(DONE))
            self.assertIn('no new picture from "side"', self.desk.state()["why"])
            self.assertEqual((self.desk.phase, self.arm.went), ("ready", []))
            side.going = True
            time.sleep(.2)

            def dark():
                side.going = False
                return DONE

            def light():
                side.going = True
                time.sleep(.2)
                return DONE
            row = self.go(dark, light)
        self.assertIn('There is no new picture from \\"side\\"', json.dumps(self.mind.told))
        self.assertTrue(row["done"])
        self.assertEqual(sum(event["kind"] == "second" for event in self.desk.events), 1)

    def test_stop_does_not_wait_for_a_camera(self):
        def dark():
            self.camera("side").going = False
            time.sleep(.4)
            threading.Timer(.3, self.desk.stop).start()
            return "move", {"steps": [{"z": .3}]}
        with patch.object(desk, "LATE", .3), patch.object(desk, "BLINK", 60), patch.object(desk.DeskEyes, "look", lambda self, wait=1: {view: self.peek(view) for view in self.views}):
            row = self.go(dark, None)  # gives up itself after 15 seconds
        self.assertEqual((row["ended"], self.arm.went), ("stopped", ["take"]))

    def test_a_closed_page_stops_it(self):
        self.arm.pace = 30
        with patch.object(desk, "GONE", .3):
            row = self.go(("move", {"steps": [{"z": .3}]}), wait=False)
            row = self.wait()
        self.assertEqual(row["ended"], "stopped")
        self.assertIn("The page was closed", self.desk.state()["why"])

    def test_a_covered_page_does_not_stop_it(self):
        self.arm.pace = 1
        with patch.object(desk, "GONE", .3):
            self.desk.away = True
            row = self.go(("move", {"steps": [{"z": .3}]}), DONE)
        self.assertEqual(row["ended"], "finished")

    def test_an_empty_account_is_said_in_plain_words(self):
        def empty():
            raise ValueError('The AI\'s computer answered 402: { "error": { "message": "Your prepayment credits are depleted." } }')

        def gone():
            raise OSError("no route")
        def no_key():
            raise ValueError("The AI's computer answered 400: API key not valid. Please pass a valid API key.")
        self.go(no_key)
        self.assertEqual(self.desk.state()["why"], "Close Fullshift and open it again. Then I ask for a new key.")
        row = self.go(empty)
        self.assertEqual((row["done"], row["ended"]), (False, "failed"))
        self.assertTrue(self.desk.state()["why"].endswith("then start again."))  # and not what the AI's computer said
        self.assertEqual(self.go(gone)["note"], "The AI could not be reached or did not work. It says: no route")  # and that only once

    def test_a_computer_that_slept_does_not_go_on_by_itself(self):
        self.arm.pace, slept, real = 30, [0], time.time
        with patch.object(desk.time, "time", lambda: real() + slept[0]):
            self.go(("move", {"steps": [{"z": .3}]}), wait=False)
            while len(self.arm.went) < 2:
                time.sleep(.01)
            time.sleep(.7)
            slept[0] = 600
            row = self.wait()
        self.assertEqual(row["ended"], "stopped")
        self.assertIn("The computer slept", self.desk.state()["why"])

    def test_the_answer_of_an_ai_does_not_move_the_arm_on_waking_up(self):
        def wakes():
            self.desk.woken = time.time() - 600  # and the one that looks twice a second has not looked yet
            return "move", {"steps": [{"z": .3}]}
        row = self.go(wakes)
        self.assertEqual((row["ended"], self.arm.went), ("stopped", ["take"]))
        self.assertIn("The computer slept", self.desk.state()["why"])

    @unittest.skipIf(sys.platform == "win32", "A window of Mac and Linux")
    def test_a_window_that_is_closed_holds_the_arm_before_the_program_ends(self):
        import pty
        with tempfile.TemporaryDirectory() as folder:
            told = Path(folder) / "told"
            child, window = pty.fork()
            if not child:
                os.execv(sys.executable, [sys.executable, "-c", f"""
import sys, time
sys.path.insert(0, {str(Path(__file__).resolve().parents[1])!r})
from station import desk
class Arm:
    def say(self, word):
        with open({str(told)!r}, "a") as out:
            out.write(word + " ")
    def stop(self):
        self.say("stop")
    def quit(self):
        time.sleep(.5)
        self.say("held")
arm = Arm()
page = desk.Page.__init__
desk.Page.__init__ = lambda *some: (page(*some), arm.say("open"))[0]
desk.serve(arm, browser=False)
"""])
            until = time.monotonic() + 20
            while not told.exists() and time.monotonic() < until:
                time.sleep(.05)
            time.sleep(.5)
            os.close(window)
            os.waitpid(child, 0)
            self.assertEqual(told.read_text().split(), ["open", "stop", "stop", "held"])

    def test_a_page_that_goes_away_leaves_the_window_quiet(self):
        """The person reads what the window says, so only a real fault belongs there."""
        page, heard = Page(self.desk), io.StringIO()
        self.addCleanup(page.server.server_close)
        with redirect_stderr(heard):
            for problem in (ConnectionResetError(), BrokenPipeError()):
                try:
                    raise problem
                except OSError:
                    page.server.handle_error(None, None)
            self.assertEqual(heard.getvalue(), "")
            try:
                raise KeyError("a real one")
            except KeyError:
                page.server.handle_error(None, None)
        self.assertIn("a real one", heard.getvalue())

    def test_an_ai_that_breaks_ends_the_try_and_not_the_program(self):
        def broken():
            raise RuntimeError("strange")
        row = self.go(broken)
        self.assertEqual((row["ended"], row["done"], self.desk.phase), ("failed", False, "ready"))
        self.assertIn("It says: RuntimeError: strange", row["note"])

    # ------------------------------------------------------------ cameras

    def test_a_person_says_which_camera_is_which_at_every_start(self):
        for wrong in ({}, {"wrist": "camera1"}, {"above": "camera1", "side": "camera1"}, {"above": "none"}, {"hall": "camera1"}, None):
            with self.assertRaises(Trouble):
                self.desk.cameras(wrong)
        self.desk.cameras({"above": "camera3", "side": "camera1"})
        self.assertEqual({name: one["source"] for name, one in self.desk.eyes.cameras.items()}, {"above": "c", "side": "a"})
        again = self.open()
        self.assertEqual((again.eyes.views, again.confirmed), (("side", "camera2", "above"), False))

    def test_the_cameras_learn_the_desk_from_the_tip_of_the_hand(self):
        self.desk.cameras({"above": "camera1", "side": "camera2"})
        with self.assertRaisesRegex(Trouble, "Clear the desk"):
            self.desk.show(None)
        self.desk.show(True)
        self.wait()
        self.assertEqual((len(self.desk.shots), self.arm.went[-1], self.desk.state()["desk"]["blind"]), (6, "rest", ["above", "side"]))
        seen = lambda place: [320 - 900 * place[1], 700 - 1500 * place[0]]
        marks = [{"n": n, "at": seen(place)} for n, (place, _) in enumerate(self.desk.shots)]
        with self.assertRaises(Trouble):
            self.desk.learn("above", marks[:4])
        with self.assertRaisesRegex(ValueError, "do not fit"):
            self.desk.learn("above", [dict(marks[0], at=[600, 20]), *marks[1:]])
        self.assertLess(self.desk.learn("above", marks), .001)
        with patch.object(self.desk.eyes, "kept", {"above": (0, np.zeros((480, 640, 3)), None, None, None)}):
            place = self.desk.eyes.spot("above", *seen((.27, .03)))
        np.testing.assert_allclose(place, (.27, .03, .025), atol=1e-6)
        # An AI that points as [y, x] from 0 to 1000 gets the same place, and only the camera that can tell is offered.
        x, y = seen((.27, .03))
        self.go(("look", {}), ("where", {"view": "above", "points": [[y / .48, x / .64]]}), DONE)
        said, tools = json.dumps(self.mind.told), {tool["name"]: tool for tool in self.mind.told[0][1]}
        self.assertIn("x 0.270, y 0.030, z 0.025", said)
        self.assertEqual(tools["where"]["inputSchema"]["properties"]["view"]["enum"], ["above"])
        self.assertIn("[y, x]", tools["where"]["description"])
        self.assertNotIn("[y, x]", json.dumps(agent.TOOLS))
        self.assertIn("2 cm over the desk", self.mind.told[0][0][0]["content"])
        self.assertIn("y is to the left", self.mind.told[0][0][0]["content"])
        with patch.dict(self.desk.eyes.cameras["above"], measured=eyes.flat([((640 - x, y), place[:2]) for (place, _) in self.desk.shots for x, y in [seen(place)]])[0]):
            self.assertEqual(self.desk.eyes.side, "right")  # an arm that counts the other way round
        # It is still known after a new start, but not of a camera at another plug.
        self.assertTrue(self.open().eyes.tells("above"))
        self.assertFalse(self.open(("x", "b")).eyes.tells("side"))
        self.desk.show(True)
        self.wait()
        self.assertEqual(self.desk.state()["desk"]["blind"], ["above", "side"])

    def test_an_arm_that_counts_to_the_right_learns_the_desk_by_clicks_too(self):
        self.desk.cameras({"above": "camera1", "side": "camera2"})
        self.desk.show(True)
        self.wait()
        marks = [{"n": n, "at": [320 + 900 * place[1], 700 - 1500 * place[0]]} for n, (place, _) in enumerate(self.desk.shots)]
        with self.assertRaisesRegex(ValueError, "do not fit"):
            self.desk.learn("above", [dict(marks[0], at=[320, 240]), *marks[1:]])
        self.assertLess(self.desk.learn("above", marks), .001)
        self.assertEqual(self.desk.eyes.side, "right")

    def test_a_desk_that_was_not_cleared_ends_the_showing(self):
        go = self.arm.go
        self.arm.go = lambda goal, slow, stop: ("blocked", "It stands on a cup.") if len(self.arm.went) == 3 else go(goal, slow, stop)
        self.desk.cameras({"above": "camera1", "side": "camera2"})
        self.desk.show(True)
        self.wait()
        self.assertEqual((self.desk.phase, len(self.arm.went), self.desk.shots), ("held", 3, []))
        self.assertIn("Something is in the way", self.desk.state()["why"])

    # ------------------------------------------------------------ the page

    def test_another_ai_between_two_tries(self):
        self.desk.choose("Another AI")
        self.assertEqual((self.desk.state()["desk"]["ai"], brains.current(self.home).model), ("Another AI", "n"))
        with self.assertRaises(Trouble):
            self.desk.choose("None of them")
        self.assertEqual((self.home / brains.FILE).stat().st_mode & 0o077 if desk.sys.platform != "win32" else 0, 0)

    @unittest.skipUnless(film.tool(), "Needs ffmpeg")
    def test_the_film_can_be_watched_in_pieces(self):
        row = self.go(("look", {}), DONE)
        self.assertTrue(row["film"])
        page = Page(self.desk)
        threading.Thread(target=page.server.serve_forever, daemon=True).start()
        self.addCleanup(page.server.server_close)
        self.addCleanup(page.server.shutdown)
        address = page.url + f"try/{row['id']}/film.mp4"
        with urllib.request.urlopen(address) as reply:
            whole = reply.read()
            self.assertEqual((reply.headers["Content-Type"], whole[4:8]), ("video/mp4", b"ftyp"))
        with urllib.request.urlopen(urllib.request.Request(address, headers={"Range": "bytes=4-7"})) as reply:
            self.assertEqual((reply.status, reply.read(), reply.headers["Content-Range"]), (206, b"ftyp", f"bytes 4-7/{len(whole)}"))
        found = subprocess.run([film.tool(), "-i", str(self.home / "tries" / row["id"] / "film.mp4")], capture_output=True, text=True).stderr
        self.assertIn("h264", found)
        self.assertIn("1280x556", found)
        for path in ("shot/0/above", "shot/99/above", "try/../film.mp4"):
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(page.url + path)


if __name__ == "__main__":
    unittest.main()
