"""Package measurements stay inside each launch's isolated temporary folder."""
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock
from pathlib import Path

from pair import BENCH
sys.path.insert(0, str(BENCH))
from run import defer_interrupt, exited
from tkbench import run_probe, temporary_bytes


class DesktopMeasures(unittest.TestCase):
    def test_exit_includes_cleanup_and_keeps_the_child_status(self):
        with tempfile.TemporaryDirectory() as folder:
            for code in (0, 17):
                stamp = Path(folder) / "exiting"
                script = ("import atexit,time,pathlib\n"
                          "atexit.register(lambda: pathlib.Path('exiting').write_text(str(time.perf_counter_ns())))\n"
                          f"raise SystemExit({code})")
                result, stopped = run_probe([sys.executable, "-I", "-c", script], None, folder, timeout=15)
                self.assertEqual(result.returncode, code)
                self.assertLessEqual(int(stamp.read_text()), stopped)
                self.assertLessEqual(stopped, time.perf_counter_ns())
                stamp.unlink()

    def test_stuck_child_retains_a_bounded_wait(self):
        command = [sys.executable, "-I", "-c", "import time\ntime.sleep(60)"]
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(subprocess.TimeoutExpired) as error:
            run_probe(command, None, folder, timeout=0.1)
        self.assertEqual(error.exception.cmd, command)

    def test_stop_between_browser_calls_and_restore_handler(self):
        previous = signal.getsignal(signal.SIGINT)
        with self.assertRaises(KeyboardInterrupt):
            with defer_interrupt() as check:
                check()
                signal.getsignal(signal.SIGINT)(signal.SIGINT, None)
                # The driver must return to its caller before throwing.
                ready = True
                check()
                self.fail("interrupt was lost")
        self.assertTrue(ready)
        self.assertIs(signal.getsignal(signal.SIGINT), previous)

    def test_late_stop_cannot_be_recorded_as_a_pass(self):
        with self.assertRaises(KeyboardInterrupt):
            with defer_interrupt():
                signal.getsignal(signal.SIGINT)(signal.SIGINT, None)

    def test_interrupted_failure_preserves_the_original_exception(self):
        previous = signal.getsignal(signal.SIGINT)
        with self.assertRaisesRegex(ValueError, "bad reply"):
            with defer_interrupt():
                signal.getsignal(signal.SIGINT)(signal.SIGINT, None)
                raise ValueError("bad reply")
        self.assertIs(signal.getsignal(signal.SIGINT), previous)

    def test_forced_cleanup_keeps_the_missed_exit_deadline(self):
        app, failures = Mock(), []
        app.wait.side_effect = [0, subprocess.TimeoutExpired("synthetic", 8), TimeoutError()]
        self.assertTrue(exited(app, 8, failures, "test desktop"))
        self.assertFalse(failures)
        self.assertFalse(exited(app, 8, failures, "test desktop"))
        self.assertFalse(exited(app, 6, failures, "test viewer", TimeoutError))
        self.assertEqual(len(failures), 2)
        self.assertIn("test desktop", failures[0])
        self.assertIn("6 s", failures[1])
        app.kill.assert_not_called()

    def test_nested_files_and_teardown(self):
        with tempfile.TemporaryDirectory() as workspace:
            tmp = Path(workspace) / "tmp"
            tmp.mkdir()
            self.assertEqual(temporary_bytes(tmp), 0)
            nested = tmp / "_MEItest" / "data"
            nested.mkdir(parents=True)
            (nested / "runtime").write_bytes(b"binary")
            (tmp / "work").write_bytes(b"123")
            self.assertEqual(temporary_bytes(tmp), 9)
            (nested / "runtime").unlink()
            self.assertEqual(temporary_bytes(tmp), 3)

    def test_links_are_not_installed_again(self):
        with tempfile.TemporaryDirectory() as workspace:
            outside = Path(workspace) / "outside"
            outside.mkdir()
            (outside / "target").write_bytes(b"test")
            tmp = Path(workspace) / "tmp"
            tmp.mkdir()
            try:
                (tmp / "folder").symlink_to(outside, target_is_directory=True)
                (tmp / "file").symlink_to(outside / "target")
            except (OSError, NotImplementedError) as problem:
                self.skipTest(str(problem))
            self.assertEqual(temporary_bytes(tmp), 0)
