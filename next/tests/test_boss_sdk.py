"""A chat AI above a pretend robot model, with the maker's arm model and simulated physics. Needs i2rt and mujoco, draws nothing.

What really happened is told by the simulation and by the log, never by the AI.
"""

import re
import unittest

from station import brains
from tests import test_agent_sdk as sdk, test_rules_sdk as rules_sdk
from tests.test_rules_sdk import FIRST, LEAVE, over

RED, GREEN = "Put the red block in the white tray", "Put the green block in the white tray"


class Model:
    """It understands these sentences and knows where the things are. `early` are tasks of which it says at once that they are done.
    After it has put something down it stands still, as a model that does not know that it is done."""

    hz, horizon, ahead = 30, 30, 0

    def __init__(self, test, words):
        test.heard.append(words)
        found, hands = re.fullmatch(r"(Put|Pick up) the (\w+ block)(?: in the white tray)?", words), test.robot.hands
        steps = over(*test.cell.where(found[2])[:2]) + (sdk.PLACE if found[1] == "Put" else [])
        if words in test.early:
            test.early.remove(words)
            steps = []
        pose, self.rows = list(hands.pair.commanded(hands.attempt)), []
        for step in steps:
            self.rows += hands._plan(pose, step, 4.0)[0]
            pose = self.rows[-1]
        self.rows += [pose] * (-len(self.rows) % 30 + 120 * (len(steps) > 4))

    def predict(self, sample):
        part, self.rows = self.rows[:30], self.rows[30:]
        return part or None

    def see(self, sample):
        pass

    def close(self):
        pass


class Bosses(unittest.TestCase):
    setUpClass, until = classmethod(sdk.Whole.setUpClass.__func__), sdk.Whole.until
    _truth, slip, again = rules_sdk.Rules._truth, rules_sdk.Rules.slip, rules_sdk.Rules.again
    record, first = rules_sdk.Rules.record, rules_sdk.Rules.first

    def make(self, act, early=(), **given):
        rules_sdk.Rules.make(self, act, **given)
        self.heard, self.early = [], list(early)
        self.script._ask = lambda *_: (_ for _ in ()).throw(OSError("not here"))  # so there is no second look
        self.robot.fixed = brains.Boss(self.script, brains.Movement(lambda words: Model(self, words), "Ours"))
        self.robot.practice = None  # there, robot models are refused

    def run_it(self):
        self.robot.start()
        self.until("ready", "held", seconds=100)
        self.ended.set()
        if self.script.wrong:
            raise self.script.wrong
        return self.robot.tries()[-1], self.record()

    def test_a_job_is_done_task_by_task_and_one_that_fails_is_done_again(self):
        def act(call, stopped):
            self.assertIn("ended, because a hand has let go", call("task", words=RED))
            self.assertIn("Look whether that is true", call("task", words=GREEN))
            self.assertIn("ended, because a hand has let go", call("task", words=GREEN))
            self.assertIn("back in their start pose", call("finish", done=True, note="Both lie in the tray"))
        self.make(act, [GREEN])
        last, log = self.run_it()
        self.assertEqual((last["done"], last["fault"], self.lifted, self.cell.judge(), log),
                         (True, None, ["red block", "green block"], {"red block": True, "green block": True}, []))

    def follow(self, call, stopped):
        """A boss that does what the rule says, whatever that is."""
        self.slip()
        said = call("task", words=RED)
        self.assertRegex(said, r"^TROUBLE 1: Dropped\. The left hand lost what it held\..* It was stopped, because something went wrong\.")
        self.assertIn("There is no `task` while something is open", call("task", words=GREEN))
        if "The rule here: Pick it up first." in said:
            self.again(call)
            self.assertIn("is settled", call("settle", trouble=1, how="picked up", note="It lies in the tray"))
        else:
            self.assertIn("is settled", call("settle", trouble=1, how="left", note="It lies near the middle"))
        call("task", words=GREEN)
        self.assertIn("nothing is finished yet", call("finish", done=True, note="Done"))
        call("finish", done=True, note="Done")

    def test_a_dropped_part_is_picked_up_before_the_next_task(self):
        self.make(self.follow, job=[FIRST])
        last, log = self.run_it()
        self.first()
        self.assertEqual((last["done"], self.cell.judge()), (True, {"red block": True, "green block": True}))
        self.assertEqual((log, self.heard), ([("begun", None), ("refused", None), ("settled", "picked up")], [RED, GREEN]))

    def test_a_dropped_part_is_left_where_it_is(self):
        self.make(self.follow, house=LEAVE, job=[FIRST])
        last, log = self.run_it()
        self.assertEqual((last["done"], self.lifted, self.cell.judge()), (True, ["red block", "green block"], {"red block": False, "green block": True}))
        self.assertEqual((log[-1], self.robot.desk.rows[0]["to"], self.heard), (("settled", "left"), ["manager"], [RED, GREEN]))

    def test_a_boss_that_is_lost_leaves_the_arms_at_home_with_what_they_hold(self):
        def act(call, stopped):
            self.assertIn("holds something", call("task", words="Pick up the red block"))
            raise OSError("Nobody at boss.example")
        self.make(act)
        run, script = self.script.run, self.script

        def lost(*given):
            run(*given)
            wrong, script.wrong = script.wrong, None
            return {"ended": "failed", "why": str(wrong), "tokens": [0, 0]}
        script.run = lost
        last, log = self.run_it()
        self.assertEqual((last["done"], last["why"], self.robot.phase, self.robot.pair.resting()), (False, "Nobody at boss.example", "ready", True))
        self.assertGreater(self.cell.where("red block")[2], 0.05)  # still in the hand
        self.assertEqual([(row["word"], row["to"]) for row in self.robot.desk.rows], [("Gave up", ["fullshift"])])


if __name__ == "__main__":
    unittest.main()
