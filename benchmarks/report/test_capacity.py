import unittest

from capacity import bounds, trial
from test_verify import record


class Burst(unittest.TestCase):
    def test_limits_do_not_skip_failed_or_untested_repeats(self):
        def row(t, status, views=1):
            return dict(views=views, timing="signal", height=720, period=t, status=status)
        result = bounds([row(8, "within"), row(6, "within"), row(6, "miss"), row(4, "within"),
                         row(6, "short_or_unknown", 2)])
        self.assertEqual(result["signal/720p/1"]["tested_events_per_hour"], 450)
        self.assertEqual(result["signal/720p/1"]["first_unverified_period_s"], 6)
        self.assertIsNone(result["signal/720p/2"]["tested_events_per_hour"])

    def test_reconciliation_overrun_and_package_are_distinct(self):
        event = dict(observations=[dict(input_ms=10)]*100, correct=100, photos=400, timer_seconds=400.02, wall_seconds=400.02,
                     record_time={"n": 100}, resources={"totals": {"app": {"private": {"worst": 125, "n": 10}}}})
        raw = record("tk-run", **{"0": {"launches": [event]}})
        raw["settings"].update(attempts=100, period=4)
        self.assertEqual(trial(raw)["status"], "within")
        raw["packaged"] = False
        self.assertEqual(trial(raw)["status"], "short_or_unknown")
        event["timer_seconds"] = 405
        self.assertIn("count_or_period", trial(raw)["missed"])
        event["photos"] -= 1
        self.assertIn("evidence_or_watch", trial(raw)["missed"])

    def test_resets_are_events_and_do_not_inflate_job_rate(self):
        raw = record("browser", events=[dict(expected="finished"), dict(expected="not a job")],
                     saved=2, received=2, timer_seconds=20, rates=[], streams={})
        raw["settings"].update(attempts=2, period=10, timing="camera")
        row = trial(raw)
        self.assertEqual((row["actual_events_per_hour"], row["actual_jobs_per_hour"]), (360, 180))
        self.assertIn("event_samples", row["missing"])
        raw["measurements"]["browser"]["saved_in_window"] = 1
        self.assertIn("save_outside_period", trial(raw)["missed"])
        self.assertIn("camera_rates", row["missing"])
        self.assertNotEqual(row["status"], "within")
