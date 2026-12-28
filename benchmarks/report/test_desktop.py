"""Package measurements stay inside each launch's isolated temporary folder."""
import sys
import tempfile
import unittest
from pathlib import Path

from pair import BENCH
sys.path.insert(0, str(BENCH))
from tkbench import temporary_bytes


class DesktopMeasures(unittest.TestCase):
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
