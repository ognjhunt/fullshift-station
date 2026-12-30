"""Who watches along at two arms behind a guard: the maker's arm model, simulated physics and a pretend service. Draws nothing."""

import io
import threading
import time
import unittest
from unittest.mock import patch

from station import along, robot
from station.files import read_lines, write_json
from tests import test_agent_sdk as arms
from tests.pretend_decide import KEY, Pretend
from tests.test_along import COVERED, FELL, WELL
from tests.test_watcher import hand

FAR = arms.PICK[:1]
COVERED = {**COVERED, "worst": {"wrist2": 0.9, "above": 0.1}}


class Seen(arms.Blind):
    """The practice cell without a graphics card, with pictures that can be opened."""

    def look(self):
        from PIL import Image

        found = {}
        for view in self.views:
            out = io.BytesIO()
            Image.effect_noise((64, 48), 20 + time.monotonic_ns() % 20).convert("RGB").save(out, "JPEG")
            found[view] = out.getvalue()
        return found


class BehindTheGuard(unittest.TestCase):
    setUpClass, until = classmethod(arms.Whole.setUpClass.__func__), arms.Whole.until

    def make(self, act, watched=True):
        self.maker = Pretend("gemini", dict(WELL))
        self.addCleanup(self.maker.close)
        self.addCleanup(patch.stopall)
        patch.multiple(along, EVERY=0.2).start()
        patch.object(arms, "Blind", Seen).start()
        made = arms.Whole.make(self, act)
        if watched:
            write_json(made.home / robot.CHECKER, dict(name="Second", kind="gemini", url=self.maker.url, model="d", key=KEY, price={"million": [0.1, 0]}), private=True)
        return made

    def wait(self, true, seconds=20):
        until = time.monotonic() + seconds
        while not true():
            self.assertLess(time.monotonic(), until, "It never came to that.")
            time.sleep(0.02)

    def test_a_hand_holds_both_arms_and_a_person_brings_them_back(self):
        def act(call, stopped):
            threading.Timer(1.0, lambda: self.maker.says.update(person=hand(0.98))).start()
            self.assertIn("on hold: The AI that watches along saw", call("move", steps=FAR, slow=True))
        made = self.make(act)
        made.start()
        self.until("held")
        self.assertEqual((made.pair.fault, made.state()["why"], made.tries()[-1]["note"], made.tries()[-1]["ended"]), (along.HAND, along.HAND, along.HAND, "stopped"))
        self.maker.says = dict(WELL)
        with self.assertRaises(ValueError):
            made.back(None)
        made.back(True)
        self.until("ready")
        self.assertTrue(made.pair.resting())

    def test_a_covered_camera_stops_the_way_and_in_the_end_the_try(self):
        said = []

        def act(call, stopped):
            threading.Timer(0.8, lambda: self.maker.says.update(COVERED)).start()
            said.append(call("move", steps=arms.PICK, slow=True))
            said.append(call("move", steps=FAR))
            self.wait(stopped.is_set)
            said.append(call("move", steps=FAR))
        made = self.make(act)
        with patch.multiple(along, PATIENCE=4), patch("station.agent.PASSES", 0.5):
            made.start()
            self.until("ready")
        self.assertIn("stopped on the way, because a camera cannot see", said[0])
        self.assertIn("The watcher saw: the camera on the right hand is covered. Nothing moves until it is clear.", said[0])
        self.assertIn("Nothing moved. The camera on the right hand is covered. It still is so.", said[1])
        row = made.tries()[-1]
        self.assertEqual((row["ended"], row["fault"], row["done"]), ("stopped", None, False))
        self.assertEqual((row["note"], made.state()["why"]), ("The camera on the right hand is covered, so the robot stopped. See that all cameras have a clear view, then start again.",) * 2)
        self.assertTrue(made.pair.resting())
        time.sleep(2.5)
        self.maker.says, self.script.act = dict(WELL), lambda call, stopped: call("finish", done=False, note="Again")
        made.start()
        self.until("ready")
        self.assertEqual((made.tries()[-1]["note"], made.state()["why"]), ("Again", None))  # the old sentence is gone

    def test_what_fell_goes_by_the_rules_and_holds_no_arm(self):
        said, lines = [], []

        def act(call, stopped):
            self.wait(lambda: self.robot.along.colours)
            self.maker.says.update(FELL)
            self.wait(lambda: self.robot.hands.watch.troubles)
            lines.append(self.robot.state()["simple"]["wrong"])
            said.append(call("move", steps=FAR))
            said.append(call("settle", trouble=1, how="not so", note="The red block stands where it was"))
            for _ in range(3):
                said.append(call("move", steps=[{"left": {"x": 0.35, "y": -0.2, "z": 0.12, "open": 90}}, {"left": {"open": 0}}]))
                time.sleep(0.5)  # an AI thinks for longer than that, and the hand feels nothing between its fingers only once they stand still
            said.append(call("look"))
            call("finish", done=False, note="Fine")
        made = self.make(act)
        made.start()
        self.until("ready")
        self.assertIn("TROUBLE 1: Dropped. The watcher saw: The red block fell, slipped out of the hand or was pushed away.", said[0])
        self.assertNotIn("The watcher saw: the red", said[0])  # once is enough
        self.assertIn("You were stopped on the way, because something went wrong.", said[0])  # it hears first, and then it moves
        self.assertIn("is settled", said[1])
        self.assertEqual(lines, ["Something fell down. I set it aside first."])
        self.assertIn("closed on nothing, for the third time in a row", said[-1])  # the hands' own feeling, and no word of the watcher about it
        row = made.tries()[-1]
        self.assertEqual((row["note"], row["fault"], [one["what"] for one in row["watch"]["saw"]]), ("Fine", None, ["fell"]))
        self.assertEqual([(one["word"], one["how"]) for one in row["troubles"]], [("Dropped", "not so"), ("Missed", None)])
        self.assertGreater(len(read_lines(made.home / "tries" / row["id"] / "looks.jsonl")), 2)
        self.assertIn("Another AI watches along", self.script.prompt)

    def test_without_a_chosen_ai_everything_is_as_before(self):
        lines = []

        def act(call, stopped):
            lines.append(self.robot.state()["watch"])
            call("finish", done=False, note="Fine")
        for broken in (None, "{", '{"name": "x"}'):
            made = self.make(act, watched=False)
            if broken:
                (made.home / robot.CHECKER).write_text(broken)
            made.start()
            self.until("ready")
            self.assertEqual((made.tries()[-1]["note"], made.tries()[-1]["watch"], lines.pop()), ("Fine", None, along.NOBODY))
            self.assertNotIn("Another AI watches along", self.script.prompt)


if __name__ == "__main__":
    unittest.main()
