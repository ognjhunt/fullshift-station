"""The driver with the maker's arm model and simulated physics. Needs i2rt and mujoco, draws nothing.

What a camera would show is given here by the simulation, and so are the answers of the AI that only decides.
"""

import tempfile
import time
import unittest
from unittest.mock import patch

from station import drive, robot
from station.decide import NoAnswer
from station.drive import Area, Driver, Thing
from tests.test_agent_sdk import THINGS, Blind, Gap, Reach  # skips this file too where the maker's software is missing
from station.arms import YAM


class Knows:
    """In place of `station.decide`: it says what is true. `unsure` looks of it are worth nothing."""

    name = "quick"

    def __init__(self, cell, unsure=()):
        self.cell, self.unsure, self.looks, self.words = cell, unsure, 0, ""

    def decide(self, asked, pictures, words, fine=True):
        self.looks, self.words = self.looks + 1, words
        if self.looks in self.unsure:
            if self.looks % 2:
                raise NoAnswer("The AI took too long.")
            given = {name: {"one": next(iter(one["one_of"])), "chances": dict.fromkeys(one["one_of"], 1 / len(one["one_of"]))} if "one_of" in one
                     else {"yes": 0.5} for name, one in asked.items()}
            return {"answers": given, "tokens": [1000, 0], "seconds": 0.1, "usd": 0}
        done = self.cell.judge()["red block"]
        given = {"done": "yes" if done else "no", "tool": "finish" if done else "carry", "move_1": "no" if done else "yes", "goal_1": "12"}
        return {"answers": drive.certain(given, asked), "tokens": [1000, 0], "seconds": 0.1, "usd": 0}


class Whole(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gap = Gap(gap=0.04, room=YAM.room)
        cls.reach = Reach(cls.gap)

    def run_it(self, unsure=(), chat=None, tell=None):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cell = Blind(self.gap, THINGS)
        self.driver = Driver(Knows(self.cell, unsure), chat)
        here = robot.Robot(folder.name, self.cell.run().arms, self.cell, self.gap, self.reach, lambda: self.cell.shut, right=YAM.right,
                           brain=self.driver, practice=self.cell)
        self.addCleanup(here.quit)
        here.job.write(title="Tidy", do="Put the red block in the tray.")

        def find(picture, spot, arms, table):
            x, y, z = self.cell.where("red block")
            lies = self.cell.judge()["red block"]
            return ([Thing((x, y, z + 0.02), (0.04, 0.04), 0.0, 0.04, z - 0.02, "red", (300, 200), 0 if lies else None)],
                    [Area((0.36, -0.32), (0.228, 0.156), 90.0, 0.006, "white")])
        with patch.object(drive, "find", find), patch.object(drive, "_pixels", lambda *_: {}), patch.object(drive, "mark", lambda *_: (b"\xff\xd8a", b"\xff\xd8b")):
            here.start()
            until = time.monotonic() + 60
            while here.state()["phase"] == "running" and time.monotonic() < until:
                if tell and self.cell.where("red block")[2] > 0.08:
                    here.tell(tell)
                    tell = None
                time.sleep(0.05)
        return here.tries()[-1]

    def test_a_whole_job(self):
        row = self.run_it()
        self.assertEqual((row["done"], row["truth"], row["fault"], row["ended"]), (True, {"red block": True}, None, "finished"), row)
        self.assertEqual((row["calls"], row["chat_calls"]), (3, 0))  # one to carry it, and two that say it is done
        self.assertEqual([look["act"] for look in self.driver.looks], [("carry", 1), ("finish",), ("finish",)])

    def test_twice_unsure_asks_the_chat_ai_once_and_goes_on(self):
        asked = []

        class Chat:
            def _ask(self, talk, tools, wait, stopped):
                asked.append(tools[0]["inputSchema"]["required"])
                return {"tool_calls": [{"function": {"name": "answer", "arguments": '{"done": "no", "tool": "carry", "move_1": "yes", "goal_1": "11"}'}}]}, (500, 20)
        row = self.run_it(unsure=(1, 2, 4), chat=Chat())  # the third and later single doubt is only another look
        self.assertEqual((row["done"], row["truth"], row["chat_calls"], row["chat_tokens"]), (True, {"red block": True}, 1, [500, 20]), row)
        self.assertEqual(asked, [["done", "tool", "move_1", "goal_1"]])

    def test_words_of_the_person_stop_the_hand_and_reach_the_ai(self):
        row = self.run_it(tell="Gently, please")
        self.assertEqual((row["done"], row["truth"]), (True, {"red block": True}), row)
        self.assertIn("The person says: Gently, please", self.driver.ai.words)

    def test_without_a_sure_answer_it_ends_and_says_so(self):
        row = self.run_it(unsure=range(1, 99))
        self.assertEqual((row["done"], row["note"], row["calls"]), (False, "It was not sure what to do next.", 1), row)
        self.assertFalse(self.driver.looks[-1]["act"])


if __name__ == "__main__":
    unittest.main()
