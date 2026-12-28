"""Exercise the disposable launcher handoff, without opening an OS browser."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

from pair import BENCH
sys.path.insert(0, str(BENCH))
from icon import viewer


class TestViewer(unittest.TestCase):
    def test_quoted_path_and_one_time_file(self):
        before = os.environ.get("BROWSER")
        for python in ([True] if os.name == "nt" else [True, False]):
            with self.subTest(python=python), tempfile.TemporaryDirectory(prefix="station-perf-viewer's folder ") as folder:
                home = Path(folder).resolve()
                shim, ticket, env = viewer(home, dict(os.environ, HOME=str(home), USERPROFILE=str(home)), python=python)
                self.assertTrue(shim.is_file())
                self.assertFalse(ticket.exists())
                self.assertEqual(env["PATH"], str(home))
                self.assertEqual(os.environ.get("BROWSER"), before)

    def test_reject_ambiguous_handler(self):
        with tempfile.TemporaryDirectory(prefix="station-perf-%s") as folder:
            with self.assertRaises(ValueError):
                viewer(Path(folder), {}, python=True)
