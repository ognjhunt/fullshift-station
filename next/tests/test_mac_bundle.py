"""The Mac packaging step never edits the installed interpreter or signs the result itself."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mac_bundle import runtime_libraries


class Libraries(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.lib = self.work / "libpython3.12.dylib"
        self.lib.write_bytes(b"original")
        self.entries = [(self.lib.name, str(self.lib), "BINARY"),
                        ("_ssl.so", "ssl.so", "BINARY"), ("libpython3.dylib", "target", "SYMLINK"),
                        ("Python.framework/Versions/3.12/Python", "Python", "BINARY")]

    def strip(self, args, **options):
        self.assertEqual(args[:3], ["/usr/bin/strip", "-x", "-o"])
        self.assertEqual(args[-1], str(self.lib))
        self.assertNotEqual(Path(args[3]), self.lib)
        Path(args[3]).write_bytes(b"small")

    def test_only_copies_with_matching_exports_reach_packaging(self):
        with patch("subprocess.run", self.strip), patch("subprocess.check_output", side_effect=[b"a\nb", b"b\na"]):
            with runtime_libraries(self.entries, self.work) as files:
                copy = Path(files[0][1])
                self.assertEqual(copy.read_bytes(), b"small")
                self.assertEqual(files[1:], self.entries[1:])
            self.assertFalse(copy.exists())
        self.assertEqual(self.lib.read_bytes(), b"original")
        self.assertEqual(self.entries[0][1], str(self.lib))

    def test_fall_back_to_original_when_tool_unavailable_or_exports_change(self):
        for strip in [self.strip, FileNotFoundError(), subprocess.CalledProcessError(1, "strip")]:
            with patch("subprocess.run", side_effect=strip), patch("subprocess.check_output", side_effect=[b"a", b"b"]):
                with runtime_libraries(self.entries, self.work) as files:
                    self.assertEqual(files, self.entries)
        self.assertEqual(self.lib.read_bytes(), b"original")
