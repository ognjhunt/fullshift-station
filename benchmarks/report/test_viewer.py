"""Exercise the disposable launcher handoff, without opening an OS browser."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from pair import BENCH
sys.path.insert(0, str(BENCH))
from icon import viewer


class TestViewer(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "Mac native window state")
    def test_temporary_home_reaches_foundation_in_the_child(self):
        # A Python home alone can still let a previous test's crash prompt block the next launch.
        with tempfile.TemporaryDirectory() as folder:
            probe = """
import ctypes as c, os
f = c.CDLL("/System/Library/Frameworks/Foundation.framework/Foundation")
objc = c.CDLL("/usr/lib/libobjc.A.dylib")
f.NSHomeDirectory.restype = c.c_void_p
objc.sel_registerName.argtypes = [c.c_char_p]
objc.sel_registerName.restype = c.c_void_p
objc.objc_msgSend.argtypes = [c.c_void_p, c.c_void_p]
objc.objc_msgSend.restype = c.c_char_p
home = objc.objc_msgSend(f.NSHomeDirectory(), objc.sel_registerName(b"UTF8String"))
if not os.path.samefile(home, os.environ["HOME"]):
    raise RuntimeError("Window state is not isolated")
"""
            driver = """
import subprocess, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from run import isolate
home = Path(sys.argv[2])
isolate(home)
for folder in ("Library/Application Support", "Downloads"):
    if not (home / folder).is_dir():
        raise RuntimeError("Missing temporary browser directories")
subprocess.run([sys.executable, "-IB", "-c", sys.argv[3]], check=True)
"""
            environment = dict(os.environ)
            environment.pop("CFFIXED_USER_HOME", None)
            subprocess.run([sys.executable, "-IB", "-c", driver, str(BENCH), folder, probe],
                           env=environment, check=True, timeout=30)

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
