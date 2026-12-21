import json
import os
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import fleet_server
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
        self.assertEqual(result["state"],"idle")
        gap=self.scan(at+timedelta(seconds=180))[0]
        self.assertEqual(gap["state"],"unknown")
        self.assertIsNone(gap["current"]["operations"])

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
