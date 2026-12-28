import tempfile
import unittest
from pathlib import Path

from native import archive_build, jobs, machine
from verify import MIB, evaluate


def record(name, **data):
    return dict(commit="synthetic", dirty=False, packaged=True, ended=True, settings=dict(
        workload=name, attempts=480, period=60, views=2, height=720), failures=[], measurements={name: data})


class Targets(unittest.TestCase):
    def test_launch_requires_independent_samples_and_includes_slow_restarts(self):
        result = evaluate(record("launch", screen_ms=[600]*9, reopen_ms=[2200]*10))
        self.assertEqual(result["checks"]["screen_ms.median"]["status"], "short sample")
        self.assertEqual(result["checks"]["reopen_ms.median"]["status"], "miss")

    def test_missing_counters_are_not_zero_and_rss_is_not_private_memory(self):
        result = evaluate(record("idle", resources=dict(seconds=300, totals={"app": {"rss": {"worst": 42}}})))
        for key in ("private_bytes.worst", "cpu_logical_cores"):
            self.assertEqual(result["checks"][key]["status"], "unknown")

    def test_missing_memory_samples_cannot_turn_into_a_pass(self):
        resources = dict(seconds=28800, totals={"app": {}},
                         macos={"errors": 1, "private_plus_swap": {"n": 479, "worst": 800*MIB, "steady_delta": 1}})
        data = record("shift", resources=resources)
        checks = evaluate(data)["checks"]
        for name in ("private_bytes.worst", "private_bytes.steady_delta"):
            self.assertEqual(checks[name]["status"], "unknown")
        resources["macos"]["private_plus_swap"]["worst"] = 1030*MIB
        self.assertEqual(evaluate(data)["checks"]["private_bytes.worst"]["status"], "miss")
        del resources["macos"]
        resources.update(samples=[{}, {}], totals={"app": {"private": {"n": 1, "worst": 12*MIB}}})
        self.assertEqual(evaluate(data)["checks"]["private_bytes.worst"]["status"], "unknown")

    def test_shared_memory_and_private_growth_have_separate_outcomes(self):
        resources = dict(seconds=28800, totals={"app": {"cpu_s": 24000, "cores": .8, "rss": {"worst": 2048*MIB}}},
                         macos={"errors": 0, "private_plus_swap": {"n": 480, "worst": 824*MIB, "steady_delta": 51*MIB}})
        data = record("shift", resources=resources, saved=480, received=480, wall_seconds=28800, timer_seconds=28800)
        data["failures"].append("Cross-attempt picture")
        checks = evaluate(data)["checks"]
        self.assertEqual(checks["cpu_logical_cores"]["status"], "within")
        self.assertEqual(checks["private_bytes.worst"]["status"], "within")
        for name in ("attempts_reconciled", "private_bytes.steady_delta", "configured_views"):
            self.assertEqual(checks[name]["status"], "miss")

    def test_a_sleep_cannot_certify_two_long_but_inconsistent_shift_clocks(self):
        sample = dict(timer_seconds=28800.1, wall_seconds=32608.1)
        for kind in ("shift", "outage", "tk-shift", "tk-run", "browser"):
            report = record(kind, **({"0": {"launches": [sample]}} if kind.startswith("tk-") else sample))
            self.assertEqual(evaluate(report)["checks"]["clock_difference_s"]["status"], "miss")
        report = record("shift", timer_seconds=28800.1)
        self.assertEqual(evaluate(report)["checks"]["clock_difference_s"]["status"], "unknown")
        report["measurements"]["shift"]["wall_seconds"] = 28800.2
        self.assertEqual(evaluate(report)["checks"]["clock_difference_s"]["status"], "within")
        report["measurements"]["shift"]["max_clock_difference_s"] = 15
        self.assertEqual(evaluate(report)["checks"]["clock_difference_s"]["status"], "miss")

    def test_failed_responsiveness_does_not_claim_an_evidence_mismatch(self):
        report = record("outage", saved=480, received=480, record_failures=[])
        report["failures"].append("UI long task over one second")
        checks = evaluate(report)["checks"]
        self.assertEqual(checks["finished_without_failures"]["status"], "miss")
        self.assertEqual(checks["attempts_reconciled"]["status"], "within")
        data = report["measurements"]["outage"]
        data["record_failures"].append("Missing or changed saved photo")
        self.assertEqual(evaluate(report)["checks"]["attempts_reconciled"]["status"], "miss")
        data["record_failures"].clear()
        data["received"] -= 1
        self.assertEqual(evaluate(report)["checks"]["attempts_reconciled"]["status"], "miss")
        data["received"] += 1
        report.pop("ended")
        self.assertEqual(evaluate(report)["checks"]["attempts_reconciled"]["status"], "miss")

    def test_an_extra_delay_cannot_cover_an_unreported_gap(self):
        report = record("shift", intervals_over_500ms=2, reported_delays={"count": 3},
                        delay_log=[dict(intervals=3, longest_ms=700)])
        data = report["measurements"]["shift"]
        def status():
            return evaluate(report)["checks"]["unreported_intervals"]["status"]
        self.assertEqual(status(), "unknown")
        data["delay_witness"] = dict(confirmed=1, missed=1)
        self.assertEqual(status(), "miss")
        data["delay_witness"] = dict(confirmed=2, missed=0)
        self.assertEqual(status(), "within")
        data["delay_log"].clear()
        self.assertEqual(status(), "miss")
        del data["delay_witness"]
        data["reported_delays"]["count"] = 1
        self.assertEqual(status(), "miss")

    def test_partial_tk_shift_and_missing_cli_cpu_are_uncertified(self):
        app = {"cores": .6}
        row = {"timer_seconds": 120, "wall_seconds": 120, "correct": 480, "photos": 1920,
               "resources": {"seconds": 120, "totals": {"app": app}}}
        data = record("tk-shift", **{"0": {"launches": [row]}})
        data.pop("ended")
        checks = evaluate(data)["checks"]
        self.assertEqual(checks["cpu_logical_cores"]["status"], "unknown")
        self.assertEqual(checks["correct"]["status"], "miss")
        self.assertEqual(checks["wall_seconds"]["status"], "miss")

    def test_dedicated_runner_identity_and_failed_build_record(self):
        self.assertEqual(machine("win32", "AMD64"), "windows-x64")
        self.assertEqual(machine("win32", "ARM64"), "windows-arm64")
        self.assertEqual(machine("darwin", "arm64"), "macos-arm64")
        self.assertEqual(machine("linux", "x86_64"), "linux-x64")
        self.assertEqual(machine("linux", "aarch64"), "linux-arm64")
        self.assertNotEqual(machine("linux", "i686"), "linux-x64")
        with tempfile.TemporaryDirectory() as d:
            source = Path(d)
            (source/"build.log").write_bytes(b"Build failed")
            (source/"Fullshift.exe").write_bytes(b"partial")
            archive_build(source, source/"kept")
            self.assertEqual([p.name for p in (source/"kept").iterdir()], ["build.log"])
            self.assertEqual((source/"kept"/"build.log").read_bytes(), b"Build failed")

    def test_native_modes_keep_hooks_out_of_long_shifts(self):
        for mode in ("managed", "standalone"):
            tasks = list(jobs(mode))
            self.assertEqual({job[0] for job in tasks}, {mode})
            self.assertEqual(sum(job[1] in ("shift", "tk-shift") for job in tasks), 1)
        self.assertNotIn("outage", [job[1] for job in jobs("smoke")])

    def test_native_driver_caps_only_job_measurements(self):
        self.assertFalse(any("--limit-inspector" in words for _, _, words in jobs("managed")))
        stages = list(jobs("managed", limit_inspector=True))
        self.assertEqual([name for _, name, words in stages if "--limit-inspector" in words],
                         ["shift", "outage"])
        stages[2][2].append("--via-icon")
        self.assertNotIn("--via-icon", stages[3][2])
