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

    def test_refresh_does_not_repaint_an_unchanged_header_or_selection(self):
        panel = watch_panel.Panel(self.app)
        with patch.object(panel.head, "config", wraps=panel.head.config) as head, \
                patch.object(panel.quiet, "config", wraps=panel.quiet.config) as message, \
                patch.object(panel.list, "selection_clear", wraps=panel.list.selection_clear) as clear:
            panel.refresh()
            head.assert_not_called()
            message.assert_not_called()
            clear.assert_not_called()
            self.app.keeper.why = "Check the connection."
            (self.root / "watch" / "now.json").unlink()
            panel.refresh()
            self.assertIn("starting", panel.head.cget("text"))
            self.assertEqual(panel.quiet.cget("text"), self.app.keeper.why)
            self.assertEqual(panel.list.curselection(), (0,))

    def test_list_and_selected_incident_use_the_same_read(self):
        name = incidents.open_incident(self.root, "jam", self.now, "First", by="Ana", who="person")
        with patch.object(incidents, "_all", wraps=incidents._all) as reads:
            panel = watch_panel.Panel(self.app)
            self.assertEqual(reads.call_count, 1)
            reads.reset_mock()
            panel.chosen = name
            panel.refresh()
            self.assertEqual(reads.call_count, 1)
            self.assertIn("First", panel.body.get("1.0", "end"))
        incidents.add(self.root, name, "false alarm", self.now, who="person", person="Ana", why="Reflections")
        panel.refresh()
        self.assertIn("It is over.", panel.body.get("1.0", "end"))
        self.assertEqual(self.buttons(panel), [])

    def test_rapid_reopen_reuses_only_the_watch_window_and_reloads_current_work(self):
        name = incidents.open_incident(self.root, "jam", self.now, "First", part=None, last_good=None, by="Ana", who="person")
        panel = watch_panel.Panel(self.app)
        panel.chosen = name
        panel.refresh()
        dialog = tk.Toplevel(panel.window)
        panel.close()
        self.assertFalse(dialog.winfo_exists())
        self.assertTrue(panel.closed)
        self.assertEqual(panel.window.state(), "withdrawn")
        next_id = incidents.open_incident(self.root, "jam", self.now, "Second", part=None, last_good=None, by="Ana", who="person")
        for _ in range(16):
            panel.show()
            self.window.update_idletasks()
            self.assertTrue(panel.window.winfo_ismapped())
            self.assertFalse(panel.closed)
            self.assertIsNone(panel.chosen)
            self.assertIn(next_id, [one["id"] for one in panel.items])
            self.assertEqual(panel.list.size(), 3)
            panel.close()
        self.assertEqual(self.window.winfo_children(), [panel.window])

    def test_a_dismissed_watch_is_still_an_independent_window_on_reopen(self):
        self.window.deiconify()
        panel = watch_panel.Panel(self.app)
        self.window.update_idletasks()
        self.assertTrue(self.window.winfo_viewable())
        panel.close()
        panel.show()
        self.window.update_idletasks()
        self.assertFalse(str(panel.window.transient()))
        self.window.withdraw()
        self.window.update_idletasks()
        self.assertTrue(panel.window.winfo_viewable())

    def test_a_late_action_cannot_open_a_dialog_after_reopening(self):
        panel = watch_panel.Panel(self.app)
        received, handlers = [], []
        def finish():
            handlers.pop()()
        with patch.object(panel.window, "after", side_effect=lambda delay, call: handlers.append(call)), \
                patch.object(watch_panel.actions, "do", return_value="outdated"), \
                patch.object(watch_panel.threading.Thread, "start", lambda thread: thread.run()):
            panel.slow("Testing", "doctor", then=received.append)
        panel.close()
        panel.show()
        finish()
        self.assertFalse(received)
        self.assertFalse(handlers)

    def test_refresh_reuses_commands_and_identical_choices_still_address_the_right_incident(self):
        def jam(title):
            return incidents.open_incident(self.root, "jam", self.now, title, part=None, last_good=None, by="Ana", who="person")
        first, second = jam("One"), jam("Two")
        self.assertNotEqual(first, second)
        panel = watch_panel.Panel(self.app)
        panel.chosen = first
        panel.refresh()
        def commands():
            return len(self.window.tk.call("info", "commands"))
        before = commands()
        for _ in range(100):
            panel.refresh()
        self.assertEqual(commands(), before)
        panel.chosen = second
        panel.refresh()
        with patch.object(panel, "say") as say:
            panel.steps.winfo_children()[0].invoke()
            self.assertEqual(say.call_args.args[0]["id"], second)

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
