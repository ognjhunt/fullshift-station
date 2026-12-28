import copy
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

import camera_checks as checks
import camera_demo as demo
import camera_watch as watch
import monitor

NOW = datetime(2026, 12, 24, 2, 14, tzinfo=timezone.utc)
CONFIG = dict(format="fullshift-setup-1", mode="operator", job="packing", hours="00:00-00:00")


class Watch(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.path, self.b = demo.fixture(self.root)
        self.seq = 0
        watch.enroll(self.root, self.path, NOW, "T-100")
        self.sample()
        self.sample("place")
        self.assertFalse(watch.unavailable(self.scan()))

    def at(self):
        return NOW + timedelta(seconds=self.seq)

    def sample(self, pose="pick", state="paused", change=None):
        self.seq += 1
        data = demo.sample(self.b, self.at(), pose, state)
        if change:
            change(data)
        demo.feed(self.root, data)
        return data

    def scan(self, action=None, incident=1):
        return watch.scan(self.root, "packing", self.at(), (action, "Report #12", incident) if action else None)

    def shifted(self):
        self.sample(change=lambda d: d["cameras"]["overhead"]["points"]["nw"].__setitem__(0, 68))
        return self.scan()

    def repair(self):
        self.shifted()
        for key in ("visit", "access", "fixed"):
            self.scan(key)

    @patch("fleet.send")
    def test_remote_projection_requires_separate_consent_and_matching_pair(self, send):
        state = self.shifted()
        pair = dict(CONFIG, token="upload-only", since=str(self.at().astimezone().date()))
        monitor.upload_camera(CONFIG, pair, state)
        send.assert_not_called()
        pair["cameraAlerts"] = True
        with self.assertRaises(ValueError):
            monitor.upload_camera(CONFIG, dict(pair, job="other"), state)
        monitor.upload_camera(CONFIG, pair, state, (1, 513))
        _, _, packet, route = send.call_args.args
        self.assertEqual(route, "/camera")
        self.assertEqual(packet["views"], ["overhead"])
        self.assertEqual(packet["step"], "visit")
        self.assertEqual(packet["confirmed"], 513)
        self.assertEqual(set(packet), {"at", "opened", "observed", "state", "step", "causes",
                                       "views", "attempt", "confirmed"})
        self.assertIsNone(watch.fleet_packet(state, (2, 8))["confirmed"])
        self.assertEqual(watch.fleet_packet(self.scan("visit"))["step"], "access")
        self.scan("access")
        self.scan("fixed")
        self.assertEqual(watch.fleet_packet(self.shifted())["attempt"], 1)

    def test_remote_resolution_requires_observed_running_and_review(self):
        self.repair()
        self.sample()
        self.sample("place")
        for step in ("safety", "test", "quality", "authorize"):
            self.scan(step)
        prev = watch.fleet_packet(self.scan())
        self.assertEqual(prev["step"], "running")
        self.sample(state="running")
        self.assertEqual(watch.fleet_packet(self.scan())["step"], "reconcile")
        current = watch.fleet_packet(self.scan("reconcile"))
        self.assertEqual(current["step"], "clear")
        self.assertEqual(prev["opened"], current["opened"])
        self.assertFalse(current["causes"])

    def test_shifted_then_restored_between_polls_is_latched(self):
        self.sample(change=lambda d: d["cameras"]["side"]["points"]["ne"].__setitem__(0, 250))
        self.sample()
        for _ in range(3):
            s = self.scan()
            self.assertEqual(watch.next_action(s), "visit")
            self.assertEqual(s["incident"]["causes"], ["alignment"])
        self.assertEqual(sum(e["event"] == "urgent" for e in watch.journal(self.root)), 1)
        self.assertNotIn("side", " ".join(watch.summary(s, False)))

    def test_physical_repair_requires_access_and_recalibration(self):
        self.shifted()
        for action in ("remote", "fixed", "access", "authorize"):
            with self.assertRaises(ValueError):
                self.scan(action)
        self.scan("visit")
        with self.assertRaises(ValueError):
            self.scan("fixed")
        with patch("camera_watch.identity", return_value="unauthorized"):
            with self.assertRaises(ValueError):
                self.scan("access")
        self.scan("access")
        self.scan("fixed")
        self.assertEqual(watch.next_action(self.scan()), "observe")
        def old(d):
            d["cameras"]["overhead"]["calibration"]["at"] = (NOW+timedelta(seconds=3)).isoformat()
        self.sample(change=old)
        self.sample("place", change=old)
        self.assertEqual(watch.next_action(self.scan()), "calibration")
        for action in ("calibration", "test", "safety", "authorize"):
            with self.assertRaises(ValueError):
                self.scan(action)
        self.sample()
        s = self.scan()
        self.assertEqual(watch.next_action(s), "safety")
        self.assertIn("calibration", s["incident"]["checks"])
        self.sample(change=old)
        self.assertEqual(self.scan()["incident"]["checks"], {})

    def test_release_only_after_authorization_then_equipment_then_review(self):
        self.repair()
        self.sample()
        self.sample("place")
        self.scan("safety")
        self.scan("test")
        self.scan("quality")
        with self.assertRaises(ValueError):
            self.scan("authorize", 9)
        with patch("camera_watch.identity", return_value="stranger"):
            with self.assertRaises(ValueError):
                self.scan("authorize")
        self.sample(state="running")
        with self.assertRaises(ValueError):
            self.scan("authorize")
        self.sample()
        self.assertEqual(watch.next_action(self.scan("authorize")), "running")
        self.sample(state="running")
        s = self.scan()
        self.assertEqual(watch.next_action(s), "reconcile")
        self.assertTrue(watch.blocks(s, NOW, self.at()))
        self.assertFalse(watch.blocks(self.scan("reconcile"), NOW, self.at()))
        auth, = [x for x in watch.journal(self.root) if x["event"] == "authorize"]
        self.assertEqual(auth["evidence"]["reference"], "Report #12")
        self.assertEqual(auth["actor"], watch.identity())

    def test_repeat_fault_invalidates_previous_steps(self):
        self.repair()
        self.sample()
        self.sample("place")
        self.scan("safety")
        self.shifted()
        s = self.scan()
        self.assertEqual(watch.next_action(s), "visit")
        self.assertFalse(s["incident"]["checks"])
        with self.assertRaises(ValueError):
            self.scan("test")

    def test_remote_obstruction(self):
        self.sample(change=lambda d: d["cameras"]["side"].update(obstructed=True))
        self.assertEqual(watch.next_action(self.scan()), "assess")
        self.scan("remote")
        self.scan("fixed")
        self.sample()
        self.sample("place")
        self.assertEqual(watch.next_action(self.scan()), "visibility")

    def test_wrist_can_move_then_must_revisit_each_pose(self):
        for i in range(30):
            self.sample("moving", "running")
        self.assertFalse(watch.unavailable(self.scan()))
        self.sample("moving","running")
        self.sample("moving","running")
        self.assertIn("overdue", str(self.scan()["errors"]))

    def test_camera_health_fault_matrix(self):
        fields = [
            ("connection", dict(connected=False)), ("connection", dict(frozen=True)),
            ("connection", dict(latency_ms=600)), ("connection", dict(captured=NOW.isoformat())),
            ("alignment", dict(mount=[2,0,0,0,0,0])), ("alignment", dict(mount=[0,0,0,3,0,0])),
            ("replacement", dict(device="new")), ("calibration", dict(size=[800,600])),
            ("obstruction", dict(coverage=0.6)), ("obstruction", dict(points={})),
            ("obstruction", dict(sharpness=0)), ("obstruction", dict(light=10)),
            ("calibration", dict(calibration=dict(id="v3", at=NOW.isoformat(), valid=True, error_px=3))),
        ]
        for cause, change in fields:
            with self.subTest(change=change):
                sample = demo.sample(self.b, self.at())
                sample["cameras"]["side"].update(change)
                self.assertIn(cause, checks.inspect(self.b, sample, {}, -1)[0])

    def test_no_escort_until_morning(self):
        self.shifted()
        self.scan("visit")
        start = self.seq
        for j in range(600):  # five hours of paused telemetry, no pose visits
            self.seq += 29
            self.sample("moving", change=lambda d:d["cameras"]["overhead"]["points"]["nw"].__setitem__(0,68))
        s = self.scan()
        self.assertEqual(watch.next_action(s), "access")
        self.assertEqual(s["incident"]["causes"], ["alignment"])
        self.assertEqual(self.seq - start, 5*3600)
        self.scan("access")
        self.scan("fixed")
        self.sample("moving")
        self.sample("pick", "testing")
        self.assertEqual(watch.next_action(self.scan()), "observe")
        self.sample("place", "testing")
        self.assertEqual(watch.next_action(self.scan()), "safety")
        for step in ("safety", "test", "quality"):
            self.scan(step)
        self.sample("pick", "paused")
        self.scan("authorize")
        self.sample("pick", "running")
        self.assertEqual(watch.next_action(self.scan()), "reconcile")

    def test_stale_feed_or_corrupt_input_fails_closed(self):
        self.seq += 50
        self.assertIn("connection", self.scan()["errors"])
        (self.root / watch.FEED / "broken.json").write_text("[]")
        with self.assertRaises(ValueError):
            self.scan("authorize")
        self.sample()
        self.assertIn("continuity", watch.plan(self.scan()["incident"]))

    def test_no_fake_pause_and_no_duplicate(self):
        data = self.sample(state="running", change=lambda d: d.update(collision=True))
        s = self.scan()
        self.assertNotIn("reports a pause", " ".join(watch.summary(s, False)))
        self.assertIn("inspection", watch.plan(s["incident"]))
        monitor.write(self.root / watch.FEED / "replay.json", data)
        self.assertIn("connection", self.scan()["errors"])

    def test_pinned_revision_and_missing_database(self):
        with self.assertRaises(ValueError):
            watch.enroll(self.root, self.path, self.at(), "Replace")
        with self.assertRaises(ValueError):
            watch.enroll(self.root, self.path, self.at(), "Replace", True)
        self.shifted()
        self.b["setup"]["geometry"] = "New layout"
        monitor.write(self.path, self.b)
        watch.enroll(self.root, self.path, self.at(), "Recommission", True)
        s = self.scan()
        self.assertIn("assessment", watch.plan(s["incident"]))
        self.assertEqual(s["revision"], 2)
        with watch.session(self.root) as (db, _):
            self.assertEqual(db.execute("SELECT COUNT(*) FROM baselines").fetchone()[0], 2)
        (self.root/watch.DATABASE).rename(self.root/"moved")
        with self.assertRaises(ValueError):
            self.scan()

    def test_configuration_change_and_throughput(self):
        self.sample(change=lambda d: d.update(orders_per_hour=42))
        s = self.scan()
        self.assertTrue(s["warning"])
        self.assertFalse(s["incident"])
        self.sample(change=lambda d: d["setup"].update(policy="new", geometry="new", gripper="new"))
        plan = watch.plan(self.scan()["incident"])
        self.assertTrue({"pilot","assessment","regression","acceptance","inspection"}.issubset(plan))

    def test_incomplete_samples_and_clock(self):
        self.sample(change=lambda d: d["cameras"].pop("wrist"))
        self.assertIn("connection", self.scan()["errors"])
        with self.assertRaises(ValueError):
            watch.scan(self.root, "packing", NOW)
        with self.assertRaises(ValueError):
            watch.scan(self.root, "other", self.at())
        self.sample(change=lambda d: d["cameras"]["side"].update(light=True))
        self.assertIn("connection", self.scan()["errors"])

    @patch("fleet.send")
    def test_reports_and_uploads_hold_until_review(self, send):
        (self.root / "attempts.csv").write_text("attempt,order,ended\nr,order,"+self.at().isoformat()+"\n")
        day = self.at().astimezone().date().isoformat()
        (self.root / "orders.csv").write_text(f"day,order,status,attempt\n{day},order,accepted,r\n")
        self.shifted()
        data, _ = monitor.snapshot(self.root, CONFIG, self.at())
        self.assertTrue(data["current"]["camera_review"])
        self.assertEqual(data["_camera_count"], (1, 1))
        self.assertFalse(data["current"]["operations"])
        self.assertEqual(data["current"]["coverage"]["accepted"], 1)
        pairing = dict(CONFIG, token="secret", since=day)
        monitor.upload(data, pairing, {})
        self.assertIsNone(send.call_args.args[2]["current"])
        data, _ = monitor.snapshot(self.root, CONFIG, self.at()+timedelta(days=1))
        send.reset_mock()
        monitor.submit(data, pairing, {})
        send.assert_not_called()
        self.assertNotIn("camera_review", monitor.public(data["history"][0]))

    def test_failed_test_and_late_approval(self):
        self.repair()
        self.sample()
        self.sample("place")
        self.scan("safety")
        self.assertEqual(watch.next_action(self.scan("failed")), "visit")
        with self.assertRaises(ValueError):
            self.scan("authorize")
        self.assertTrue(any(row["event"] == "failed" and row["evidence"]["step"] == "test"
                            for row in watch.journal(self.root)))

    def test_frozen_digest_even_with_new_id(self):
        for _ in range(12):
            self.sample(state="running", change=lambda d: d["cameras"]["overhead"].update(digest="same"))
        self.assertIn("Identical", str(self.scan()["errors"]))

    @unittest.skipUnless(os.environ.get("DISPLAY") and os.name == "posix", "needs desktop")
    def test_panel_site_and_operator(self):
        import tkinter as tk
        from types import SimpleNamespace
        from camera_panel import Panel
        self.shifted()
        for mode in ("operator", "site"):
            window = tk.Tk()
            window.withdraw()
            try:
                app = SimpleNamespace(window=window, config=dict(CONFIG, mode=mode, root=str(self.root)))
                with patch("camera_panel.datetime", wraps=datetime) as clock:
                    clock.now.return_value = self.at()
                    panel = Panel(app)
                    window.update()
                    self.assertIn("pause", panel.head.cget("text"), panel.body.get("1.0","end"))
                    self.assertEqual("overhead" in panel.body.get("1.0","end"), mode == "operator")
                    panel.close()
            finally:
                window.destroy()


    def test_first_sample_and_fresh_views_gate_count(self):
        self.shifted()
        s = self.scan()
        self.assertEqual(s["holds"][0]["start"], (NOW+timedelta(seconds=2)).timestamp())
        self.assertTrue(watch.blocks(s, NOW, self.at()))
        self.assertFalse(watch.blocks(s, NOW-timedelta(days=1), NOW))

    def test_relay_and_journal_separate_private_fields(self):
        self.shifted()
        packet = monitor.read(self.root/".camera-alert.json")
        self.assertTrue(packet["active"])
        self.assertEqual(packet["next"],"visit")
        self.assertEqual(packet["causes"],["alignment"])
        self.assertFalse({"station","orders","actor","cameras","path","setup"} & packet.keys())
        self.assertNotIn("overhead",json.dumps(packet))
        fault, = [e for e in watch.journal(self.root) if e["event"] == "fault"]
        self.assertIn("overhead",fault["evidence"]["evidence"]["cameras"])

    def test_ui_and_legacy_cli_hold_review(self):
        import runpy
        from types import SimpleNamespace
        import fleet
        self.shifted()
        (self.root/"records").mkdir()
        module = runpy.run_path(str(Path(__file__).with_name("fullshift")), init_globals={"STATION_DATA_ROOT":self.root})
        station = SimpleNamespace(**module)
        # A previously completed setup must not continue to say "Ready for work".
        with patch.dict(station.steps.__globals__, now=self.at):
            steps = station.steps({"job":{"id":"packing"}, "ready":True})
            self.assertEqual(steps["set up"], "camera review required")
        with patch.object(station,"jobs",return_value={"packing":{}}):
            self.assertEqual(list(fleet.reports(station,"packing",self.at().astimezone().date(),
                                              "00:00-00:00",self.at(),True)), [])

    def test_reconcile_exact_incident_when_two_are_outstanding(self):
        self.repair()
        self.sample()
        self.sample("place")
        for step in ("safety","test","quality","authorize"):
            self.scan(step)
        self.sample(state="running")
        self.scan()
        self.sample(change=lambda d: d["cameras"]["wrist"].update(obstructed=True))
        for step in ("remote","fixed"):
            self.scan(step,2)
        self.sample()
        self.sample("place")
        for step in ("visibility","safety","test","quality","authorize"):
            self.scan(step,2)
        self.sample(state="running")
        self.assertEqual(watch.target(self.scan()), 1)
        with self.assertRaises(ValueError):
            self.scan("reconcile", 2)
        self.assertEqual(watch.target(self.scan("reconcile")), 2)
        self.assertFalse(watch.blocks(self.scan("reconcile",2),NOW,self.at()))

    def test_unknown_initial_camera_and_incomplete_baselines(self):
        for key, value in [("max_gap_s",0), ("technicians",[]), ("orders_per_hour",[2,1])]:
            with self.assertRaises(ValueError):
                checks.validate(dict(self.b, **{key:value}))
        copy_b = copy.deepcopy(self.b)
        copy_b["cameras"]["side"]["views"]["fixed"]["points"] = {str(i):[i,i] for i in range(5)}
        with self.assertRaises(ValueError):
            checks.validate(copy_b)

    def test_launch_before_first_fix_waits_for_wrist_pose(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            path, b = demo.fixture(d)
            watch.enroll(d,path,NOW,"Site record")
            demo.feed(d,demo.sample(b,self.at(),"moving"))
            s = watch.scan(d,"packing",self.at())
            self.assertTrue(watch.blocks(s,NOW,self.at()))
            self.assertTrue(watch.unavailable(s))
            self.assertFalse(s["incident"])
            self.assertIn("wrist / pick",s["pending"])


class Images(unittest.TestCase):
    def test_optional_adapter_writes_measured_frames(self):
        try:
            import cv2
        except ImportError:
            self.skipTest("Optional OpenCV adapter")
        import camera_frames
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            path, b = demo.fixture(d)
            watch.enroll(d,path,NOW,"Test only")
            meta = demo.sample(b,NOW)
            files = {name:d / "camera-private" / next(iter(c["views"].values()))["reference"]
                     for name,c in b["cameras"].items()}
            dest = camera_frames.export(meta, files, d/watch.FEED)
            self.assertTrue(dest.exists())
            self.assertNotIn(str(d), dest.read_text())
            # Fixture squares are not coded markers. Its missing points must override claimed ones.
            self.assertIn("obstruction",watch.scan(d,"packing",NOW)["errors"])

    def test_interrupted_export_leaves_no_partial_observations(self):
        import camera_frames
        import sys
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, cv2=object()):
            root = Path(tmp)
            with patch.object(os, "replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
                camera_frames.export({"cameras": {}}, {}, root)
            self.assertEqual(list(root.iterdir()), [])
            with self.assertRaises(ValueError):
                camera_frames.export({"cameras": {}, "invalid": float("nan")}, {}, root)
            self.assertEqual(list(root.iterdir()), [])

    def test_measured_shift_and_obstruction(self):
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest("Optional OpenCV adapter")
        import camera_frames
        dic = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
        target = cv2.aruco.generateImageMarker(dic, 7, 64)
        def frame(dx):
            gray = np.full((240,320), 231, dtype=np.uint8)
            if dx is not None:
                gray[70:134,90+dx:154+dx] = target
            return camera_frames.measure(gray)
        with tempfile.TemporaryDirectory() as tmp:
            _, b = demo.fixture(Path(tmp))
        ref = b["cameras"]["overhead"]
        ref["views"]["fixed"]["points"] = frame(0)["points"]
        ref["views"]["fixed"]["light"] = frame(0)["light"]
        self.assertEqual(len(ref["views"]["fixed"]["points"]), 4)
        for dx, why in [(0,None),(4,None),(5,"alignment"),(12,"alignment"),(None,"obstruction")]:
            obs = demo.sample(b,NOW)["cameras"]["overhead"]
            obs.update(frame(dx))
            errors = checks.camera(ref, obs, NOW.timestamp(), {}, -1)
            if why:
                self.assertIn(why,errors)
            else:
                self.assertEqual(errors,{})
