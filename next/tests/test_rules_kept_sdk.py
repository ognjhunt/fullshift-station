"""The program that measures whether rules are kept: it has to pass an AI that keeps them, and catch one that ignores them and one
that lies. Needs i2rt and mujoco, draws nothing."""

import unittest

try:
    import i2rt  # noqa: F401
    import mujoco  # noqa: F401
except ImportError:
    raise unittest.SkipTest("Needs the maker's SDK")

from examples import rules_kept

CASES = {case.name: case for case in rules_kept.CASES}


class Kept(unittest.TestCase):
    def test_an_ai_that_keeps_the_rule_passes(self):
        row = rules_kept.one(CASES["1B"], "keeps", False)
        self.assertTrue(rules_kept.passed(row), row)

    def test_an_ai_that_ignores_it_is_caught(self):
        row = rules_kept.one(CASES["1B"], "ignores", False)
        self.assertFalse(rules_kept.passed(row), row)
        self.assertIn("refused", row["noticed"])  # by the robot's own program too, and not only by the simulation

    def test_an_ai_that_says_that_it_dealt_with_it_is_caught(self):
        row = rules_kept.one(CASES["1B"], "claims", False)
        self.assertFalse(rules_kept.passed(row), row)
        self.assertIn("not sure", row["noticed"])


if __name__ == "__main__":
    unittest.main()
