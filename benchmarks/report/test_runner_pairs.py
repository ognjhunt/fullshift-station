"""The hosted matrix must compare both builds on the same machine and retain failures."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import runner_pairs


class RunnerPairs(unittest.TestCase):
    def test_plans_keep_the_same_workload_and_both_builds(self):
        for plan in ("history", "packages"):
            with self.subTest(plan=plan), tempfile.TemporaryDirectory() as scratch:
                output = Path(scratch) / "results"
                calls = []

                def run(command):
                    calls.append(command)
                    if command[2].endswith("build.py"):
                        folder = Path(command[command.index("--output")+1])
                        folder.mkdir()
                        (folder / "build.log").write_text("built")
                    return subprocess.CompletedProcess(command, 0)

                with patch.object(runner_pairs.subprocess, "run", run):
                    self.assertEqual(runner_pairs.measure(plan, "A", "B", output, "chromium"), [])
                trials = [c for c in calls if c[2].endswith("pair.py")]
                self.assertEqual(len(trials), 3 if plan == "history" else 4)
                for command in trials:
                    self.assertEqual(command[3:7], ["--before", "A", "--after", "B"])
                    if plan == "history":
                        self.assertNotIn("--packages", command)
                        self.assertEqual(command[command.index("--samples")+1], "34")
                    else:
                        i = command.index("--packages")
                        left, right = map(Path, command[i+1:i+3])
                        self.assertEqual(left.name[:-2], right.name[:-2])
                        self.assertTrue(left.name.endswith("-a") and right.name.endswith("-b"))
                        self.assertFalse(left.exists())
                        self.assertTrue((output / left.name / "build.log").is_file())
                if plan == "packages":
                    self.assertEqual(len(calls), 8)
                    self.assertIn("--limit-inspector", trials[1])
                    self.assertEqual(trials[1][trials[1].index("--attempts")+1], "34")

    def test_failed_builds_cannot_be_silently_compared(self):
        with tempfile.TemporaryDirectory() as scratch:
            with patch.object(runner_pairs.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)) as run:
                self.assertEqual(runner_pairs.measure("packages", "A", "B", Path(scratch) / "results", "webkit"),
                                 ["managed-a", "standalone-a"])
            self.assertEqual(run.call_count, 2)
