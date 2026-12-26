"""An installer identifier on its own cannot connect a machine."""
import hashlib
import os
import time
from unittest.mock import patch

from .bench import Bench
from station import enrollment, fullshift, hardware
from station.files import read_json, write_json

JOB = "FS-123456ABCDEF"
HINT = "a" * 43
RECEIPT = "b" * 43
KEY = "0" * 64 + "." + "c" * 43


class Installation(Bench):
    def setUp(self):
        super().setUp()
        for mock in [patch.dict(os.environ, FULLSHIFT_MANAGED_JOB=JOB, FULLSHIFT_INSTALL_ID=HINT),
                     patch.object(fullshift, "ADDRESS", "https://visit.example.test/api/fleet")]:
            mock.start()
            self.addCleanup(mock.stop)
        with self.station.edit() as facts:
            facts["name"] = JOB
        self.kit = dict(id="HW-123456ABCDEF", name="Station webcam", driver="vendor", views=["main"])
        hardware.assign(self.station, self.kit)
        self.path = enrollment._file(self.station)

    def begin(self):
        url = enrollment.start(self.station, 8757)
        pending = read_json(self.path)
        secret = pending["secret"]
        challenge = hashlib.sha256(secret.encode()).hexdigest()
        self.assertNotIn(secret, url)
        self.assertEqual(url, f"https://visit.example.test/p/{JOB}/technician/activate/{HINT}/{challenge}/8757")
        self.assertIsNone(enrollment.start(self.station, 8757))
        self.assertFalse(enrollment.waiting(self.station))
        self.do("install.receive", receipt=RECEIPT)
        self.assertTrue(enrollment.waiting(self.station))
        self.assertIsNone(fullshift.link(self.station))
        return secret

    def test_acceptance_is_required_and_proof_stays_private(self):
        secret = self.begin()
        self.do("install.receive", receipt="x"*43)
        self.assertTrue(self.look("fullshift")["installing"])
        self.assertNotIn(secret, repr(self.look("fullshift")))
        approved = dict(shifts=True, job=JOB, token=KEY, retention=7, hardware=self.kit)
        with patch.object(fullshift, "ask", side_effect=[fullshift.Away(),
                          (200, dict(waiting=True)), (200, {**approved, "job":"FS-111111111111"}),
                          (200, approved)]) as ask:
            for _ in range(3):
                enrollment.finish(self.station)
                self.assertIsNone(fullshift.link(self.station))
                self.assertTrue(enrollment.waiting(self.station))
            enrollment.finish(self.station)
            ask.assert_called_with("POST", "/activate", RECEIPT + "." + secret, {"job": JOB}, timeout=5)
            self.assertEqual(fullshift.link(self.station)["key"], KEY)
            self.assertEqual(self.station.facts["v2_retention"], 7)
            self.assertFalse(enrollment.waiting(self.station))
            self.assertEqual(read_json(self.path), {"hint": HINT})
            enrollment.finish(self.station)
            self.assertEqual(ask.call_count, 4)
            self.assertIsNone(enrollment.start(self.station, 8757))

    def test_expired_and_foreign_callbacks_do_not_enroll(self):
        for value in ["", "tampered", "a"*44]:
            with patch.dict(os.environ, FULLSHIFT_INSTALL_ID=value):
                self.assertIsNone(enrollment.start(self.station, 8757))
        self.assertIsNone(enrollment.start(self.station, 8767))
        self.assertIsNone(enrollment.start(None, 8757))
        with patch.object(fullshift, "ADDRESS", "http://127.0.0.1:8750/api/fleet"):
            self.assertIsNone(enrollment.start(self.station, 8757))
        self.assertFalse(self.path.exists())
        enrollment.start(self.station, 8757)
        write_json(self.path, {**read_json(self.path), "at": time.time()-601}, private=True)
        self.do("install.receive", receipt=RECEIPT)
        self.assertFalse(enrollment.waiting(self.station))
        self.assertIsNone(fullshift.link(self.station))

    def test_denial_returns_to_code_without_automatic_retries(self):
        self.begin()
        with patch.object(fullshift, "ask", return_value=(401, {"connected":False})) as ask:
            enrollment.finish(self.station)
            enrollment.finish(self.station)
            self.assertEqual(ask.call_count, 1)
        self.assertFalse(enrollment.waiting(self.station))
        self.assertFalse(self.look("fullshift")["connected"])
        self.assertEqual(read_json(self.path), {"hint": HINT})
