"""Optional tray faults must leave the standard shift and camera controls unchanged."""
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pair import BENCH
sys.path.insert(0, str(BENCH))
from run import parse


class DiagnosticOptions(unittest.TestCase):
    def options(self, *values):
        with tempfile.TemporaryDirectory() as home:
            command = ["run.py", *values, "--output", str(Path(home) / "trial.json")]
            with patch.object(sys, "argv", command), patch.object(sys, "stderr", io.StringIO()):
                return parse()

    def test_server_log_reports_only_fixed_categories(self):
        from run import server_diagnostics
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / "station.log"
            self.assertEqual(server_diagnostics(path), [])
            path.write_text("page: private URL and password\n"
                            '  File "private/station/server.py", line 341, in do_GET\n'
                            "PermissionError: secret folder\nValueError: private value\n"
                            "PermissionError: repeated\n", encoding="utf-8")
            self.assertEqual(server_diagnostics(path), ["PermissionError", "ValueError", "page"])
            path.write_bytes(b"private name and path\xff")
            self.assertEqual(server_diagnostics(path), ["unknown"])
            path.unlink()
            path.mkdir()
            self.assertEqual(server_diagnostics(path), ["unreadable"])

    def test_native_browser_home_starts_with_private_scratch_directories(self):
        from run import native_home
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            self.assertEqual(native_home(home), str(home))
            for path in ("Documents", "Downloads", "Library/Application Support"):
                self.assertTrue((home/path).is_dir())

    def test_export_loop_uses_fixed_sources_and_bounds_the_number_of_archives(self):
        self.assertEqual(self.options("exports", "--samples", "34", "--through", "2024-01-01T00:00:00+00:00").samples, 34)
        for flags in [("--samples", "121"), ("--package", "installed")]:
            with self.subTest(flags=flags), self.assertRaises(SystemExit):
                self.options("exports", *flags)

    def test_standard_workloads_keep_their_original_inputs(self):
        for name in ("browser", "shift", "outage", "tk-shift", "edges"):
            options = self.options(name)
            self.assertEqual(options.side_lag_ms, 0)
            self.assertIsNone(options.signal_tail)
            self.assertFalse(options.with_housekeeping)

    def test_identical_frame_control_matches_watch_and_never_changes_a_shift(self):
        for case in ("watch", "control"):
            self.assertTrue(self.options(case, "--identical").identical)
        for args in [("shift",), ("watch", "--seconds", "5"), ("control", "--texture", "scheduled")]:
            with self.subTest(args=args), self.assertRaises(SystemExit):
                self.options(*args, "--identical")

    def test_signal_diagnostics_are_explicit_and_bounded(self):
        replay = ("browser", "--timing", "signal")
        for condition in ("cut", "ready"):
            options = self.options(*replay, "--side-lag-ms", "245", "--signal-tail", condition)
            self.assertEqual((options.side_lag_ms, options.signal_tail), (245, condition))
        self.assertTrue(self.options("edges", "--with-housekeeping").with_housekeeping)
        for args in [("shift", "--signal-tail", "cut"), ("outage", "--side-lag-ms", "20"),
                     ("browser", "--side-lag-ms", "120"), (*replay, "--side-lag-ms", "-5"),
                     (*replay, "--views", "1", "--side-lag-ms", "130"), (*replay, "--side-lag-ms", "501"),
                     ("state", "--with-housekeeping")]:
            with self.subTest(args=args), self.assertRaises(SystemExit):
                self.options(*args)
