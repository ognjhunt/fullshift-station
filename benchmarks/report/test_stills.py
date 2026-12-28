"""Deterministic independent evidence, including the supported no-photo path."""
import hashlib
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

from pair import BENCH

sys.path.insert(0, str(BENCH))
from stills import VIEWS, evidence, frame, storage


class StillsTests(unittest.TestCase):
    def test_windows_cpu_times_and_unavailable_handle(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from tkbench import windows_cpu_ms
        self.assertIsNone(windows_cpu_ms(object()))
        def read(handle, creation, exit_time, kernel, user):
            self.assertEqual(handle.value, 81)
            kernel._obj.value, user._obj.value = 2500, 72000
            return 1
        with patch("ctypes.windll", create=True) as dll:
            dll.kernel32.GetProcessTimes.side_effect = read
            self.assertEqual(windows_cpu_ms(SimpleNamespace(_handle=81)), 7.45)
            dll.kernel32.GetProcessTimes.side_effect = None
            dll.kernel32.GetProcessTimes.return_value = 0
            self.assertIsNone(windows_cpu_ms(SimpleNamespace(_handle=81)))

    def test_saved_photo_must_match_its_camera_bytes_checksum_and_attempt(self):
        from photos import verify
        raw = b"original"
        digest = hashlib.sha256(raw).hexdigest()
        expected = [("before", "side", raw)]
        shot = dict(when="before", camera="side", file="before-side.jpg", sha256=digest)
        record = dict(state="finished", photos=[shot])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            photo = path / shot["file"]
            photo.write_bytes(raw)
            seen = set()
            verify(path, record, expected, seen)
            with self.assertRaises(AssertionError):
                verify(path, record, expected, seen)
            for wrong in ({"camera": "robot"}, {"when": "after"}, {"sha256": "0"*64}):
                with self.assertRaises(AssertionError):
                    verify(path, dict(record, photos=[{**shot, **wrong}]), expected, set())
            photo.write_bytes(b"other")
            with self.assertRaises(AssertionError):
                verify(path, record, expected, set())

    def test_machine(self):
        with tempfile.TemporaryDirectory() as tmp:
            shots, hashes = evidence(Path(tmp), 3, "cannot tell", 0, 720)
            self.assertEqual(shots["settled_by"], "machine")
            self.assertIn("cannot tell", shots["reading"])
            self.assertFalse(shots["pictures"] or hashes or list(Path(tmp).iterdir()))

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "Optional picture fixtures need Pillow")
    def test_each_phase_and_view_is_a_new_picture(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            seen = set()
            for h in (720, 1080):
                for i, outcome in enumerate(("delivered", "not delivered", "cannot tell"), 1):
                    source, hashes = evidence(Path(tmp), i, outcome, len(VIEWS), h)
                    self.assertEqual(len(source["pictures"]), 8)
                    size = 0
                    for shot in source["pictures"]:
                        path = Path(shot["path"])
                        size += path.stat().st_size
                        digest = hashlib.sha256(path.read_bytes()).hexdigest()
                        self.assertEqual(digest, hashes[shot["when"], shot["view"]])
                        self.assertNotIn(digest, seen)
                        seen.add(digest)
                        with Image.open(path) as image:
                            self.assertEqual(image.size, (h*16//9, h))
                            image.verify()
                    self.assertLess(2*size, storage(1, 4, h))
                    self.assertEqual(frame(i, "end", "side", h, outcome), (Path(tmp)/"end-side.jpg").read_bytes())
