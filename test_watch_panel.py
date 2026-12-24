"""The desktop window of the watch, on a real or a virtual screen."""
import gc
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import common
import incidents


try:
    import tkinter as tk
    import watch_panel
except ImportError:
    tk = None                                                # some computers have a Python without windows


@unittest.skipUnless(tk, "this Python has no windows")
class Watch(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.now = common.utcnow()
        common.write(self.root / "watch" / "now.json", {"at": common.stamp(self.now), "shift": {"state": "on", "start": None, "end": None}, "robot": {}, "cameras": [],
                                                        "incidents": [], "due": [], "problems": [], "last round": None})

    def test_the_headline_is_honest_about_a_watch_that_stopped(self):
        line, bad = watch_panel.headline(self.root, self.now)
        self.assertEqual((line, bad), ("Nothing is wrong.", False))
        line, bad = watch_panel.headline(self.root, self.now + common.timedelta(minutes=30))
        self.assertTrue(bad)
        self.assertIn("has not looked", line)

    def test_the_keeper_stops_when_told_and_shows_why_it_does_not_run(self):
        first = watch_panel.Keeper(self.root)
        until = time.time() + 20
        while time.time() < until and (common.read(self.root / "watch" / "now.json") or {}).get("at") == common.stamp(self.now):
            time.sleep(0.1)
        second = watch_panel.Keeper(self.root)
        while time.time() < until and not second.why:
            time.sleep(0.05)
        self.assertIn("already running", second.why)
        self.assertIsNone(first.why)
        for one in (first, second):
            one.end()
            self.assertFalse(one.thread.is_alive())


@unittest.skipUnless(os.environ.get("DISPLAY") and os.name == "posix", "needs a desktop")
class Panel(unittest.TestCase):
    def setUp(self):
        Watch.setUp(self)
        self.window = tk.Tk()
        self.window.withdraw()
        self.addCleanup(self.close)
        self.app = SimpleNamespace(window=self.window, config={"root": str(self.root), "who": "Sam Ito"}, keeper=SimpleNamespace(why=None), remember=lambda *_: None, watching=None)

    def close(self):
        self.window.destroy()
        self.window = self.app = None
        gc.collect()                                         # Tk may only be let go in the thread that made it

    def buttons(self, panel):
        return [child.cget("text") for child in panel.steps.winfo_children()]

    def test_only_the_steps_that_make_sense_are_offered_and_they_are_written_down(self):
        name = incidents.open_incident(self.root, "jam", self.now, "Two cups stuck", part=None, last_good=None, by="Ana", who="person")
        panel = watch_panel.Panel(self.app)
        panel.chosen = name
        panel.refresh()
        self.assertEqual(self.buttons(panel), ["I have it", "It is fixed", "It was nothing"])
        self.assertIn("Two cups stuck", panel.body.get("1.0", "end"))
        self.assertNotIn(name, panel.body.get("1.0", "end"))
        with patch.object(watch_panel.simpledialog, "askstring", return_value="Sam Ito"):
            panel.steps.winfo_children()[0].invoke()
            self.assertEqual(incidents.load(self.root, name)["owner"]["person"], "Sam Ito")
            self.assertEqual(self.buttons(panel), ["It is fixed", "It was nothing"])
            panel.steps.winfo_children()[0].invoke()
        self.assertTrue(incidents.load(self.root, name)["fixed"])
        self.assertNotIn("Work may count again", self.buttons(panel))        # nothing is shown yet
        self.assertIn("Confirm: area checked", self.buttons(panel))

    def test_saying_nothing_does_nothing(self):
        name = incidents.open_incident(self.root, "jam", self.now, "Two cups stuck", part=None, last_good=None, by="Ana", who="person")
        panel = watch_panel.Panel(self.app)
        panel.chosen = name
        panel.refresh()
        before = incidents.load(self.root, name)
        with patch.object(watch_panel.simpledialog, "askstring", return_value=None):
            for button in list(panel.steps.winfo_children()):
                button.invoke()
        self.assertEqual(incidents.load(self.root, name), before)


if __name__ == "__main__":
    unittest.main()
