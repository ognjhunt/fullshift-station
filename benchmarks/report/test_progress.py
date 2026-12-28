import gzip
import json
import tempfile
import unittest
from pathlib import Path

from progress import progress


class Progress(unittest.TestCase):
    def test_open_stream_is_not_a_final_result(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"trial.json"
            path.write_text(json.dumps(dict(settings=dict(workload="shift", attempts=480),
                                            started="test", failures=[])))
            self.assertEqual(progress(path)["checkpoints"], 0)
            stream = path.with_suffix(".samples.jsonl.gz")
            one = dict(attempt=1, time=1, rates=[dict(key="above", fps=29)],
                       batch=dict(observer_ms=[256, 501], save_at_ms=[2]))
            data = gzip.compress((json.dumps(one)+"\n").encode())
            stream.write_bytes(data)
            row = progress(path)
            self.assertIsNone(row["ended"])
            self.assertEqual((row["saved_responses"], row["intervals_over_500ms"]), (1, 1))
            self.assertEqual(row["fps_samples"]["above"]["median"], 29)
            stream.write_bytes(data + data[:10])
            self.assertTrue(progress(path)["incomplete_tail"])
            stream.write_bytes(data + data)
            with self.assertRaisesRegex(ValueError, "repeated"):
                progress(path)

    def test_an_interruption_is_visible_before_the_trial_ends(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"trial.json"
            path.write_text(json.dumps(dict(settings=dict(workload="shift", attempts=480, period=60),
                                            started="test", failures=[])))
            with gzip.open(path.with_suffix(".samples.jsonl.gz"), "wt") as f:
                for n, drift in enumerate((0.1, -35, 0), 1):
                    row = dict(attempt=n, time=60*n, clock_difference_s=drift, batch={}, rates=[])
                    f.write(json.dumps(row)+"\n")
            status = progress(path)
            self.assertEqual(status["max_clock_difference_s"], 35)
            self.assertEqual(status["first_clock_mismatch"], 2)
            self.assertIsNone(status["ended"])

    def test_older_desktop_trials_can_compare_wall_and_schedule_across_commands(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"trial.json"
            path.write_text(json.dumps(dict(settings=dict(workload="tk-shift", attempts=480, period=60),
                                            started="test", failures=[])))
            with gzip.open(path.with_suffix(".samples.jsonl.gz"), "wt") as f:
                for n, (wall, delay) in enumerate(((1001, 1000), (1064, 4000), (1161, 1000)), 1):
                    command = dict(record_ms=32, command_ns=wall*10**9, input_ms=delay)
                    f.write(json.dumps(dict(attempt=n, time=wall, command=command, reported=n-1))+"\n")
            status = progress(path)
            self.assertEqual(status["first_clock_mismatch"], 3)
            self.assertEqual(status["max_clock_difference_s"], 40)

    def test_standalone_report_can_lag_a_record(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"tk.json"
            path.write_text(json.dumps(dict(settings=dict(workload="tk-shift", attempts=480),
                                            started="test", failures=["stopped"])))
            with gzip.open(path.with_suffix(".samples.jsonl.gz"), "wt") as f:
                f.write(json.dumps(dict(attempt=1, time=1, command=dict(record_ms=400), reported=0))+"\n")
            row = progress(path)
            self.assertEqual(row["record_commands"], 1)
            self.assertEqual(row["reported_at_last_command"], 0)
            self.assertEqual(row["failures"], 1)
