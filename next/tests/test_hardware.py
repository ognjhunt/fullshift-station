import base64
import importlib.util
import os
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import patch, Mock
from unittest import skipUnless

from .bench import Bench
from station import hardware, vendor_report
from station.facts import Station
from station.files import read_json, Trouble, write_json


class Hardware(Bench):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, FULLSHIFT_MANAGED_JOB="FS-AAAAAAAAAAAA")
        env.start()
        self.addCleanup(env.stop)
        self.kit = dict(id="HW-123456ABCDEF", name="Bench", views=["above", "side"], driver="nexarm")
        hardware.assign(self.station, self.kit)

    @skipUnless(importlib.util.find_spec("cv2"), "OpenCV required")
    def test_nexarm_tip_spacing_is_optional_and_ambiguous_pairs_are_ignored(self):
        import numpy as np
        from station.alignment import nexarm_jaws
        example = np.full((1080, 1920), 155, dtype=np.uint8)
        self.assertIsNone(nexarm_jaws(example))
        example[144:173, 1342:1440] = 20
        self.assertIsNone(nexarm_jaws(example))
        example[247:276, 1344:1440] = 20
        self.assertEqual(nexarm_jaws(example)["gap"], 74)
        self.assertEqual(nexarm_jaws(np.roll(example, 200, axis=0))["gap"], 74)
        self.assertIsNone(nexarm_jaws(example[:, :1440]))
        example[344:373, 1342:1440] = 20
        example[447:476, 1344:1440] = 20
        self.assertIsNone(nexarm_jaws(example))

    def test_profile_is_data_only(self):
        other = dict(self.kit, driver="http://example.com")
        hardware.assign(self.station, other)
        with patch.object(hardware, "local") as get:
            self.assertIsNone(hardware.report(self.station))
            get.assert_not_called()
        hardware.assign(self.station, self.kit)
        with self.assertRaises(Trouble):
            self.cameras("above")

    def test_four_view_profile_and_distinct_devices(self):
        kit = dict(self.kit, driver="i2rt", views=["above", "side", "robot", "wrist2"],
                   models={"above": "Overhead 1080p", "wrist2": "USB camera"})
        hardware.assign(self.station, kit)
        self.assertEqual(hardware.state(self.station)["models"], kit["models"])
        self.assertEqual(hardware.state(self.station)["missing"], kit["views"])
        with self.assertRaises(Trouble):
            self.do("camera.use", cameras=[dict(role=r, device="same") for r in kit["views"]])
        self.cameras(*kit["views"])
        self.assertEqual(self.station.facts["parts"]["camera:wrist2"]["mount"], "moving")
        self.assertNotIn("models", hardware.report(self.station))
        for invalid in ({"front": "unused"}, {"above": 42}, {"side": "x"*81}):
            hardware.assign(self.station, dict(kit, models=invalid))
            self.assertIsNone(hardware.state(self.station))

    def bench_status(self, minutes=0):
        began = datetime.now(timezone.utc) - timedelta(minutes=minutes)
        return {"arm": {"connected": True, "feedback_age_s": .2,
                        "pose": dict(x=200, y=0, z=200, pitch=0, roll=0, claw=-49)},
                "idle_key": "secret", "trial": None,
                "station_check": dict(phase="verified", reserved=True, key="private", frame=21,
                                      sample=began.strftime("%Y%m%dT%H%M%S.%fZ-fullshift"),
                                      offset=dict(z=4, pitch=1.2))}

    def test_nexarm_reports_only_health(self):
        row = self.bench_status()
        with patch.object(hardware, "local", return_value=row) as get:
            report = hardware.report(self.station)
            get.assert_called_once_with(8737, "/api/status")
            self.assertEqual(report, dict(id=self.kit["id"], alignment="scene", arm="online", aligned=[], missing=["above","side"], verified=True))
            self.assertEqual(hardware.state(self.station)["bench"], {"stage": "verified"})
            row["arm"]["motion_fault"] = "shoulder"
            self.assertEqual(hardware.report(self.station)["arm"], "fault")
            del row["arm"]["motion_fault"]
            row["arm"]["feedback_age_s"] = 20
            self.assertEqual(hardware.report(self.station)["arm"], "offline")
            self.assertEqual(hardware.state(self.station)["bench"], {})
        self.assertEqual(Station(self.station.home).memory["kit"], dict(self.kit, alignment="scene"))

    def test_autonomous_approach_only_previews_from_status(self):
        hardware.assign(self.station, dict(self.kit, views=["above","side","robot"]))
        row = self.bench_status()
        row["arm"]["pose"].update(x=188, y=-1, z=190, pitch=-3.7)
        row["station_check"] = dict(phase="failed", frame=1, note="Stopped. Need a raised, level arm near X 200")
        with patch.object(hardware, "local", return_value=row) as get:
            for _ in range(2):
                report = hardware.report(self.station)
                self.assertFalse(report["verified"])
                self.assertNotIn("approach", report)
                self.assertNotIn("change", report)
                info = hardware.state(self.station)["bench"]
                self.assertEqual(info["approach"], {"state":"planned", "change":{"x":12,"z":10,"pitch":3.7}})
            self.assertEqual(get.call_count, 2)
            self.assertTrue(all(a.args == (8737,"/api/status") for a in get.call_args_list))

    def test_nexarm_position_is_separate_from_controller_fault(self):
        row = self.bench_status()
        row["arm"]["pose"].update(x=188, y=-1, z=190, pitch=-3.6)
        check = row["station_check"]
        check.update(phase="failed", frame=1, note="Stopped. Need a raised, level arm near X 200...")
        with patch.object(hardware, "local", return_value=row):
            status = hardware.report(self.station)
            self.assertEqual((status["arm"], status["verified"]), ("check", False))
            self.assertNotIn("bench", status)
            info = hardware.state(self.station)["bench"]
            self.assertEqual([e["axis"] for e in info["outside"]], ["x", "z", "pitch"])
            with self.assertRaises(Trouble):
                self.do("hardware.verify", id=self.kit["id"], confirmed=True)
            check.update(note="Lost camera")
            self.assertEqual(hardware.report(self.station)["arm"], "fault")
            check.update(phase="idle")
            self.assertEqual(hardware.report(self.station)["arm"], "check")
            row["arm"]["motion_fault"] = "check failed"
            self.assertEqual(hardware.report(self.station)["arm"], "fault")

    def test_return_to_start_requires_fresh_camera_comparison_once(self):
        row = self.bench_status()
        row["station_check"] = {"phase": "idle"}
        row["arm"]["pose"]["x"] = 188
        with patch.object(hardware, "local", return_value=row):
            hardware.poll(self.station)
            old = hardware.positions(self.station)
            old["checked"].update(above=True, robot=False)
            hardware.poll(self.station)
            self.assertIs(hardware.positions(self.station), old)
            row["arm"]["connected"] = False
            hardware.poll(self.station)
            row["arm"]["connected"] = True
            row["arm"]["pose"]["x"] = 200
            hardware.poll(self.station)
            fresh = hardware.positions(self.station)
            self.assertIsNot(fresh, old)
            self.assertEqual(fresh["checked"], {})
            hardware.poll(self.station)
            self.assertIs(hardware.positions(self.station), fresh)
            self.assertFalse(hardware.state(self.station)["verified"])

    def test_nexarm_no_checkbox_or_incomplete_evidence_can_qualify(self):
        for change in (dict(phase="idle"), dict(phase="ready"), dict(phase="review", next="1/20 · Lift"),
                       dict(frame=20), dict(sample="old"), dict(reserved=False), dict(offset={"z":9, "pitch":0})):
            row = self.bench_status()
            row["station_check"].update(change)
            with self.subTest(change=change), patch.object(hardware, "local", return_value=row):
                self.assertFalse(hardware.report(self.station)["verified"])
        for row in (self.bench_status(16), {"arm":self.bench_status()["arm"]}, {"arm":None}):
            with patch.object(hardware, "local", return_value=row):
                self.assertFalse(hardware.report(self.station)["verified"])

    def test_nexarm_run_cannot_authorize_another_trial(self):
        row = self.bench_status()
        row["station_check"]["phase"] = "enabled"
        with patch.object(hardware, "local", return_value=row):
            self.assertTrue(hardware.report(self.station)["verified"])
            self.station.memory["shift_end"] = time.time()+90
            row.update(station_check=None, trial={"id":"abc", "phase":"running", "goal":"private"})
            self.assertTrue(hardware.report(self.station)["verified"])
            self.assertNotIn("private", str(hardware.state(self.station)))
            row["trial"]["id"] = "xyz"
            self.assertFalse(hardware.report(self.station)["verified"])

    def test_anvil_rejects_sim_and_faults(self):
        hardware.assign(self.station, dict(self.kit,driver="anvil"))
        row = dict(phase="up", sim=True, homed=True)
        with patch.object(hardware,"local",return_value=row) as get:
            self.assertEqual(hardware.report(self.station)["arm"], "sim")
            get.assert_called_once_with(8026,"/api/v1/robot")
            row.update(sim=False)
            self.assertEqual(hardware.report(self.station)["arm"], "online")
            row.update(unreachable_links=["arm"])
            self.assertEqual(hardware.report(self.station)["arm"], "fault")

    def test_vendor_reports_expire_and_cannot_cross_setups(self):
        p = dict(self.kit,driver="i2rt")
        hardware.assign(self.station,p)
        a,b = Mock(), Mock()
        a.get_joint_pos.return_value = b.get_joint_pos.return_value = [0.0]*6
        vendor_report.i2rt(self.station.home,p,[a,b],calibrated=True,fault=False,simulated=False)
        self.assertEqual(hardware.report(self.station)["arm"], "online")
        b.get_joint_pos.assert_called_once_with()
        path = self.station.home / "robot-status.json"
        write_json(path,{**read_json(path),"at":time.time()-40})
        self.assertEqual(hardware.report(self.station)["arm"],"offline")
        b.get_joint_pos.side_effect = OSError()
        vendor_report.i2rt(self.station.home,p,[a,b],calibrated=True,fault=False,simulated=False)
        self.assertEqual(hardware.report(self.station)["arm"],"offline")
        vendor_report.publish(self.station.home,dict(p,id="HW-000000000000"),connected=True,calibrated=True,fault=False)
        self.assertEqual(hardware.report(self.station)["arm"],"offline")

    @skipUnless(importlib.util.find_spec("cv2"), "optional calibration worker")
    def test_scene_reference_lifecycle(self):
        import cv2
        import numpy as np
        self.cameras()
        self.do("camera.state",role="above",state="on")
        def shot(dx=0, seed=3, light=200):
            img = np.random.default_rng(seed).integers(0, light, size=(480,640), dtype=np.uint8)
            return base64.b64encode(cv2.imencode(".jpg",np.roll(img,dx,axis=1))[1]).decode()
        def verify(**kw):
            return self.do("hardware.align",role="above",id=self.kit["id"],**kw)
        first, second = shot(), shot(1)
        for params in (dict(by=" "), dict(by="Review", method="grid"), dict(by="Review", first=second)):
            with self.assertRaises(Trouble):
                verify(save=True, jpeg=second, **{"first":first, **params})
        self.assertFalse(hardware.state(self.station)["saved"])
        self.assertFalse(verify(save=True, first=first, jpeg=shot(45), by="Reviewer")["saved"])
        self.assertTrue(verify(save=True,first=first,jpeg=second,by="Reviewer")["matched"])
        path = self.station.home / "alignment.json"
        self.assertEqual(path.stat().st_mode & 0o077, 0)
        self.assertEqual(read_json(path)["approval"]["above"]["by"], "Reviewer")
        self.assertNotIn(first, path.read_text())
        with patch.object(hardware, "local", return_value={}):
            report = hardware.report(self.station)
            self.assertEqual(report["aligned"], ["above"])
            for field in ("features", "approval", "Reviewer", "sift"):
                self.assertNotIn(field, str(report))
        with self.assertRaises(Trouble):
            verify(save=True,first=first,jpeg=second,by="Other")
        self.assertFalse(verify(jpeg=shot(32))["matched"])
        self.assertTrue(verify(jpeg=shot(2))["matched"])
        for bad in (shot(seed=13), shot(light=1), "bad"):
            with self.assertRaises(Trouble):
                verify(jpeg=bad)
            self.assertFalse(hardware.state(self.station)["aligned"])
        self.assertTrue(verify(jpeg=shot())["matched"])
        self.do("camera.state",role="above",state="lost")
        self.do("camera.state",role="above",state="on")
        self.assertFalse(hardware.state(self.station)["aligned"])
        self.assertTrue(verify(jpeg=shot())["matched"])
        reboot = hardware.state(Station(self.station.home))
        self.assertEqual(reboot["saved"], ["above"])
        self.assertEqual(reboot["aligned"], [])
        with self.assertRaises(Trouble):
            self.do("hardware.lens",role="above",id=self.kit["id"],jpeg=first)
        hardware.assign(self.station,dict(self.kit,alignment="grid"))
        self.assertFalse(hardware.state(self.station)["saved"])
        hardware.assign(self.station,dict(self.kit,alignment="other"))
        self.assertIsNone(hardware.state(self.station))

    @skipUnless(importlib.util.find_spec("cv2"), "optional calibration worker")
    def test_real_opencv_references_drift_and_restart(self):
        hardware.assign(self.station,dict(self.kit,alignment="grid"))
        import cv2
        import numpy as np
        self.cameras()
        for view in self.kit["views"]:
            self.do("camera.state",role=view,state="on")
        def shot(shift=0):
            img = np.full((480,640),255,np.uint8)
            for y in range(7):
                for x in range(9):
                    if (x+y)%2 == 0:
                        l, t = 90+shift+x*50,65+y*50
                        img[t:t+50,l:l+50] = 0
            return base64.b64encode(cv2.imencode(".jpg",img)[1]).decode()
        def verify(**kw):
            return self.do("hardware.align",role="above",id=self.kit["id"],**kw)
        self.assertTrue(verify(save=True,jpeg=shot())["saved"])
        self.assertEqual(hardware.state(self.station)["aligned"],[])
        self.assertTrue(verify(jpeg=shot(2))["matched"])
        self.assertEqual(hardware.state(self.station)["aligned"],["above"])
        self.assertFalse(verify(save=True,jpeg=shot(38))["matched"])
        self.assertTrue(verify(jpeg=shot())["matched"])
        self.assertNotIn("jpeg",str(read_json(self.station.home / "alignment.json")))
        reboot = hardware.state(Station(self.station.home))
        self.assertEqual(reboot["aligned"],[])
        self.assertEqual(reboot["saved"],["above"])
        self.station.memory["shift_end"] = time.time()+10
        with self.assertRaises(Trouble):
            verify(jpeg=shot())
        self.station.memory["shift_end"] = 0
        self.assertEqual(hardware.state(self.station)["aligned"],[])
        hardware.assign(self.station,dict(self.kit,id="HW-111111111111"))
        self.assertEqual(hardware.state(self.station)["saved"],[])

    @skipUnless(importlib.util.find_spec("cv2"), "optional calibration worker")
    def test_lens_estimate_recovers_synthetic_intrinsics(self):
        import cv2
        import numpy as np
        from station import alignment
        grid = np.zeros((48, 3), np.float64)
        grid[:, :2] = np.mgrid[0:8, 0:6].T.reshape(-1, 2)
        size = [960, 720]
        camera = np.array([[820., 0., 480.], [0., 830., 360.], [0., 0., 1.]])
        samples = []
        for i in range(12):
            points, _ = cv2.projectPoints(grid, np.array([.08*i-.4,.13*(i%5)-.2,.02*i]),
                                          np.array([-3.5,-2.5,11.+i%4]),camera,None)
            samples.append((points.reshape(-1,2)/size).tolist())
        result = alignment.lens(samples,size)
        self.assertLess(result["rms"], .01)
        self.assertAlmostEqual(result["matrix"][0][0],820.,places=1)
