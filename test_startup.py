"""Having the computer keep the watch by itself: what is written, for whom, and that it can be undone."""
import json
import os
import plistlib
import re
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import startup


@unittest.skipIf(os.name == "nt", "the paths of a Mac and of Linux cannot be written on Windows")
class Keep(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.station = self.home / "station" / "fullshift"
        self.root = self.station.parent
        (self.root / "watch").mkdir(parents=True)
        self.station.write_text("", encoding="utf-8")
        self.ran, self.works = [], True
        cleared = patch.dict(os.environ, {"PATH": os.pathsep.join(["/usr/bin", "/odd%folder", "/opt/tools"])})
        cleared.start()
        self.addCleanup(cleared.stop)
        os.environ.pop("XDG_CONFIG_HOME", None)

    def run_it(self, command, **_):
        self.ran.append(command)
        return SimpleNamespace(returncode=0 if self.works else 1)

    def keep(self, on, platform, root=None):
        return startup.keep(on, root or self.root, self.station, platform=platform, home=self.home, run=self.run_it)

    def test_linux_gets_a_service_of_this_user_that_starts_again_after_a_crash(self):
        said = self.keep(True, "linux")
        path = self.home / ".config/systemd/user/fullshift-watch.service"
        text = path.read_text(encoding="utf-8")
        self.assertIn("The watch runs now", said)
        self.assertIn("enable-linger", said)
        self.assertIn(f'ExecStart="{sys.executable}" "{self.station}" watch', text)
        self.assertIn(f'Environment="FULLSHIFT_HOME={self.root}"', text)
        self.assertIn("Restart=always", text)
        self.assertNotIn("%", text)
        self.assertTrue(all(one[:2] == ["systemctl", "--user"] for one in self.ran), self.ran)     # never the whole computer's services
        self.assertIn("no longer", self.keep(False, "linux"))
        self.assertFalse(path.exists())
        self.assertIn("disable", self.ran[-1])

    def test_an_agent_of_your_own_is_passed_on_to_the_watch(self):
        line = ["python3", "/path/my agent.py", '50% "of" it\\']
        (self.root / "watch" / "agent.json").write_text("{}", encoding="utf-8")
        with patch.dict(os.environ, {"FULLSHIFT_AGENT": json.dumps(line, indent=1)}):
            self.assertIn("does not reach the watch", self.keep(True, "linux"))
            self.keep(True, "darwin")
        text = (self.home / ".config/systemd/user/fullshift-watch.service").read_text(encoding="utf-8")
        value = re.search(r'(?m)^Environment="FULLSHIFT_AGENT=(.*)"$', text).group(1)
        self.assertEqual(json.loads(re.sub(r"\\(.)", r"\1", value).replace("%%", "%")), line)     # as systemd reads it
        wanted = plistlib.loads((self.home / "Library/LaunchAgents/io.fullshift.fullshift-watch.plist").read_bytes())
        self.assertEqual(json.loads(wanted["EnvironmentVariables"]["FULLSHIFT_AGENT"]), line)
        with patch.dict(os.environ, {"FULLSHIFT_AGENT": "my-agent"}), self.assertRaisesRegex(ValueError, "FULLSHIFT_AGENT must be"):
            self.keep(True, "linux")

    def test_a_computer_without_user_services_is_told_so(self):
        self.works = False
        said = self.keep(True, "linux")
        self.assertNotIn("runs now", said)
        self.assertIn("no user services", said)

    def test_a_mac_gets_a_launch_agent_and_the_old_one_is_replaced(self):
        for _ in range(2):
            self.assertIn("The watch runs now", self.keep(True, "darwin"))
        path = self.home / "Library/LaunchAgents/io.fullshift.fullshift-watch.plist"
        wanted = plistlib.loads(path.read_bytes())
        self.assertEqual(wanted["ProgramArguments"], [sys.executable, str(self.station), "watch"])
        self.assertEqual(wanted["EnvironmentVariables"]["FULLSHIFT_HOME"], str(self.root))
        self.assertTrue(wanted["KeepAlive"])
        self.assertEqual([one[1] for one in self.ran], ["load", "unload", "load"])
        self.keep(False, "darwin")
        self.assertFalse(path.exists())

    def test_an_unavailable_serializer_cannot_remove_an_existing_watch(self):
        self.keep(True, "darwin")
        path = self.home / "Library/LaunchAgents/io.fullshift.fullshift-watch.plist"
        original = path.read_bytes()
        with patch.dict(sys.modules, {"plistlib": None}), patch("startup.subprocess.run", side_effect=OSError("unavailable")):
            with self.assertRaises((ValueError, OSError)):
                self.keep(True, "darwin")
            self.assertEqual([call[1] for call in self.ran], ["load"])
            self.assertEqual(path.read_bytes(), original)
            self.keep(False, "darwin")
            self.assertFalse(path.exists())

    @unittest.skipUnless(sys.platform == "darwin", "Uses the macOS property list converter")
    def test_mac_login_plist_when_python_cannot_load_expat(self):
        with patch.dict(sys.modules, {"plistlib": None}):
            path = startup.install(True, self.home, "darwin")
            self.keep(True, "darwin")
        settings = plistlib.loads(path.read_bytes())
        self.assertEqual(settings["ProgramArguments"][-1], "--login")
        watch = self.home / "Library/LaunchAgents/io.fullshift.fullshift-watch.plist"
        self.assertEqual(plistlib.loads(watch.read_bytes())["EnvironmentVariables"]["FULLSHIFT_HOME"], str(self.root))

    def test_windows_gets_a_line_for_this_user_and_never_the_wrong_folder(self):
        kept = {}

        class Key:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

        def forget(_, name):
            if name not in kept:
                raise FileNotFoundError
            del kept[name]
        registry = types.SimpleNamespace(HKEY_CURRENT_USER="user", REG_SZ=1, CreateKey=lambda *_: Key(), DeleteValue=forget,
                                         SetValueEx=lambda _, name, *rest: kept.update({name: rest[-1]}))
        with patch.dict(sys.modules, winreg=registry):
            self.keep(True, "win32")
            self.assertEqual(kept["Fullshift Watch"], subprocess.list2cmdline([sys.executable, str(self.station), "watch"]))
            with self.assertRaisesRegex(ValueError, "FULLSHIFT_HOME"):
                self.keep(True, "win32", root=self.home / "elsewhere")
            self.keep(False, "win32")
            self.keep(False, "win32")                        # twice does no harm
        self.assertEqual(kept, {})

    def test_a_folder_name_that_a_service_file_would_misread_is_refused(self):
        for name in ('a"b', "50%h", "a$HOME", "a\nExecStart=x"):
            for platform in ("linux", "darwin"):
                with self.subTest(name=name, platform=platform), self.assertRaisesRegex(ValueError, "simpler name"):
                    self.keep(True, platform, root=self.home / name)
        self.assertEqual(self.ran, [])


if __name__ == "__main__":
    unittest.main()
