"""Check the analysis itself, including failed and mismatched trials."""
import json
import tempfile
import unittest
from pathlib import Path

from compare import compare, describe, effect
from gate import check
from pair import plan


class Analysis(unittest.TestCase):
    def test_pair_driver_reverses_order_in_each_round(self):
        self.assertEqual(list(plan(3)), [("a", 1), ("b", 1), ("b", 2), ("a", 2), ("a", 3), ("b", 3)])

    def test_keep_all_samples_and_use_nearest_rank(self):
        row = describe(range(100, 0, -1))
        self.assertEqual((row["median"], row["p95"], row["p99"], row["first"], row["worst"]),
                         (50.5, 95, 99, 100, 100))
        self.assertEqual(describe([]), {"n": 0})

    def test_inconsistent_changes_large_noise_and_short_comparisons_are_inconclusive(self):
        def direction(points):
            return effect([[100]]*len(points), [[v] for v in points], "median")["direction"]
        self.assertEqual(direction([90, 85, 88]), "lower")
        self.assertEqual(direction([116, 115, 117]), "higher")
        for changes in ([90, 89], [90, 99, 90], [110, 93, 88], [5, 70, 94], [100, 100, 100]):
            self.assertEqual(direction(changes), "inconclusive")

    def test_flag_inconsistency_without_losing_raw_failure(self):
        with tempfile.TemporaryDirectory() as root:
            paths = [Path(root)/str(i) for i in range(6)]
            for i, path in enumerate(paths):
                path.write_text(json.dumps(dict(host={}, engine="other" if i == 4 else "test",
                    settings={}, suite="same", seed=1, commit="a" if i < 3 else "b", packaged=True,
                    started="142035"[i], ended=True, failures=["timeout"] if i == 3 else [],
                    measurements={"launch": {"screen_ms": [i+1]}})))
            result = compare(paths[:3], paths[3:])
            self.assertEqual(result["order"], ["BA", "BA", "AB"])
            self.assertIn("3 timeout", result["issues"])
            self.assertIn("Mismatched engine", result["issues"])
            self.assertIn("Need at least three alternating pairs", result["issues"])
            self.assertEqual(result["metrics"]["launch.screen_ms"]["after"]["n"], 3)

    def test_gate_rejects_failed_or_partial_results(self):
        for value in ({}, {"ended": True, "failures": ["wrong answer"]}):
            with self.assertRaises(ValueError):
                check(value)
