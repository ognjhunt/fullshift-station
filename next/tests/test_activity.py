"""Activity uses operator times without modifying a work decision, schedule or permission."""

from uuid import uuid4

from station.files import Trouble
from . import test_performance as fixtures


class Activity(fixtures.Recorded):
    def event(self, kind="help", at=10, amount=2, note="", **changes):
        data = dict(
            scope=self.scope, id=uuid4().hex, type=kind, at=self.start + at * 60000, amount=amount, note=note
        )
        return self.do("records.event", **(data | changes))

    def test_overlap_split_and_reconciliation(self):
        first = self.shift()
        self.shift(start=self.start - fixtures.HOUR, end=self.start)
        self.event("downtime", 15, 10)
        self.event("downtime", 20, 10)
        self.event("rework", 30, 3)
        self.event("help", 2, 5)
        self.event("help", 3, 2)
        self.event("maintenance", 30, None, "=TEST()")
        self.event("incident", -70, None, "Missing part")
        report = self.read()
        a, b = report["shifts"]
        self.assertEqual(a["downtimeMinutes"], 15)
        self.assertEqual((a["interventions"], a["assistanceMinutes"], a["rework"]), (1, 4, 3))
        self.assertEqual((b["interventions"], b["assistanceMinutes"]), (1, 3))
        self.assertEqual(report["activity"][-1]["shifts"], [])
        self.assertEqual(report["totals"]["production"]["assistanceMinutes"], 7)
        self.assertIn(b"'=TEST()", self.download()["activity.csv"])
        changed = self.shift(**first, downtimeMinutes=18)
        a = self.read()["shifts"][0]
        self.assertEqual((a["downtimeMinutes"], a["logged"]["downtimeMinutes"]), (18, 15))
        self.shift(**changed)
        self.assertEqual(self.read()["shifts"][0]["downtimeMinutes"], 15)

    def test_retries_and_void_are_auditable(self):
        self.shift()
        saved = self.event()
        self.assertEqual(self.event(id=saved["id"]), saved)
        with self.assertRaises(Trouble):
            self.event(id=saved["id"], amount=3)
        self.assertEqual(self.read()["shifts"][0]["interventions"], 1)
        correction = dict(scope=self.scope, id=saved["id"], revision=saved["revision"])
        self.do("records.void", **correction)
        with self.assertRaises(Trouble):
            self.do("records.void", **correction)
        with self.assertRaises(Trouble):
            self.event(id=saved["id"])
        self.assertIsNone(self.read()["shifts"][0]["interventions"])
        self.assertIn(b"True", self.download()["activity.csv"])

    def test_event_cannot_change_verdict_or_other_job(self):
        for options in [
            dict(scope="other"),
            dict(amount=0),
            dict(kind="rework", amount=1.1),
            dict(kind="incident", amount=None),
            dict(kind="accepted"),
            dict(accepted=1),
        ]:
            with self.subTest(options=options), self.assertRaises(Trouble):
                self.event(**options)
        self.assertEqual(self.read()["activity"], [])
