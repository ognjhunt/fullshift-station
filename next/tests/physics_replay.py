"""Re-run the scripted model contracts on an explicit physics clock.

This is trajectory and fault replay only. It cannot establish controller timing
or vision accuracy. The existing real-time tests remain separate.
"""

import sys
import unittest
from unittest.mock import patch
from station import robot
from station.pair import Pair
from tests.test_agent_sdk import Blind


class Stepped(Pair):
    def __init__(self, left, right, **kw):
        self.cell = left.cell
        assert isinstance(self.cell, Blind) and right.cell is self.cell
        alive = kw.pop("cameras")
        super().__init__(
            left, right, **kw, clock=lambda: float(self.cell.data.time), cameras=lambda: (self.clock(), alive()[1])
        )

    def _loop(self):
        while not self._stop.wait(0.002):
            with self.lock:
                self.cell.step(0.01)
                self.beat()


if __name__ == "__main__":
    modules = ["tests.test_" + name + "_sdk" for name in ("six_joint_arms", "joints", "other_arms")]
    with patch.object(robot, "Pair", Stepped), patch.object(Blind, "run", lambda self: self):
        suite = unittest.defaultTestLoader.loadTestsFromNames(sys.argv[1:] or modules)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(not result.wasSuccessful() or bool(result.skipped))
