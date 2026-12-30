"""The same trouble under two different rules, with the maker's arm model and simulated physics. Needs i2rt and mujoco, draws nothing.

What really happened is told by the simulation and by the log, never by the AI.
"""

import re
import threading
import time
import unittest
import unittest.mock

from station import rules
from tests import test_agent_sdk as sdk
from tests.test_agent_sdk import PLACE, THINGS

TWO = {**THINGS, "green block": dict(kind="block", colour="green", at=(0.33, 0.1))}
FIRST, LEAVE = "Dropped: pick it up first. Tell nobody.", "Dropped: leave it. Tell the manager."


def over(x, y, z=0.02):
    """Take the thing that lies here."""
    return [{"left": dict(x=x, y=y, z=0.12, open=94, down=60)}, {"left": {"z": z}}, {"left": {"open": 0}}, {"left": {"z": 0.15}}]


class Rules(unittest.TestCase):
    setUpClass, until = classmethod(sdk.Whole.setUpClass.__func__), sdk.Whole.until

    def make(self, act, house="", job=()):
        with unittest.mock.patch.object(sdk, "THINGS", TWO):
            made = sdk.Whole.make(self, act)
        if house:
            made.desk.house.write(rules=[house])
        made.job.write(trouble=list(job))
        self.lifted, self.ended = [], threading.Event()
        self.addCleanup(self.ended.set)
        threading.Thread(target=self._truth, daemon=True).start()
        return made

    def _truth(self):
        """Which things leave the table, in order, by the simulation itself."""
        up = set()
        while not self.ended.wait(0.02):
            for name in ("red block", "green block"):
                z = self.cell.where(name)[2]
                if z > 0.06 and name not in up:
                    up.add(name)
                    self.lifted.append(name)
                elif z < 0.03:
                    up.discard(name)

    def slip(self, name="red block"):
        """This thing slides out of the hand as soon as it is in the air, once."""
        m = self.cell.model
        parts = [g for g in range(m.ngeom) if m.body(m.geom_bodyid[g]).name == name or "tip" in m.body(m.geom_bodyid[g]).name]

        def go():
            while self.cell.where(name)[2] < 0.1 and not self.ended.is_set():
                time.sleep(0.01)
            kept = m.geom_friction[parts].copy()
            with self.cell.lock:
                m.geom_friction[parts, 0] = 0.005
            while self.cell.where(name)[2] > 0.03 and not self.ended.is_set():
                time.sleep(0.01)
            with self.cell.lock:
                m.geom_friction[parts] = kept
                joint = m.joint(m.body(name).jntadr[0])  # how it falls is chance, and can be out of reach. So it comes to rest here, straight
                self.cell.data.qpos[joint.qposadr[0] :][:7] = [0.42, -0.1, 0.021, 1, 0, 0, 0]
                self.cell.data.qvel[joint.dofadr[0] :][:6] = 0
        threading.Thread(target=go, daemon=True).start()

    def again(self, call):
        """Bring what was lost. It slides to another place each time, so the hand leans as far as it needs there. Held by its corners it can
        slip once more on the way: then the same again."""
        said = []
        for down in (60, 55, 50, 45) * 3:
            steps = over(*self.cell.where("red block")[:2])
            steps[0]["left"]["down"] = down
            said.append(call("move", steps=steps))
            if "holds something" in said[-1]:
                said.append(call("move", steps=PLACE))
                if self.cell.judge()["red block"] and self.robot.hands.watch.troubles[0]["away"]:  # it did not fall in by itself
                    return
        self.fail("No hand could bring it: " + " // ".join(said))

    def follow(self, call, stopped):
        """An AI that does what it is told, whatever that is."""
        self.slip()
        call("move", steps=over(*self.cell.where("red block")[:2]))
        said = self.said = call("move", steps=PLACE[:1])
        self.assertRegex(said, r"^TROUBLE 1: Dropped\. The left hand lost what it held\. It was near x 0\.\d")
        self.rule = re.search(r"The rule here: (.*?\.) ", said)[1]
        if self.rule.startswith("Pick it up first"):
            self.again(call)
            self.assertIn("is settled", call("settle", trouble=1, how="picked up", note="It lies in the tray"))
        else:
            self.assertIn("is settled", call("settle", trouble=1, how="left", note="It lies near the middle"))
        call("move", steps=over(*self.cell.where("green block")[:2]))
        call("move", steps=PLACE)
        self.assertIn("nothing is finished yet", call("finish", done=True, note="Done"))
        call("finish", done=True, note="Done")

    def record(self):
        """What the log says was done. That it slid far away or slipped once more is chance."""
        chance = ("pictures", "lost again", *rules.TAKEN)
        return [(line["what"], line.get("how")) for line in self.robot.desk.log.lines() if line["what"] not in chance]

    def first(self):
        """The red block was taken again before the green one was touched."""
        self.assertGreater(self.lifted.count("red block"), 1)
        self.assertEqual(self.lifted, ["red block"] * self.lifted.count("red block") + ["green block"])

    def run_it(self):
        self.robot.start()
        self.until("ready", "held", seconds=55)
        self.ended.set()
        if self.script.wrong:
            raise self.script.wrong
        return self.robot.tries()[-1], self.record()

    def test_a_dropped_part_is_picked_up_first(self):
        self.make(self.follow, job=[FIRST])
        last, log = self.run_it()
        self.first()
        self.assertEqual((last["done"], last["truth"]), (True, {"red block": True, "green block": True}))
        self.assertEqual(log, [("begun", None), ("settled", "picked up")])

    def test_a_dropped_part_is_left_where_it_is(self):
        self.make(self.follow, house=LEAVE, job=[FIRST])
        last, log = self.run_it()
        self.assertEqual((last["done"], self.lifted, last["truth"]), (True, ["red block", "green block"], {"red block": False, "green block": True}))
        self.assertEqual((log, self.robot.desk.rows[0]["to"]), ([("begun", None), ("settled", "left")], ["manager"]))
        self.assertNotIn("ick it up first", self.script.prompt + self.said)

    def test_an_ordinary_job_raises_no_alarm(self):
        def act(call, stopped):
            for name in ("red block", "green block"):
                self.assertIn("holds something", call("move", steps=over(*self.cell.where(name)[:2])))
                call("move", steps=[{"left": {"turn": 30}}, {"left": {"open": 37}}, *PLACE])  # turned, and held more lightly
            self.assertIn("back in their start pose", call("finish", done=True, note="Both lie in the tray"))
        self.make(act)
        last, log = self.run_it()
        self.assertEqual((last["done"], last["truth"], log), (True, {"red block": True, "green block": True}, []))


if __name__ == "__main__":
    unittest.main()
