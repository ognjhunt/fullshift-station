"""The recheck probe must use release-specific caches without changing the result."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from history import corrections, refresh, shift_counts


class Recheck(unittest.TestCase):
    def test_a_long_calendar_keeps_the_default_spacing_inside_each_day(self):
        from workloads import records
        with tempfile.TemporaryDirectory() as folder:
            root = records(Path(folder), 5, False, "2026-12-12T16:00:00+00:00", per_day=2)
            stamps = sorted(json.loads(path.read_bytes())["ended"] for path in (root/"records").glob("*/record.json"))
        self.assertEqual(stamps, [
            "2026-12-10T16:00:00+00:00",
            "2026-12-11T15:59:00+00:00", "2026-12-11T16:00:00+00:00",
            "2026-12-12T15:59:00+00:00", "2026-12-12T16:00:00+00:00"])

    def test_repeated_reads_use_only_supported_view_state(self):
        def original(config, now):
            return now
        self.assertEqual(refresh(SimpleNamespace(collect=original), {}, 5)(), 5)

        def current(config, now, *, exports=None, briefs=None, recent=None):
            exports["turn"] = exports.get("turn", 0) + 1
            briefs["uses"] = briefs.get("uses", 0) + 1
            recent["count"] = recent.get("count", 0) + 1
            self.assertEqual(recent["count"], exports["turn"])
            return exports["turn"], briefs["uses"]

        api = SimpleNamespace(collect=current)
        view = refresh(api, {}, 5)
        self.assertEqual(view(), (1, 1))
        self.assertEqual(view(), (2, 2))
        self.assertEqual(refresh(api, {}, 5)(), (1, 1))

    def test_corrections_leave_the_source_verdict_and_keep_distinct_expected_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root/"records"/"t-a0"/"record.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(dict(verdict="delivered", recorded_utc="2026-01-01T00:00:00Z")))
            edits = corrections(root, 1)
            for expected in ([0, 1, 0], [1, 0, 0], [0, 1, 0]):
                self.assertEqual(next(edits), expected)
                saved = json.loads(path.read_bytes())
                self.assertEqual(saved["verdict"], "delivered")
                self.assertEqual(saved["decision"]["decision"], "delivered" if expected[0] else "not delivered")

    def test_rechecks_require_all_results_including_previous_shifts(self):
        data = dict(current=dict(delivered=5, failed=1, pending=0),
                    history=[dict(delivered=8, failed=0, pending=2)])
        value = data, {"previous": ["one", "two"]}
        self.assertEqual(shift_counts(value, 16), [13, 1, 2, 2])
        with self.assertRaises(AssertionError):
            shift_counts(value, 17)
