"""One production record reconciles independent decisions, scheduled hours and actual operating costs."""

import io
import json
import os
import shutil
import time
from datetime import datetime
from unittest.mock import patch
from zipfile import ZipFile

from station import (
    checkin,
    fullshift,
    intelligence,
    ledger,
    operations,
    performance,
    portable,
    retention,
    runs,
    server,
)
from station.files import Trouble, read_json, write_json
from .test_safe import Served

HOUR = 3600000


def iso(ms):
    return datetime.fromtimestamp(ms / 1000).astimezone().isoformat()


class Recorded(Served):
    def setUp(self):
        super().setUp()
        self.ready()
        self.s, self.home = self.station, self.station.home
        self.there = fullshift.link(self.s)
        self.scope = ledger.scope(self.s.facts)
        self.end = int(time.time()) * 1000 - 60000
        self.start = self.end - HOUR

    def attempt(self, answer="finished", at=None, mutate=None, send=True):
        run = self.run_once("work")
        end = at if at is not None else self.start + 10000

        def edit(one):
            # Replay this historical second with its own coverage, independent of the fixture starting today.
            one.update(started=iso(end - 1000), ended=iso(end), finished_at=iso(end), unwatched=[])
            if mutate:
                mutate(one)

        runs.edit(self.s, run, edit)
        self.fullshift.answer = answer
        if send:
            self.send()
        return runs.read(self.s, run)

    def shift(self, **fields):
        defaults = dict(scope=self.scope, start=self.start, end=self.end, kind="production")
        return self.do("records.shift", **(defaults | fields))

    def office(self, start=None, end=None):
        self.s.memory["local_shift"] = dict(start=start or self.start, link=self.there["id"])
        operations.observe(self.s, self.there, dict(monitoring=True, until=end or self.end))

    def read(self, **fields):
        return self.do("records.read", scope=self.scope, **fields)

    def grant(self, **fields):
        options = dict(
            reference="Private-agreement-id",
            until=int(time.time()) + 600,
            recordings=True,
            training=True,
            aggregate=False,
        )
        return operations.agreement(self.s, **(options | fields))

    def download(self, mode="records", **fields):
        with portable.bundle(self.s, dict(mode=mode, scope=self.scope, **fields)) as (file, length):
            payload = file.read()
            self.assertEqual(len(payload), length)
            with ZipFile(io.BytesIO(payload)) as archive:
                self.assertIsNone(archive.testzip())
                files = {name: archive.read(name) for name in archive.namelist()}
            self.assertGreater(length, 0)
        self.assertTrue(file.closed)
        return files


class Records(Recorded):
    def test_office_file_carries_only_the_closed_shift_and_unique_controller_evidence(self):
        self.grant()
        self.attempt(mutate=lambda row: row.update(timing=dict(source="robot", id="b" * 64)))
        self.shift(assistanceMinutes=0, downtimeMinutes=0, incident="Private-incident")
        report = self.read()
        row = report["shifts"][0]
        self.assertEqual(row["activeMs"], 1000, row.get("meterIssue"))
        self.assertEqual(row["configuration"], report["current"]["configuration"]["id"])
        receipt = self.do("records.shiftReceipt", scope=self.scope, shift=row["id"])["receipt"]
        self.assertEqual(receipt["version"], "fullshift.station-shift.v1")
        self.assertEqual(receipt["configuration"], row["configuration"])
        self.assertEqual(receipt["job"], report["stationJob"])
        self.assertEqual(receipt["start"], self.start)
        self.assertEqual(receipt["end"], self.end)
        self.assertEqual(receipt["assistanceMinutes"], 0)
        self.assertEqual(len(receipt["attempts"]), 1)
        self.assertEqual(receipt["attempts"][0]["signal"], "b" * 64)
        self.assertEqual(receipt["attempts"][0]["result"], "accepted")
        self.assertNotIn("Private-", json.dumps(receipt))
        self.assertNotIn("dev-above", json.dumps(receipt))
        self.assertNotIn(self.there["id"], json.dumps(receipt))
        self.assertEqual(json.loads(self.download()["office/" + row["id"] + ".json"]), receipt)
        with self.assertRaises(Trouble):
            self.do("records.shiftReceipt", scope=self.scope, shift="missing")
        with self.assertRaises(Trouble):
            self.do("records.shiftReceipt", scope="wrong", shift=row["id"])

    def test_only_reconciled_production_has_an_office_receipt(self):
        self.attempt()
        self.shift(assistanceMinutes=0, downtimeMinutes=0)
        row = self.read()["shifts"][0]
        self.assertIsNone(row["activeMs"])
        with self.assertRaises(Trouble):
            self.do("records.shiftReceipt", scope=self.scope, shift=row["id"])
        self.assertFalse(any(name.startswith("office/") for name in self.download()))

    def test_station_minutes_are_union_of_controller_time_less_overlapping_downtime(self):
        from station import usage
        self.assertEqual(usage.elapsed([(10, 20), (15, 30), (31, 50)], [(0, 13), (11, 18), (22, 34)]), 20)
        self.assertEqual(usage.elapsed([(0, 100), (0, 100)], []), 100)
        self.assertEqual(usage.elapsed([], [(10, 70)]), 0)
        with self.assertRaises(Trouble):
            usage.elapsed([(10, 0)], [])

    def test_plain_text_summary_keeps_absent_costs_and_test_runs_separate(self):
        empty = self.download()["Summary.txt"].decode()
        self.assertIn("Closed shifts", empty)
        self.assertNotIn("$0.00", empty)
        self.assertNotIn("FICTIONAL", empty)
        self.shift(otherUsd=0, otherBasis="actual", inferenceUsd="0.0004", inferenceBasis="estimated")
        self.attempt()
        summary = self.download()["Summary.txt"].decode()
        self.assertRegex(summary, r"Accepted units +1 +—")
        self.assertRegex(summary, r"Cost per accepted unit +\$0.0004 est\. +—")
        self.assertRegex(summary, r"Other costs +\$0.00 +—")
        self.assertNotIn("photos.json", summary)
        self.assertNotIn("Private-", summary)

    def test_goals_follow_requirements_and_do_not_change_any_office_grade(self):
        self.shift(otherUsd=4, otherBasis="actual", inferenceUsd="0.12", inferenceBasis="estimated")
        self.attempt()
        targets = self.read()["targets"]
        values = dict(
            scope=self.scope,
            job=targets["id"],
            revision=0,
            acceptedPerHour=2,
            costPerAcceptedUsd=5,
            interventionsPerHour=0,
            inferencePerHourUsd=None,
        )
        self.do("records.targets", **values)
        with self.assertRaises(Trouble):
            self.do("records.targets", **values)
        group = self.read()["comparison"][0]
        self.assertEqual(
            group["targets"],
            dict(acceptedPerHour="missed", costPerAcceptedUsd="estimated", interventionsPerHour="unknown"),
        )
        self.assertEqual(group["accepted"], 1)
        self.assertIsNone(group["conditions"])
        self.attempt("can't tell")
        self.assertEqual(self.read()["comparison"][0]["targets"]["acceptedPerHour"], "pending")
        self.do("job.save", id=self.s.facts["job"]["id"], proof="A different requirement")
        self.assertEqual(self.read()["targets"]["revision"], 0)
        self.assertEqual(self.read()["comparison"][0]["requirements"], targets["id"])

    def test_meter_actual_estimate_error_and_one_reconciliation(self):
        def request(result):
            return ledger.usage(
                self.home,
                "a" * 64,
                "e" * 64,
                "Provider",
                75,
                result,
                model="sort",
                version="v2",
                hardware="example",
                controller="controller-v3",
            )

        stamp = int(time.time() * 1000)
        self.shift(start=stamp - 30000, end=stamp + 30000, otherUsd="9.00", otherBasis="actual")
        request(lambda: intelligence.Prediction([], 25))
        request(lambda: intelligence.Prediction([]))
        row = self.read()["shifts"][0]
        self.assertEqual((row["calls"], row["meteredMicroUsd"], row["meteredBasis"]), (2, 100, "estimated"))
        self.assertTrue(row["mixed"])

        def refused():
            raise ValueError("service unavailable")

        with self.assertRaises(ValueError):
            request(refused)
        row = self.read()["shifts"][0]
        self.assertEqual((row["calls"], row["errors"]), (3, 1))
        self.assertIsNone(row["meteredMicroUsd"])
        self.shift(
            id=row["id"],
            revision=row["revision"],
            start=row["start"],
            end=row["end"],
            inferenceUsd="0.03",
            inferenceBasis="actual",
            otherUsd=9,
            otherBasis="actual",
        )
        row = self.read()["shifts"][0]
        self.assertEqual(row["inferenceSource"], "operator")
        self.assertEqual(row["totalMicroUsd"], 9030000)
        report, _ = performance.collect(self.s)
        self.assertEqual([call["basis"] for call in report["usage"]], ["actual", "estimated", None])
        self.assertNotIn("service unavailable", str(report))

    def test_no_automatic_credit_and_a_late_correction_across_archive(self):
        self.office()
        self.shift()
        one = self.attempt()
        self.attempt("not finished")
        self.attempt("can't tell")
        self.attempt("not a job")
        self.attempt(mutate=lambda r: r.update(timing={"source": "stopped"}))
        self.attempt(send=False)
        row = self.read()["shifts"][0]
        self.assertEqual(
            [row[k] for k in ("accepted", "failed", "unresolved", "excluded", "interrupted")], [1, 1, 2, 1, 1]
        )
        self.assertIsNone(row["costPerAcceptedUsd"])
        self.assertIsNone(row["interventions"])
        path = runs.folder(self.s, one["run"])
        other = self.home / "older" / path.name
        other.parent.mkdir(exist_ok=True)
        path.rename(other)
        runs.news(self.s, path.name)
        entry = dict(answer="not finished", because="The office corrected it.", number=one["sent"]["number"])
        checkin.apply_answers(self.s, self.there, [dict(entry, sequence=1, kept=["0" * 64])])
        self.assertEqual(self.read()["shifts"][0]["accepted"], 1)
        checkin.apply_answers(
            self.s, self.there, [dict(entry, sequence=2, kept=[p["sha256"] for p in one["photos"]])]
        )
        total = self.read()["totals"]["production"]
        self.assertEqual((total["accepted"], total["failed"], total["acceptedPerHour"]), (0, 2, 0))
        self.assertEqual(json.loads(self.download()["production.json"])["totals"]["production"], total)

    def test_gaps_are_matched_to_the_actual_attempt_and_the_start_selects_its_shift(self):
        self.shift()
        self.grant()
        start = self.end - 1000
        prior = dict(when="before", **{"from": iso(start - 5000), "to": iso(start)})
        one = self.attempt(at=self.end, mutate=lambda r: r.update(unwatched=[prior]))
        gap = {"from": iso(start), "to": iso(start + 500)}
        self.attempt(at=self.end, mutate=lambda r: r.update(unwatched=[gap]))
        data = self.read()
        self.assertEqual((data["shifts"][0]["accepted"], data["shifts"][0]["unresolved"]), (1, 1))
        self.assertEqual(sum(a["observationGap"] for a in data["attempts"]), 1)
        self.assertEqual(json.loads(self.download("training")["training.jsonl"])["run"], one["run"])

    def test_only_matched_receipts_count_and_assisted_finishes_are_distinct(self):
        self.shift()
        self.grant()
        take = self.fullshift.take
        alter = {}

        def respond(*args):
            status, response = take(*args)
            if isinstance(response, dict) and "kept" in response:
                response.update(alter)
            return status, response

        with patch.object(self.fullshift, "take", side_effect=respond):
            alter.update(helped=True)
            one = self.attempt()
            self.assertEqual(self.read()["attempts"][0]["outcome"], "assisted")
            with self.assertRaises(Trouble):
                self.download("training")
            alter.update(helped=False, number=999)
            self.attempt()
            alter.clear()
            alter["helped"] = "false"
            self.attempt()
            alter.clear()
            alter["kept"] = [p["sha256"] for p in one["photos"]] + ["b" * 64]
            self.attempt()
        totals = self.read()["totals"]["production"]
        self.assertEqual((totals["assisted"], totals["unresolved"], totals["accepted"]), (1, 3, 0))
        self.assertIsNone(totals["assistanceMinutes"])
        self.assertIsNone(totals["interventions"])
        row = dict(
            answer=one["answer"],
            because=one["because"],
            number=one["sent"]["number"],
            kept=[p["sha256"] for p in one["photos"]],
        )
        checkin.apply_answers(self.s, self.there, [dict(row, sequence=1, helped=False)])
        self.assertEqual(self.read()["totals"]["production"]["accepted"], 1)
        checkin.apply_answers(self.s, self.there, [dict(row, sequence=2, helped=True)])
        report = json.loads(self.download()["production.json"])
        self.assertEqual(report["totals"]["production"]["assisted"], 1)
        self.assertEqual(report["totals"]["production"]["accepted"], 0)

    def test_delayed_receipt_with_help_does_not_create_independent_output(self):
        self.shift()
        one = self.attempt("waiting")
        reply = dict(
            answer="finished",
            because="Finished with help.",
            helped=True,
            number=one["sent"]["number"],
            kept=[p["sha256"] for p in one["photos"]],
        )
        self.s.memory["ask_at"] = 0
        with patch.object(fullshift, "ask", return_value=(200, reply)):
            fullshift._ask_again(self.s, self.there)
        self.assertEqual(self.read()["totals"]["production"]["assisted"], 1)
        self.assertEqual(self.read()["totals"]["production"]["accepted"], 0)

    def test_partial_changed_expired_and_legacy_evidence(self):
        self.shift()
        good = self.attempt()
        runs.edit(self.s, good["run"], lambda one: one.update(v2_expired=iso(self.end)))
        incomplete = self.attempt(send=False)
        (runs.folder(self.s, incomplete["run"]) / "after-above.jpg").unlink()
        self.send()
        changed = self.attempt(send=False)
        (runs.folder(self.s, changed["run"]) / "after-side.jpg").write_bytes(b"\xff\xd8\xffchanged")
        self.send()
        wrong = self.attempt()
        runs.edit(self.s, wrong["run"], lambda one: one["photos"][0].update(sha256="f" * 64))
        past = self.attempt()
        runs.edit(self.s, past["run"], lambda one: one.pop("receipt"))
        self.attempt(mutate=lambda one: one.update(unseen=["side"]))
        row = self.read()["shifts"][0]
        self.assertEqual((row["accepted"], row["unresolved"]), (1, 5))

    def test_duplicate_or_unreadable_history_cannot_double_count(self):
        self.shift()
        one = self.attempt()
        source = runs.folder(self.s, one["run"])
        destination = self.home / "older" / source.name
        shutil.copytree(source, destination)
        broken = self.home / "older" / "20220101-010101"
        broken.mkdir()
        (broken / "run.json").write_bytes(b"{")
        (self.home / "older" / "20220101-010102").symlink_to(source, target_is_directory=True)
        report = self.read()
        self.assertEqual(report["warnings"], dict(duplicates=1, unreadable=2))
        self.assertEqual(report["shifts"][0]["accepted"], 1)
        write_json(destination / "run.json", dict(one, answer="not finished"))
        self.assertEqual(self.read()["shifts"][0]["unresolved"], 1)

    def test_weighted_hours_test_separation_unknown_cost_and_known_zero(self):
        self.office(self.start - 2 * HOUR, self.start)
        self.shift(start=self.start - 2 * HOUR, end=self.start)
        zero = self.read()["shifts"][0]
        self.assertEqual((zero["scheduledHours"], zero["accepted"], zero["acceptedPerHour"]), (2, 0, 0))
        self.assertIsNone(zero["costPerAcceptedUsd"])
        self.attempt()
        self.attempt()
        self.attempt(at=self.end + 1000)  # Begins at the next shift boundary.
        charges = dict(
            otherUsd="11.25",
            otherBasis="actual",
            inferenceUsd="0.75",
            inferenceBasis="estimated",
            assistanceMinutes=4,
            interventions=2,
            downtimeMinutes=30,
            rework=1,
        )
        first = self.shift(**charges)
        self.shift(start=self.end, end=self.end + 30000, kind="test")
        self.assertIsNone(self.read()["totals"]["production"]["costPerAcceptedUsd"])
        self.shift(
            id=zero["id"],
            revision=zero["revision"],
            start=zero["start"],
            end=zero["end"],
            otherUsd="4",
            otherBasis="actual",
            inferenceUsd=0,
            inferenceBasis="actual",
            interventions=0,
        )
        report = self.read(kind="production")
        self.assertEqual(report["attemptCount"], 2)
        self.assertEqual(self.read(kind="test")["attemptCount"], 1)
        total = report["totals"]["production"]
        self.assertEqual((total["accepted"], total["scheduledHours"], total["acceptedPerHour"]), (2, 3, 0.6667))
        self.assertEqual((total["costPerAcceptedUsd"], total["costBasis"]), (8, "estimated"))
        self.assertIsNone(total["downtimeMinutes"])
        self.assertEqual(total["interventionsPerHour"], 0.6667)
        self.assertEqual(self.read(shift=first["id"])["attemptCount"], 2)
        self.assertEqual({x["kind"] for x in report["comparison"]}, {"test", "production"})

    def test_unpaid_test_cannot_be_made_production(self):
        self.s.memory["setup_test"] = (self.there["id"], {"state": "testing"})
        self.attempt()
        self.shift()
        self.assertEqual(self.read()["totals"]["production"]["accepted"], 0)
        self.assertEqual(self.read(kind="unassigned")["attemptCount"], 1)
        self.s.memory["setup_test"] = ("another-link", {"state": "testing"})
        self.attempt()
        self.assertEqual(self.read()["totals"]["production"]["accepted"], 1)

    def test_monitoring_is_not_a_schedule_and_cannot_replace_details(self):
        operations.observe(self.s, self.there, dict(monitoring=True, until=self.end))
        self.assertEqual(self.read()["monitoring"], [])
        self.office(start=self.start + 30000)
        self.office(start=self.start + 30000)
        report = self.read()
        self.assertEqual(len(report["monitoring"]), 1)
        self.assertEqual(report["shifts"], [])
        self.assertIsNone(report["totals"]["production"]["acceptedPerHour"])
        saved = self.shift(incident="Jam in tray", otherUsd="0", otherBasis="actual")
        self.office(start=self.start + 30000, end=self.end + 10000)
        report = self.read()
        self.assertEqual(report["monitoring"][0]["shift"], saved["id"])
        self.assertEqual(report["monitoring"][0]["until"], self.end + 10000)
        updated = report["shifts"][0]
        self.assertEqual((updated["incident"], updated["otherMicroUsd"]), ("Jam in tray", 0))
        self.assertEqual(updated["scheduledHours"], 1)
        self.assertEqual(len(json.loads(self.download()["production.json"])["revisions"]), 1)

    def test_future_hours_and_void_keep_the_work_and_audit(self):
        future = self.shift(start=self.end + HOUR, end=self.end + 2 * HOUR)
        self.assertIsNone(self.read()["shifts"][0]["acceptedPerHour"])
        self.assertEqual(self.read()["totals"]["production"]["shifts"], 0)
        self.attempt()
        saved = self.shift()
        self.do("records.voidShift", scope=self.scope, **saved)
        with self.assertRaises(Trouble):
            self.do("records.voidShift", scope=self.scope, **saved)
        self.assertEqual(self.read()["unassigned"], 1)
        self.assertEqual(self.read()["shifts"][0]["id"], future["id"])
        self.assertTrue(json.loads(self.download()["production.json"])["revisions"][-1]["void"])
        self.shift()
        self.assertEqual(self.read()["totals"]["production"]["accepted"], 1)

    def test_limits_stale_writes_and_job_isolation(self):
        for bad in (
            dict(otherUsd=True),
            dict(otherUsd="0.0010001", otherBasis="actual"),
            dict(inferenceUsd=0),
            dict(downtimeMinutes=61),
            dict(rework=0.5),
            dict(interventions=True),
            dict(assistanceMinutes=float("nan")),
            dict(accepted=900),
            dict(end=self.start),
            dict(kind="practice"),
            dict(incident="bad\ntext"),
        ):
            with self.subTest(bad=bad), self.assertRaises(Trouble):
                self.shift(**bad)
        before = self.shift()
        self.shift(**before, maintenance="Changed finger pads")
        with self.assertRaises(Trouble):
            self.shift(**before)
        with self.assertRaises(Trouble):
            self.shift(start=self.start + 10)
        self.attempt()
        self.job("Inspect the box")
        with self.assertRaises(Trouble):
            self.read()
        with self.assertRaises(Trouble):
            self.download()
        self.assertEqual(self.do("records.read")["attemptCount"], 0)
        self.assertEqual(self.do("records.read")["shifts"], [])

    def test_operational_export_excludes_secrets_private_references_and_raw_media(self):
        self.grant()
        one = self.attempt()
        self.shift(incident="Lost grip", maintenance="Checked pads")
        path = runs.folder(self.s, one["run"]) / "run.json"
        record = read_json(path)
        config = record["production"]["configuration"]
        config["inventory"]["cameras"][0]["source"] = "Private-device-id"
        config["inventory"]["plan"]["password"] = "Private-password"
        config["job"]["secret"] = "Private-secret"
        config["intelligence"] = {
            "prompts": "Private-prompt",
            "key": "Private-api-key",
            "views": {"a": "unknown"},
        }
        record["unwatched"] = [{"from": iso(self.start), "to": iso(self.end), "name": "Private-person"}]
        write_json(path, record)
        files = self.download()
        self.assertTrue({"shifts.csv", "attempts.csv", "production.json", "inference.csv"} <= set(files))
        self.assertFalse(any(name.endswith(".jpg") for name in files))
        data = files["production.json"].decode()
        self.assertNotIn("Private-", data)
        self.assertNotIn(self.there["id"], data)
        self.assertNotIn("dev-above", data)
        self.assertIn("Lost grip", data)
        self.assertNotIn("production", self.fullshift.jobs[1])
        self.assertNotIn("receipt", self.fullshift.jobs[1])
        self.assertEqual(len(json.loads(data)["attempts"][0]["gaps"]), 1)

    def test_optional_exports_require_continuous_permission_and_complete_sets(self):
        self.attempt()
        with self.assertRaises(Trouble):
            self.download("recordings")
        self.grant(training=False)
        self.attempt()
        self.assertEqual(len(json.loads(self.download("recordings")["photos.json"])), 1)
        with self.assertRaises(Trouble):
            self.download("training")
        grant = self.grant()
        good = self.attempt()
        bad = self.attempt()
        self.attempt("can't tell")
        path = runs.folder(self.s, bad["run"]) / "after-side.jpg"
        path.write_bytes(b"\xff\xd8\xffchanged")
        files = self.download("training")
        self.assertEqual(json.loads(files["training.jsonl"])["run"], good["run"])
        self.assertIn(b"training.jsonl", files["Summary.txt"])
        self.assertIn(b"photos.json", files["Summary.txt"])
        self.assertEqual(len([p for p in files if p.endswith(".jpg")]), 4)
        self.assertFalse(any(bad["run"] in p for p in files))
        self.do("records.restrict", scope=self.scope, id=grant["id"])
        with self.assertRaises(Trouble):
            self.download("recordings")
        self.grant()
        with self.assertRaises(Trouble):
            self.download("recordings")
        self.assertEqual(len(json.loads(self.download()["production.json"])["attempts"]), 5)

    def test_optional_uses_can_be_withdrawn_independently_and_never_regranted_in_page(self):
        grant = self.grant(aggregate=True)
        one = self.attempt()
        identity = dict(scope=self.scope, id=grant["id"])
        for use in ("unknown", "until", None, ["training"]):
            with self.assertRaises(Trouble):
                self.do("records.restrict", use=use, **identity)
        self.do("records.restrict", use="training", **identity)
        self.assertTrue(self.read()["rights"]["aggregate"])
        with self.assertRaises(Trouble):
            self.download("training")
        self.do("records.restrict", use="aggregate", **identity)
        self.assertFalse(self.read()["rights"]["training"])
        self.assertEqual(json.loads(self.download("recordings")["photos.json"])[0]["run"], one["run"])
        with self.assertRaises(Trouble):
            self.do("records.restrict", use="training", **identity)
        self.do("records.restrict", use="recordings", **identity)
        with self.assertRaises(Trouble):
            self.download("recordings")
        self.grant()
        with self.assertRaises(Trouble):
            self.do("records.restrict", use="training", **identity)
        with self.assertRaises(Trouble):
            self.download("training")

    def test_links_expiry_and_revocation_during_download(self):
        grant = self.grant()
        one = self.attempt()
        path = runs.folder(self.s, one["run"]) / "after-above.jpg"
        outside = self.temp / "outside.jpg"
        path.rename(outside)
        path.symlink_to(outside)
        self.assertEqual(len(json.loads(self.download("recordings")["photos.json"])[0]["photos"]), 3)
        with self.assertRaises(Trouble):
            self.download("training")
        path.unlink()
        os.link(outside, path)
        with self.assertRaises(Trouble):
            self.download("training")
        runs.edit(self.s, one["run"], lambda r: r.update(v2_until=1))
        with self.assertRaises(Trouble):
            self.download("recordings")
        self.attempt()
        export = portable._media

        def revoke(*args):
            earliest = export(*args)
            self.do("records.restrict", scope=self.scope, id=grant["id"])
            return earliest

        with patch.object(portable, "_media", side_effect=revoke), self.assertRaises(Trouble):
            self.download("training")

    def test_held_database_never_grants_rights_or_blocks_camera_evidence(self):
        (self.home / "operations.sqlite3").write_bytes(b"not a database")
        one = self.attempt()
        self.assertTrue(one["kept"])
        self.assertTrue(one["production"]["incomplete"])
        self.assertIsNone(one["production"]["agreement"])
        with self.assertRaises(Trouble):
            self.download()

    def test_future_retention_only_shortens_the_policy(self):
        job = "FS-123456789ABC"
        with self.s.edit() as facts:
            facts.update(name=job, v2_retention=14)
        scope = ledger.scope(self.s.facts)
        with patch.dict(os.environ, FULLSHIFT_MANAGED_JOB=job):
            previous = retention.policy(self.s.facts)
            self.do("records.retention", scope=scope, days=4)
            latest = retention.policy(self.s.facts)
            self.assertAlmostEqual(previous["v2_until"] - latest["v2_until"], 10 * 86400, delta=2)
            for bad in (0, 5, 15, False):
                with self.assertRaises(Trouble):
                    self.do("records.retention", scope=scope, days=bad)

    def test_export_http_requires_the_page_key(self):
        self.shift()
        app, base = self.serve()
        port = int(base.rsplit(":", 1)[1])
        page = server.word(app.key, "page", app.run, port)
        file_key = server.word(app.key, "files", app.run, port)
        url = base + "/api/records.export"
        data = json.dumps({"mode": "records", "scope": self.scope}).encode()
        for headers in ({}, {"X_Station": file_key}, {"X_Station": app.key}):
            self.assertEqual(self.ask(url, data, **headers)[0], 401)
        self.assertNotEqual(self.ask(url, X_Station=page)[0], 200)
        status, archive = self.ask(url, data, X_Station=page)
        self.assertEqual(status, 200)
        with ZipFile(io.BytesIO(archive)) as bundle:
            self.assertIn("production.json", bundle.namelist())
