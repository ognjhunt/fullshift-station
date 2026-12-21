import json
import os
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import fleet_server
from ai_usage import Usage
import monitor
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
