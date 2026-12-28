"""Check the analysis itself, including failed and mismatched trials."""
import gzip
import json
import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

from compare import compare, describe, effect, samples
from gate import check
from pair import BENCH, build_trial, plan


class Analysis(unittest.TestCase):
    def test_extracted_package_must_match_before_it_runs(self):
        import sys
        with patch.object(sys, "path", [str(BENCH), *sys.path]):
            from build import check_install, contents
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            exe = root/"Fullshift"
            exe.write_bytes(b"release")
            calls = []

            def extract(stage, command, cwd):
                calls.append(stage)
                if stage == "install":
                    app = Path(command[-1])/exe.name
                    app.write_bytes(b"different")
                    app.chmod(0o755)

            with patch.object(sys, "platform", "linux"):
                with self.assertRaisesRegex(ValueError, "differs"):
                    check_install(contents(exe, "release"), extract, exe, root, root/"trial.tar.gz")
            self.assertEqual(calls, ["install"])

    def test_windows_delivery_is_a_local_copy_checked_from_the_new_folder(self):
        import sys
        with patch.object(sys, "path", [str(BENCH), *sys.path]):
            from build import check_install, contents
        with tempfile.TemporaryDirectory() as name, patch.object(sys, "platform", "win32"):
            root = Path(name).resolve()
            exe = root/"Fullshift.exe"
            exe.write_bytes(b"example")
            exe.chmod(0o755)
            calls = []
            record = contents(exe, "release")
            check_install(record, lambda *a: calls.append(a), exe, root, None)
            folder = root/"Installed Station"
            self.assertEqual(calls, [("installed_check", [str(folder/exe.name), "--check-build"], folder)])
            self.assertGreaterEqual(record["install_seconds"], 0)
            self.assertEqual((folder/exe.name).read_bytes(), b"example")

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

    def test_an_interrupted_pair_keeps_the_numbers_without_claiming_a_gain(self):
        with tempfile.TemporaryDirectory() as root:
            paths = [Path(root)/f"{i}.json" for i in range(6)]
            for i, path in enumerate(paths):
                path.write_text(json.dumps(dict(host={}, settings={}, suite="same", seed=1,
                    commit="a" if i < 3 else "b", packaged=True, started="034125"[i], ended=True,
                    failures=["Stopped to protect disk space"] if i == 5 else [],
                    measurements={"launch": {"screen_ms": [100 if i < 3 else 50]}})))
            trial = compare(paths[:3], paths[3:])
            self.assertEqual(trial["order"], ["AB", "BA", "AB"])
            metric = trial["metrics"]["launch.screen_ms"]
            self.assertEqual(metric["median"]["paired_percent"], [-50]*3)
            self.assertEqual(metric["median"]["direction"], "inconclusive")
            self.assertEqual(metric["p95"]["direction"], "inconclusive")
            row = json.loads(paths[-1].read_text())
            row["failures"] = []
            paths[-1].write_text(json.dumps(row))
            clean = compare(paths[:3], paths[3:])
            self.assertEqual(clean["metrics"]["launch.screen_ms"]["median"]["direction"], "lower")
            exited = compare(paths[:3], paths[3:], failures=["Process exited 1"])
            self.assertEqual(exited["metrics"]["launch.screen_ms"]["median"]["direction"], "inconclusive")
            # Power was lost halfway through the second gzip member.
            batch = gzip.compress(b'{"batch":{"interaction_ms":[25]}}\n')
            paths[-1].with_suffix(".samples.jsonl.gz").write_bytes(batch + batch[:14])
            partial = compare(paths[:3], paths[3:])
            self.assertIn("5.samples.jsonl.gz", " ".join(partial["issues"]))
            self.assertEqual(partial["metrics"]["camera.interaction_ms"]["after"]["n"], 1)
            self.assertEqual(partial["metrics"]["launch.screen_ms"]["median"]["direction"], "inconclusive")

    def test_missing_or_out_of_order_checkpoints_cannot_establish_a_gain(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)/"trial.json"
            trial = dict(measurements={}, settings=dict(workload="browser", attempts=2))
            for log, problem in (([], True), ([1], True), ([1, 1], True), ([2, 1], True), ([1, 2], False)):
                if log:
                    with gzip.open(path.with_suffix(".samples.jsonl.gz"), "wt") as stream:
                        for n in log:
                            stream.write(json.dumps(dict(attempt=n, batch=dict(observer_ms=[250])))+"\n")
                issues = []
                samples(trial, path, issues)
                self.assertEqual(bool(issues), problem, log)

    def test_gate_rejects_failed_or_partial_results(self):
        for value in ({}, {"ended": True, "failures": ["wrong answer"]}):
            with self.assertRaises(ValueError):
                check(value)
