import base64
import importlib.util
import os
import time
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

    def test_profile_is_data_only(self):
        other = dict(self.kit, driver="http://example.com")
        hardware.assign(self.station, other)
        with patch.object(hardware, "local") as get:
            self.assertIsNone(hardware.report(self.station))
            get.assert_not_called()
        hardware.assign(self.station, self.kit)
        with self.assertRaises(Trouble):
            self.cameras("above")

    def test_nexarm_reports_only_health(self):
        row = {"arm": {"connected": True, "feedback_age_s": .1}, "idle_key": "ignored", "trial": {"goal": "private"}}
        with patch.object(hardware, "local", return_value=row) as get:
            report = hardware.report(self.station)
            get.assert_called_once_with(8737, "/api/status")
            self.assertEqual(report, dict(id=self.kit["id"], arm="online", aligned=[], missing=["above","side"], verified=False))
            self.do("hardware.verify", id=self.kit["id"], confirmed=True)
            self.assertTrue(hardware.report(self.station)["verified"])
            row["arm"]["motion_fault"] = "shoulder"
            self.assertEqual(hardware.report(self.station)["arm"], "fault")
            del row["arm"]["motion_fault"]
            self.assertFalse(hardware.report(self.station)["verified"])
            row["arm"]["feedback_age_s"] = 20
            self.assertEqual(hardware.report(self.station)["arm"], "offline")
        self.assertEqual(Station(self.station.home).memory["kit"], self.kit)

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
    def test_real_opencv_references_drift_and_restart(self):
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
