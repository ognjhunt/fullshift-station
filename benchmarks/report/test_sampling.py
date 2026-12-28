"""Waiting for an OS process survey must not delay the synthetic controller."""
import os
import sys
import unittest
from importlib.util import find_spec
from threading import Event
from unittest.mock import patch

from pair import BENCH
sys.path.insert(0, str(BENCH))


@unittest.skipUnless(find_spec("psutil"), "requires the resource measurement extra")
class MeterTests(unittest.TestCase):
    def setUp(self):
        from telemetry import Meter
        # Inspect only this synthetic workload.
        self.meter = Meter(station=os.getpid())

    def test_slow_survey_cannot_queue_more_surveys_or_drop_the_final_measurement(self):
        entered, release = Event(), Event()
        meter = self.meter
        sample = meter.sample

        def slow():
            entered.set()
            if not release.wait(10):
                raise TimeoutError("survey blocked the controller")
            sample()

        try:
            with patch.object(meter, "sample", slow):
                self.assertTrue(meter.request())
                self.assertTrue(entered.wait(5))
                self.assertEqual(len(meter.rows), 1)
                for _ in range(5):
                    self.assertFalse(meter.request())
        finally:
            release.set()
            report = meter.finish()
        self.assertEqual(len(report["samples"]), 3)
        self.assertTrue(all(row["survey_ms"] >= 0 for row in report["samples"]))

    def test_a_failed_survey_is_reported_at_shutdown(self):
        with patch.object(self.meter, "sample", side_effect=OSError("no process info")):
            self.meter.request()
        with self.assertRaisesRegex(OSError, "no process info"):
            self.meter.finish()
