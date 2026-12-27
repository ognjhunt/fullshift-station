"""The on-site computer can request an unpaid test but never supply its result."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from station import checkin
from station.files import Trouble


class SetupTest(unittest.TestCase):
    def setUp(self):
        self.station = SimpleNamespace(memory={})
        self.link = {"id": "one", "shifts": True, "key": "private"}
        self.prompt = {"state": "ready", "key": "123-1-0", "text": "Unpaid setup test"}
        checkin.remember_test(self.station, self.link, {**self.prompt, "other": "private"})

    def test_isolated_by_assignment(self):
        self.assertEqual(checkin.setup_test(self.station, self.link), self.prompt)
        self.assertIsNone(checkin.setup_test(self.station, {"id": "two"}))
        checkin.remember_test(self.station, self.link, {"state": "passed", "key": "bad", "text": "OK"})
        self.assertNotIn("key", checkin.setup_test(self.station, self.link))
        checkin.remember_test(self.station, self.link, None)
        self.assertIsNone(checkin.setup_test(self.station, self.link))

    def test_start_is_bound_to_the_current_office_prompt(self):
        with patch.object(checkin.fullshift, "link", return_value=self.link), \
                patch.object(checkin.fullshift, "ask", return_value=(200, {"ok": True})) as ask, \
                patch.object(checkin, "check_in") as refresh:
            with self.assertRaises(Trouble):
                checkin.start_test(self.station, {"key": "123-1-1"})
            self.station.memory["unreachable"] = 1
            with self.assertRaises(Trouble):
                checkin.start_test(self.station, self.prompt)
            self.station.memory.pop("unreachable")
            ask.assert_not_called()
            checkin.start_test(self.station, {**self.prompt, "passed": True, "hours": 0})
            ask.assert_called_once_with("POST", "/setup-test", "private", {"check": "123-1-0"}, timeout=8)
            refresh.assert_called_once()
            self.assertNotIn("shift_end", self.station.memory)
            with self.assertRaises(Trouble):
                checkin.start_test(self.station, self.prompt)

    def test_expiry_waits_for_uploads_without_renewing_the_timer(self):
        self.station.facts = {}
        self.station.memory["shift_end"] = 1
        checkin.remember_test(self.station, self.link, {"state": "testing", "text": "Watching"})
        with patch.object(checkin.fullshift, "link", return_value=self.link), \
                patch.object(checkin.fullshift, "ask", return_value=(200, {})) as ask, \
                patch.object(checkin.runs, "watched", return_value=True), \
                patch.object(checkin.fullshift, "setup", return_value={"sent": {"ready": True, "number": 3}}), \
                patch.object(checkin.fullshift, "unsent", return_value=[1]), \
                patch.object(checkin.fullshift, "_number", return_value=5), \
                patch.object(checkin.hardware, "receive"), patch.object(checkin.hardware, "report", return_value=None):
            checkin.check_in(self.station)
            status = ask.call_args.args[3]
            self.assertEqual((status["state"], status["queued"], status["last"]), ("idle", 1, 4))
            self.assertNotIn("passed", status)
