"""Keep idle costs independent of the length of the recorded day."""
import unittest
from collections import Counter

from gate import check


class HistoryBudget(unittest.TestCase):
    def setUp(self):
        self.data = dict(ended=True, failures=[], settings=dict(workload="quick", profile=True, samples=1),
                         measurements=dict(quick={}, standalone={}, uploads={"retry_drain": {"wall_ms": [1]}}))
        for n in ("0", "480"):
            m = self.data["measurements"]
            m["quick"][n] = {name: dict(wall_ms=[1000], profile={"calls": Counter()})
                             for name in ("warm", "mark", "edit")}
            m["standalone"][n] = dict(outcomes={"count": int(n)}, pack_files=1)

    def test_direct_file_reads_are_counted_even_when_the_json_helper_is_bypassed(self):
        calls = self.data["measurements"]["quick"]["480"]["warm"]["profile"]["calls"]
        check(self.data)
        for operation, amount in (("_io.open", 480), ("_dates", 1), ("nt.stat", 480), ("posix.stat", 480),
                                  ("nt.open", 33), ("posix.open", 33), ("nt.fstat", 201), ("posix.fstat", 201),
                                  ("nt.read", 65), ("posix.read", 65)):
            with self.subTest(operation=operation):
                calls[operation] = amount
                with self.assertRaisesRegex(ValueError, "I/O budget"):
                    check(self.data)
                calls.clear()
        calls.update({"_io.open": 20, "posix.open": 13})
        with self.assertRaisesRegex(ValueError, "I/O budget"):
            check(self.data)
        calls.clear()
        self.data["measurements"]["quick"]["480"]["edit"]["profile"]["calls"]["_dates"] = 2
        check(self.data)
