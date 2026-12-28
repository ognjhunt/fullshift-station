"""Check the analysis itself, including failed and mismatched trials."""
import json
import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

from compare import compare, describe, effect
from gate import check
from pair import BENCH, build_trial, plan


class Analysis(unittest.TestCase):
    def test_mac_button_probe_uses_packaged_layout_without_changing_the_release(self):
        import sys
        with patch.object(sys, "path", [str(BENCH), *sys.path]):
            from build import options
        with tempfile.TemporaryDirectory() as folder, patch.object(sys, "platform", "darwin"):
            source = Path(folder)
            spec = source/"standalone-mac.spec"
            original = "analysis = Analysis(['desktop.py'])"
            spec.write_text(original)
            self.assertEqual(options(source, "standalone", "release", False), (source, [spec.name]))
            _, files = options(source, "standalone", "release", True)
            program = (source/files[0]).read_text()
            context = {"Analysis": lambda paths, runtime_hooks: runtime_hooks}
            exec(program, context)
            self.assertEqual(context["analysis"], [str(BENCH/"tk_hook.py")])
            self.assertEqual(spec.read_text(), original)

    def test_build_comparison_preserves_logs_and_failed_attempts(self):
        def package(command, **options):
            output = Path(command[-1])
            output.mkdir()
            (output/"build.log").write_bytes(b"trace")
            if not status:
                (output/"benchmark-build.json").write_text(json.dumps(dict(
                    host={}, commit="abc", edition="managed", instrumented=False, build_seconds=2.3,
                    installed_bytes=22, download_bytes=14)))
            return CompletedProcess(command, status)

        with tempfile.TemporaryDirectory() as folder, patch("pair.subprocess.run", side_effect=package):
            for status in (0, 2):
                path = Path(folder)/f"{status}.json"
                with path.with_suffix(".log").open("w") as stream:
                    result = build_trial(path, stream, "abc", "managed")
                self.assertEqual(result.returncode, status)
                self.assertEqual(path.with_suffix(".build.log").read_bytes(), b"trace")
                data = json.loads(path.read_bytes())
                self.assertEqual(bool(data["failures"]), bool(status))
                self.assertEqual(data["measurements"]["build"], {} if status else
                                 dict(build_ms=2300, installed_bytes=22, download_bytes=14))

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
