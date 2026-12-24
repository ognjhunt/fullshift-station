import contextlib
import io
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import fleet
import fleet_server
import incidents
from ai_usage import Usage
import monitor
import share
import startup
import test_fullshift

SETTINGS = dict(format="fullshift-setup-1", mode="operator", job="stack-all-cubes", hours="22:00-06:00")
NOW = datetime(2026, 1, 2, 3).astimezone()


class Monitoring(unittest.TestCase):
    setUp = test_fullshift.Station.setUp
    run_it = test_fullshift.Station.run_it
    finding = test_fullshift.Station.finding

    def source(self, attempts="", orders=None):
        (self.home/"attempts.csv").write_text("attempt,order,ended\n"+attempts)
        if orders is not None:
            (self.home/"orders.csv").write_text("day,order,status,attempt\n"+orders)

    def scan(self, now=NOW):
        return monitor.snapshot(self.home, SETTINGS, now)

    def usage(self, rows):
        (self.home/"ai.csv").write_text("attempt," + monitor.AI_FIELDS.replace(" ", ",") + "\n" + rows)

    def record(self, attempt, ended, answered="2026-01-02T01:00:00", verdict="delivered", **more):
        """A saved answer with a moment of its own: `fullshift record` can only write down the present one."""
        name = f"record-{attempt}"
        monitor.write(self.home/"records"/name/"record.json", dict(
            id=name, recorded_utc=self.at(answered).isoformat(), job={"id": SETTINGS["job"]}, kind="work", attempt=attempt,
            ended=ended, verdict=verdict, **{"facts": {}, **more}))

    def at(self, text):
        return datetime.fromisoformat(text).astimezone(timezone.utc)

    @patch("fleet.send")
    def test_ai_meter_mixed_providers_retries_and_privacy(self, send):
        self.source("a,A,2026-01-02T02:00:00\nb,A,2026-01-02T02:10:00\nc,B,2026-01-02T02:30:00\n",
                    "2026-01-01,A,accepted,b\n2026-01-01,B,accepted,c\n")
        rows = ("a,On device,Arm,2,0,0,40,0,7,0\n"
                "b,CloudCo,V2,1,1,0,110,0.0025,0,0\n"
                "c,CloudCo,V2,3,3,1,450,0.0125,0,8\n")
        self.usage(rows * 2 + "unknown,Vendor,Other,1,1,0,50,100,0,0\n")
        data, _ = self.scan()
        r = data["current"]
        self.assertEqual(r["ai"], dict(provider="Mixed", model="", tracked=3, calls=6, errors=1,
                         cloud_calls=4, cloud_attempts=2, elapsed_ms=600, micros=15000, human_s=7,
                         offline_s=8, unassisted=1))
        lines = " ".join(monitor.ai_lines(r))
        for text in ("$0.0075 per accepted", "50.0% unassisted", "100.0 ms", "2/3 attempts"):
            self.assertIn(text, lines)
        closed = self.scan(NOW + timedelta(hours=4))[0]
        self.assertEqual(r["ai"], closed["history"][0]["ai"])
        self.assertNotIn("ai", monitor.public(r))
        pair = dict(SETTINGS, token="secret", since=r["day"])
        monitor.upload(data, pair, {})
        monitor.upload(closed, pair, {})
        self.assertEqual(send.call_args_list[0].args[2]["current"]["ai"], r["ai"])
        self.assertEqual(send.call_args.args[2]["ai"], r["ai"])
        self.assertNotIn("sources", str(send.call_args_list))
        self.assertNotIn("CloudCo", str(send.call_args_list))
        send.reset_mock()
        monitor.submit(closed, pair, {})
        send.assert_not_called()  # An earlier attempt is still pending review.

    @patch("fleet.send")
    def test_fleet_resumes_after_outage_and_updates_only_changed_shifts(self, send):
        self.source("private,customer,2026-01-02T02:00:00\n","2026-01-01,customer,accepted,private\n")
        self.usage("private,Example,Arm,1,1,0,30,0.15,1,0\n")
        data = self.scan(NOW + timedelta(hours=4))[0]
        r = data["history"][0]
        pair = dict(SETTINGS, token="secret", since=r["day"])
        sent = {r["day"]: monitor.public(r)}  # Cache from an earlier Station version.
        r["ai"]["prompt"] = "private"
        send.side_effect = [None, OSError("offline")]
        with self.assertRaises(OSError):
            monitor.upload(data, pair, sent)
        self.assertNotIn("ai", sent[r["day"]])
        send.side_effect = None
        monitor.upload(data, pair, sent)
        self.assertEqual(sent[r["day"]]["ai"]["micros"], 150000)
        monitor.submit(data, pair, {})
        self.assertEqual(send.call_args.args[-1], "/submit")
        self.assertNotIn("ai", send.call_args.args[2])
        self.assertNotIn("private", str(send.call_args_list))
        self.assertNotIn("customer", str(send.call_args_list))
        send.reset_mock()
        monitor.upload(data, pair, json.loads(json.dumps(sent)))
        self.assertEqual(send.call_count, 1)  # Heartbeat only.
        r["ai"]["micros"] = 50000
        monitor.upload(data, pair, sent)
        self.assertEqual(send.call_args.args[2]["ai"]["micros"], 50000)
        send.reset_mock()
        monitor.upload(data, dict(pair, since="2026-01-02"), {})
        self.assertEqual(send.call_count, 1)

    def test_provider_wrapper_and_recorder(self):
        meter = Usage()
        with patch("ai_usage.perf_counter_ns", side_effect=[0, 10_000_000, 11_000_000, 31_000_000]):
            with meter.request("Lab", "Arm-v1", cloud=False):
                pass
            with self.assertRaises(TimeoutError), meter.request("Lab", "Arm-v1", cloud=True):
                raise TimeoutError("secret")
        run = dict(run="r", state="stopped", ended="2026-01-02T02:00:00", ai=meter.report())
        monitor.write(self.home/"runs"/"r"/"run.json", run)
        data, _ = self.scan()
        r = data["current"]
        self.assertEqual(r["ai"], dict(provider="Lab", model="Arm-v1", tracked=1, calls=2,
                         errors=1, cloud_calls=1, cloud_attempts=1, elapsed_ms=30, micros=None,
                         human_s=None, offline_s=None, unassisted=None))
        self.assertNotIn("secret", json.dumps(data))
        self.assertIn("Local + cloud", monitor.ai_lines(r)[0])
        self.assertNotIn("$", str(monitor.ai_lines(r)))
        self.usage("r,Lab,Arm-v1,2,1,1,30,1,0,0\n")
        self.assertTrue(self.scan()[0]["current"]["ai_error"])

    def test_unknown_partial_ai_and_zero_cost(self):
        self.source("r,A,2026-01-02T02:00:00\ns,B,2026-01-02T02:01:00\n")
        self.assertNotIn("ai", self.scan()[0]["current"])
        self.usage("r,Local,M,1,0,0,8,0,0,0\n")
        self.assertIn("1 of 2", monitor.ai_lines(self.scan()[0]["current"])[0])
        self.usage("r,Local,M,1,0,0,8,0,0,0\ns,Local,M,1,0,0,10,0,0,0\n")
        r = self.scan()[0]["current"]
        self.assertIn("$0 spent · — per accepted order", monitor.ai_lines(r)[1])
        self.assertEqual(monitor.ai_record(Usage().report(cost_usd=0.000001))["micros"], 1)

    @patch("fleet.send")
    def test_bad_usage_does_not_block_or_change_receipts(self, send):
        self.source("r,A,2026-01-02T02:00:00\n", "2026-01-01,A,accepted,r\n")
        for bad in ("-1", "NaN", "1.0000001", "inf", "2,token"):
            self.usage(f"r,Acme,Test,1,1,0,15,{bad},1,0\n")
            closed = self.scan(NOW + timedelta(hours=4))[0]
            self.assertTrue(closed["history"][0]["ai_error"])
        pair = dict(SETTINGS, token="secret", since="2026-01-01")
        monitor.submit(closed, pair, {})
        self.assertEqual(send.call_count, 1)
        self.assertNotIn("ai_error", send.call_args.args[2])
        self.assertEqual(send.call_args.args[2]["coverage"]["accepted"], 1)
        monitor.upload(closed, pair, {})
        self.assertTrue(send.call_args.args[2]["ai_error"])
        self.assertNotIn("ai", send.call_args.args[2])
        for change in (dict(provider="sk-secret"), dict(offline_s=-5), dict(calls=0, cloud_calls=1),
                       dict(errors=2), dict(token="bad"), dict(human_s=True)):
            with self.assertRaises(ValueError):
                monitor.ai_record({**Usage().report(), **change})

    def test_no_receipt_is_not_success(self):
        monitor.write(self.home/"runs"/"private"/"run.json",dict(run="private",state="finished",
                      ended="2026-01-02T02:30:00",result="DONE"))
        monitor.write(self.home/"runs"/"still"/"run.json",dict(run="still",state="running"))
        monitor.write(self.home/"runs"/"test"/"run.json",dict(run="test",kind="test",state="finished"))
        data, review = self.scan()
        r = data["current"]
        self.assertEqual((r["delivered"], r["pending"], r["coverage"]), (0,1,None))
        self.assertNotIn("private", json.dumps(data))
        self.assertIn("private",str(review))

    def test_retry_duplicate_missing_unlisted_orders_and_correction(self):
        attempts="a,A,2026-01-02T02:00:00\nb,A,2026-01-02T02:15:00\nc,C,2026-01-02T02:30:00\n"
        orders="2026-01-01,A,accepted,b\n2026-01-01,B,assigned,\n"
        self.source(attempts*2,orders*2)
        data,_ = self.scan()
        r=data["current"]
        self.assertEqual((r["delivered"],r["pending"]), (1,2))
        self.assertEqual(r["coverage"],dict(assigned=2,accepted=1,missing=1,rejected=0,unresolved=0,unexpected=1))
        self.source(attempts,orders.replace("accepted","rejected"))
        self.assertEqual(self.scan()[0]["current"]["failed"],1)
        self.source(attempts,orders+"2026-01-01,A,rejected,b\n")
        with self.assertRaisesRegex(ValueError,"Conflicting"):
            self.scan()

    def test_agent_receipt_conflict(self):
        self.source("run-7,A,2026-01-02T02:00:00\n","2026-01-01,A,rejected,run-7\n")
        self.assertEqual(self.run_it("record",said=self.finding(ended="2026-01-02T02:00:00")).returncode,0)
        data,review = self.scan()
        self.assertEqual(data["current"]["pending"],1)
        self.assertEqual(data["current"]["coverage"]["unresolved"],1)
        self.assertIn("disagree",str(review))

    def test_controller_edges_hold_and_silence(self):
        self.source()
        at = datetime(2026,1,1,22).astimezone()
        (self.home/"controller.csv").write_text(
            "at,state,down,assisted\n2026-01-01T22:00:00,running,0,0\n2026-01-01T22:00:30,fault,1,1\n"
            "2026-01-01T22:01:00,fault,1,1\n2026-01-01T22:01:30,idle,0,0\n")
        result=self.scan(at+timedelta(seconds=120))[0]
        self.assertEqual(result["current"]["operations"],dict(seconds=60,fault=1,intervention=1))
        self.assertEqual(result["current"]["controller_time"], dict(human_s=60, offline_s=None))
        self.assertEqual(result["state"],"idle")
        gap=self.scan(at+timedelta(seconds=180))[0]
        self.assertEqual(gap["state"],"unknown")
        self.assertIsNone(gap["current"]["operations"])
        self.assertNotIn("controller_time", gap["current"])

    def test_a_controller_with_a_gap_shows_its_part_here_and_sends_no_total(self):
        self.source()
        log = self.home/"controller.csv"
        head = "at,state,down,assisted\n"
        log.write_text(head + "2026-01-01T22:00:00,running,0,0\n2026-01-01T22:00:30,fault,1,1\n2026-01-01T22:01:00,running,0,0\n"
                       "2026-01-01T22:06:00,running,0,0\n")
        data, review = self.scan(self.at("2026-01-01T22:06:30"))
        report = data["current"]
        self.assertIsNone(report["operations"])
        self.assertNotIn("controller_time", report)
        line, = [one for one in review["2026-01-01"] if one.startswith("Controller")]
        for text in ("No reading for 5 min", "faults 1, down 30 s, assists 1, help 30 s"):
            self.assertIn(text, line)
        self.assertTrue(fleet_server.validate(monitor.fleet_report(report)))
        log.write_text(head + "2026-01-01T22:00:10,fault,1,1\n")                 # nobody saw it begin
        self.assertIn("No reading for", str(self.scan(self.at("2026-01-01T22:00:40"))[1]))
        log.write_text(head + "2026-01-01T22:00:00,fault,1,1\n")
        data, review = self.scan(self.at("2026-01-01T22:00:30"))
        self.assertIsNone(data["current"]["operations"])
        self.assertIn("already going on at the first reading", str(review))

    def test_a_unit_in_no_shift_is_named_and_stops_nothing(self):
        self.source("good,A,2026-01-02T02:00:00\nlate,B,2026-01-02T06:00:00\nahead,C,2026-01-02T09:00:00\nyesterday,D,2026-01-01T12:00:00\n"
                    "other,E,2026-01-02T01:00:00\n", "2026-01-01,A,accepted,good\n")
        self.record("undated", "unknown")
        self.record("other", "2025-12-31T23:00:00")
        data, review = self.scan(self.at("2026-01-02T08:00:00"))
        report, = data["history"]
        self.assertEqual((report["day"], report["delivered"], report["pending"]), ("2026-01-01", 1, 1))
        lines = "\n".join(review["2026-01-01"])
        for text in ("B / late \u00b7 Ended after the shift (02 Jan, 6:00 AM)", "C / ahead \u00b7 Dated in the future (02 Jan, 9:00 AM)",
                     "D / yesterday \u00b7 Ended after the shift (01 Jan, 12:00 PM)", "undated / undated \u00b7 Nobody wrote down when it ended",
                     "E / other \u00b7 Its check is from another shift"):
            self.assertIn(text, lines)
        self.assertEqual(len(data["_outside"]), 4)
        # The lines name orders: they stay on this computer, and out of the file that other programs read.
        for given in (monitor.public(report), monitor.fleet_report(report)):
            self.assertNotIn("late", json.dumps(given))
        monitor.write(self.home/"shift.json", data)
        self.assertFalse([key for key in json.loads((self.home/"shift.json").read_text()) if key.startswith("_")])
        self.assertIn("C / ahead \u00b7 Ended after the shift", str(self.scan(self.at("2026-01-02T09:30:00"))[0]["_outside"]))

    def test_attempts_may_say_when_they_began_and_on_which_setup(self):
        path = self.home/"attempts.csv"
        path.write_text("attempt,order,ended,started,setup\na,A,2026-01-02T02:00:00,2026-01-02T01:59:00,s1\nb,B,2026-01-02T02:10:00,,\n")
        self.assertEqual(self.scan()[0]["current"]["pending"], 2)
        path.write_text("started,attempt,order,ended\nnot a time,a,A,2026-01-02T02:00:00\n")
        self.assertEqual(self.scan()[0]["current"]["pending"], 1)
        for bad in ("attempt,order\na,A\n", "attempt,order,ended,speed\na,A,2026-01-02T02:00:00,9\n",
                    "attempt,order,ended,setup,setup\na,A,2026-01-02T02:00:00,s1,s1\n"):
            path.write_text(bad)
            with self.assertRaisesRegex(ValueError, "attempts.csv needs columns attempt, order, ended and may have started, setup"):
                self.scan()

    @patch("fleet.send")
    def test_a_unit_that_a_person_finished_is_not_sent_to_the_job_before_the_site_says_so(self, send):
        row = "one,A,2026-01-02T00:30:00\n"
        self.record("one", "2026-01-02T00:30:00", facts={"finished_by": "person"})
        self.source(row, "2026-01-01,A,assigned,\n")
        data, issues = self.scan(self.at("2026-01-02T07:00:00"))
        self.assertEqual([(r["delivered"], r["pending"]) for r in data["history"]], [(0, 1)])
        self.assertIn("A / one · A person finished it. The site decides whether it counts", issues["2026-01-01"])
        self.source(row, "2026-01-01,A,accepted,one\n")
        self.assertEqual([(r["delivered"], r["pending"]) for r in self.scan(self.at("2026-01-02T07:00:00"))[0]["history"]], [(1, 0)])

    @patch("fleet.send")
    def test_work_held_because_of_trouble_waits_and_is_the_same_work_the_watch_holds(self, send):
        import runpy
        import types
        import watch
        # From 01:00, its last good picture, until 03:00, when a person let work count again.
        name = incidents.open_incident(self.home, "camera_moved", self.at("2026-01-02T01:30:00"), "It moved.", last_good=self.at("2026-01-02T01:00:00").isoformat())
        for need in incidents.load(self.home, name)["needs"]:
            incidents.add(self.home, name, "check", self.at("2026-01-02T02:50:00"), who="person", by="sam", check=need, passed=True)
        incidents.add(self.home, name, "released", self.at("2026-01-02T03:00:00"), who="person", by="sam", person="sam", why="It is back.")
        units = {  # attempt: (ended, answered, what stands)
            "before": ("00:30:00", "00:31:00", "delivered"), "edge": ("01:00:00.900000", "01:01:00", "delivered"),
            "during": ("02:00:00", "02:01:00", "held"), "last": ("03:00:00.400000", "02:59:00", "held"), "again": ("02:10:00", "04:00:00", "delivered"),
            "decided": ("02:20:00", "02:21:00", "delivered"), "receipt": ("02:30:00", "02:31:00", "delivered"), "after": ("03:30:00", "03:31:00", "delivered"),
            "unanswered": ("02:40:00", None, "held"), "disputed": ("02:45:00", "02:46:00", "disputed"), "undated": ("02:50:00", "04:00:00", "held"),
            "slow-robot": ("01:10:00", "01:11:00", "held")}                     # its own log says 00:50, before the trouble
        self.source("".join(f"{key},{key},2026-01-02T{'00:50:00' if key == 'slow-robot' else ended}\n" for key, (ended, _, _) in units.items()),
                    "2026-01-01,receipt,accepted,receipt\n2026-01-01,disputed,rejected,disputed\n")
        for key, (ended, answered, _) in units.items():
            if answered:
                self.record(key, "unknown" if key == "undated" else f"2026-01-02T{ended}", f"2026-01-02T{answered}",
                            decision={"decision": "delivered"} if key == "decided" else None)
        held, now = {key for key, (_, _, stands) in units.items() if stands == "held"}, self.at("2026-01-02T07:00:00")
        attempts = {key: {"ended": self.at(f"2026-01-02T{ended}").isoformat()} for key, (ended, _, _) in units.items()}
        found = watch.units_since(self.home, self.at("2026-01-01T22:00:00"), now, watch.real(self.home), attempts)
        self.assertEqual({one["attempt"] for one in found if one["held"]}, held)
        self.assertEqual(len(found), len(units))
        data, review = self.scan(now)
        report, = data["history"]
        self.assertEqual((report["delivered"], report["failed"], report["pending"]), (6, 0, 6))
        self.assertIn("disputed / disputed \u00b7 Site and Station disagree", review["2026-01-01"])
        self.assertEqual({line.split(" / ")[1].split(" ")[0] for line in review["2026-01-01"] if "Held: " in line}, held)
        monitor.submit(data, dict(SETTINGS, token="secret", since="2026-01-01"), {})
        send.assert_not_called()                                                # nothing of this shift is sent for pay yet
        with patch.dict(os.environ, FULLSHIFT_HOME=str(self.home)), patch("sys.argv", ["fullshift", "count"]), contextlib.redirect_stdout(io.StringIO()):
            station = types.SimpleNamespace(**runpy.run_path(str(test_fullshift.HERE/"fullshift")))
        told, = fleet.reports(station, SETTINGS["job"], datetime(2026, 1, 1).date(), SETTINGS["hours"], now)
        self.assertEqual((told["delivered"], told["pending"]), (6, 4))          # "unanswered" and "undated" have no record that says when

    def finished(self, days):
        """Finished shifts, and what the watch knows of each."""
        facts = {"needed": None, "alone": 1, "by_person": 0, "held": 0, "help": None, "time": None, "back": None}
        self.source("".join(f"r{day},O{day},2026-01-0{day}T23:00:00\n" for day in days), "".join(f"2026-01-0{day},O{day},accepted,r{day}\n" for day in days))
        return patch("share.facts", side_effect=lambda root, start, end, now: facts if end <= now else None), facts

    @patch("fleet.send")
    def test_what_the_watch_knows_goes_only_to_the_team_that_was_told_so(self, send):
        kept, facts = self.finished([1])
        with kept:
            data = self.scan(self.at("2026-01-02T08:00:00"))[0]
        self.assertEqual(data["_watch"], {"2026-01-01": facts})
        old = dict(SETTINGS, token="secret", since="2026-01-01")
        before = monitor.fleet_report(data["history"][0])
        for pairing, sends in ((old, before), (dict(old, watch=False), before), (dict(old, watch=True), dict(before, watch=facts))):
            send.reset_mock()
            sent = {}
            monitor.upload(data, pairing, sent)
            monitor.upload(data, pairing, json.loads(json.dumps(sent)))
            self.assertEqual([call.args[2] for call in send.call_args_list if call.args[3] == "/shifts"], [sends])
            self.assertTrue(fleet_server.validate(sends))
        self.assertNotIn("watch", monitor.public(data["history"][0]))
        submitted = {}
        monitor.submit(data, old, submitted)
        data["_watch"]["2026-01-01"] = dict(facts, alone=0)                     # a new sheet does not change what was submitted
        monitor.submit(data, old, submitted)
        self.assertNotIn("watch", json.dumps(submitted))

    @patch("fleet.send")
    def test_one_refusal_never_holds_back_the_other_shifts(self, send):
        kept, facts = self.finished([1, 2, 3])
        with kept:
            data = self.scan(self.at("2026-01-04T08:00:00"))[0]
        pairing, sent = dict(SETTINGS, token="secret", since="2026-01-01", watch=True), {}

        def older(url, token, body, endpoint="/shifts"):                        # a website from before the watch
            if "watch" in body or body.get("state") or body.get("day") == "2026-01-02":
                raise fleet.Refused(400)
        send.side_effect = older
        with self.assertRaisesRegex(ValueError, "HTTP 400"):
            monitor.upload(data, pairing, sent)
        self.assertEqual(sorted(sent), ["2026-01-01", "2026-01-03"])
        self.assertNotIn("watch", json.dumps(sent))
        self.assertEqual(sum("watch" in call.args[2] for call in send.call_args_list), 1)       # it is asked once, not for every shift
        self.assertFalse(share.wanted(pairing, self.at("2026-01-05T07:00:00")))
        send.reset_mock(side_effect=True)
        monitor.upload(data, pairing, sent)
        self.assertEqual([call.args[2].get("day") for call in send.call_args_list], [None, "2026-01-02"])
        send.side_effect = [None, fleet.Refused(503)]
        with self.assertRaisesRegex(ValueError, "HTTP 503"):
            monitor.upload(data, pairing, {})
        self.assertEqual(send.call_count, 4)                                    # it takes nothing right now, so it is left alone

    def test_a_damaged_sheet_costs_only_its_own_numbers(self):
        self.source("a,A,2026-01-02T02:00:00\n")
        sheet = self.home/"shifts"/"2026-01-01-2200"/"sheet-1.json"
        sheet.parent.mkdir(parents=True)
        for damaged in ("{", "[]", '{"shift": 3}', '{"shift": "x", "until": "y"}'):
            sheet.write_text(damaged)
            data, review = self.scan(self.at("2026-01-02T08:00:00"))
            self.assertEqual((data["history"][0]["pending"], "_watch" in data), (1, False), damaged)

    def test_network_downtime_between_orders_is_not_inferred_or_double_counted(self):
        self.source("r,A,2026-01-01T22:01:20\n")
        self.usage("r,Example,V1,1,1,1,100,0,3,5\n")
        log = self.home/"controller.csv"
        log.write_text("at,state,down,assisted,network_down\n"
                       "2026-01-01T22:00:00,running,0,0,0\n"
                       "2026-01-01T22:00:20,idle,1,1,1\n"
                       "2026-01-01T22:00:50,idle,1,0,0\n"
                       "2026-01-01T22:01:10,running,0,0,0\n")
        now = datetime(2026,1,1,22,1,30).astimezone()
        r = self.scan(now)[0]["current"]
        self.assertEqual(r["operations"]["seconds"], 50)
        self.assertEqual(r["controller_time"], dict(human_s=30, offline_s=30))
        self.assertIn("Human help 30s · Connection downtime 30s", str(monitor.ai_lines(r)))
        self.assertNotIn("offline_s", str(monitor.public(r)))
        self.assertEqual(monitor.fleet_report(r)["controller_time"], r["controller_time"])
        log.write_text(log.read_text().replace("idle,1,1,1", "idle,0,1,1"))
        with self.assertRaisesRegex(ValueError, "controller.csv"):
            self.scan(now)

    @patch("fleet.send")
    def test_outage_restart_replay_and_first_report_only(self, send):
        self.source("private,customer,2026-01-02T02:00:00\n","2026-01-01,customer,accepted,private\n")
        data=self.scan(NOW+timedelta(hours=4))[0]
        pair=dict(SETTINGS,token="secret",since="2026-01-01")
        sent={}
        send.side_effect=OSError("offline")
        with self.assertRaises(OSError):
            monitor.submit(data,pair,sent)
        self.assertFalse(sent)
        send.side_effect=None
        monitor.submit(data,pair,sent)
        monitor.submit(data,pair,json.loads(json.dumps(sent)))
        self.assertEqual(send.call_count,2)
        self.assertEqual(send.call_args.args[-1],"/submit")
        self.assertNotIn("customer",str(send.call_args))
        self.assertTrue(fleet_server.validate(send.call_args.args[2]))
        data["history"][0]["pending"]=1
        with self.assertRaisesRegex(ValueError,"changed"):
            monitor.submit(data,pair,sent)
        monitor.submit(data,pair,{})
        self.assertEqual(send.call_count,2)

    def test_login_uses_user_directory_and_removes_only_own_entry(self):
        with patch.dict(os.environ, XDG_CONFIG_HOME=str(self.home)), patch("sys.executable", str(self.home/"python")):
            for platform in ("linux","darwin"):
                # Exercise Unix startup formatting using Unix separators on Windows too.
                if platform == "linux" and os.name == "nt":
                    with self.assertRaisesRegex(ValueError, "simpler path"):
                        startup.install(True, self.home, platform)
                    continue
                path=startup.install(True,self.home,platform)
                self.assertIn(b"--login",path.read_bytes())
                startup.install(False,self.home,platform)
                self.assertFalse(path.exists())

    def test_template_drops_secrets_paths_and_commands(self):
        self.assertEqual(monitor.setup(dict(SETTINGS,token="abc",root="/",login=True)),SETTINGS)
        with self.assertRaises(ValueError):
            monitor.setup(dict(SETTINGS,job="../secrets"))

    @unittest.skipUnless(os.environ.get("DISPLAY") and os.name=="posix","needs a desktop")
    def test_desktop_first_setup_and_reopen(self):
        import tkinter as tk
        import desktop
        now=datetime.now().astimezone()
        self.source("r,A,"+now.isoformat()+"\n",str(now.date())+",A,accepted,r\n")
        with patch.object(desktop,"PREFS",self.home/"settings.json"), patch.object(desktop,"REPORT",self.home/"shift.json"), patch.object(startup,"install"):
            for i in range(2):
                window=tk.Tk()
                window.withdraw()
                app=desktop.Monitor(window)
                if i==0:
                    app.folder.set(str(self.home))
                    app.start()
                window.after(800,window.quit)
                window.mainloop()
                self.assertIn("1 of 1 orders accepted",app.body.get("1.0","end"))
                self.assertFalse(app.error.get())
                self.assertNotIn("jobLink", app.config)
                self.assertTrue(desktop.REPORT.exists())
                window.destroy()
