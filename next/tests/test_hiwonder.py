"""Private, read-only feedback. Every input below is a synthetic local fixture."""
import json
import os
import time
from unittest.mock import patch

from .bench import Bench
from station import hardware, vendor_report
from station.files import Trouble, read_json, write_json


class Manufacturer(Bench):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, FULLSHIFT_MANAGED_JOB="FS-AAAAAAAAAAAA")
        env.start()
        self.addCleanup(env.stop)
        self.kit = dict(driver="nexarm",name="Private fixture",id="HW-A123456789BC",
                        views=["above","side","robot"], calibration="manufacturer")
        hardware.assign(self.station,self.kit)
        self.row = dict(arm=dict(connected=True,motion_fault=None,feedback_age_s=.2,
                                 pose=dict(x=196,y=-1,z=211,pitch=-2.5,roll=0,claw=-49),
                                 target=dict(z=220)),
                        station_check=dict(phase="idle",reserved=False),feedback=dict(connection="c"*32))
        def read(port,path):
            self.assertEqual((port,path),(8737,"/api/status"))
            # A distinct sample for each reply even on older Windows clocks.
            self.row["stamp"] = time.perf_counter()
            self.row["feedback"]["measured"] = self.row["stamp"]-.2
            if "hiwonder" in self.row["feedback"]:
                self.row["feedback"]["hiwonder"]["measured"] = self.row["feedback"]["measured"]
            return self.row
        server = patch.object(hardware,"local",side_effect=read)
        self.get = server.start()
        self.addCleanup(server.stop)

    def report(self):
        return hardware.report(self.station)

    def details(self):
        return hardware.state(self.station)["bench"]

    def publish(self, **kw):
        settings = dict(connected=True, calibrated=True, fault=False, simulated=False,
                        connection="c"*32, checked_at=time.time())
        vendor_report.publish(self.station.home,self.kit,**{**settings, **kw})
        return self.report()

    def record(self, **kw):
        values = dict(id=self.kit["id"],result="Synthetic manufacturer's service note",passed=True,
                      prompt=self.details().get("prompt"))
        self.do("hardware.hiwonder", **{**values, **kw})

    def test_sdk_crosscheck_is_local_and_not_a_calibration(self):
        reading = dict(firmware="1.0.2", servoCount=6, pose=dict(self.row["arm"]["pose"]))
        self.row["feedback"]["hiwonder"] = reading
        self.assertEqual(self.do("hardware.check", id=self.kit["id"])["reason"], "manufacturer")
        self.assertEqual(self.details()["sdk"], {"firmware":"1.0.2", "servos":6})
        self.assertFalse(self.report()["verified"])
        self.assertNotIn("firmware", str(self.report()))
        self.record()
        self.assertTrue(self.report()["verified"])
        reading["pose"]["z"] = 220
        self.assertFalse(self.report()["verified"])
        self.assertEqual(self.details()["sdk"]["problem"], "different")
        self.assertNotIn("prompt", self.details())
        reading["pose"]["z"] = 211
        self.assertFalse(self.report()["verified"])
        reading["servoCount"] = 5
        self.assertEqual(self.do("hardware.check", id=self.kit["id"])["reason"], "sdk")
        self.row["feedback"].pop("hiwonder")
        self.assertFalse(self.report()["verified"])
        self.assertEqual(self.details()["sdk"]["problem"], "missing")

    def test_old_profiles_and_old_lift_cannot_qualify_or_require_the_experiment(self):
        with self.station.edit() as facts:
            facts["equipment"].pop("calibration")
            facts["equipment"]["movement"] = "bench"
            old_date = facts["photos_since"]
        hardware.assign(self.station, self.station.facts["equipment"])
        self.assertEqual(self.station.facts["photos_since"], old_date)
        self.assertNotIn("movement", self.station.facts["equipment"])
        for extra in ({}, {"movement":"bench"}, {"calibration":"manufacturer"}):
            old = dict(self.kit)
            del old["calibration"]
            hardware.assign(self.station, {**old,**extra})
            state = hardware.state(self.station)
            self.assertEqual(state["calibration"],"manufacturer")
            self.assertNotIn("movement",state)
            with patch.object(hardware.nexarm_evidence,"progress",side_effect=AssertionError), \
                 patch.object(hardware.nexarm_position,"preview",side_effect=AssertionError):
                result = self.report()
            self.assertEqual(result["arm"],"check")
            self.assertNotIn("motion",result)
            self.assertNotIn("approach",self.details())
        with self.assertRaises(Trouble):
            self.do("hardware.verify",id=self.kit["id"],confirmed=True)
        self.row["station_check"] = dict(phase="enabled",reserved=True,offset=dict(z=2,pitch=.5))
        self.assertFalse(self.publish()["verified"])
        self.assertNotIn("prompt",self.details())

    def test_stopped_lift_is_information_not_a_pass_or_fault(self):
        self.row["station_check"] = dict(phase="failed",reserved=False,sample="prior",frame=2)
        self.assertEqual(self.report()["arm"],"check")
        self.assertEqual(self.details()["height"],dict(actual=211,target=220))
        self.assertNotIn("limit",self.details())
        for changes in [{},{"resolved":True,"result":" "},{"resolved":True,"passed":False}]:
            with self.assertRaises(Trouble):
                self.record(**changes)
        self.record(resolved=True)
        result = self.report()
        self.assertEqual(result.get("calibration"),"installer")
        self.assertEqual(result["arm"],"online")
        self.assertTrue(result["verified"])
        for hidden in ("service note","prior","211","prompt","feedback","connection","pose"):
            self.assertNotIn(hidden,json.dumps(result))
        self.assertIn("service note",self.station.history()[-1]["result"])
        self.row["station_check"]["sample"] = "later"
        self.assertFalse(self.report()["verified"])

    def test_controller_result_is_automatic_and_independent_of_pose_window(self):
        self.assertFalse(self.report()["verified"])
        self.assertEqual(self.publish()["calibration"],"controller")
        self.assertNotIn("prompt",self.details())
        self.assertNotIn("motion",self.report())
        self.assertEqual(self.publish(fault=True)["arm"],"fault")
        self.assertFalse(self.publish(calibrated=False)["verified"])
        self.assertEqual(self.publish(simulated=True)["arm"],"sim")
        self.assertFalse(self.publish(connection="a"*32)["verified"])
        self.assertFalse(self.publish(connected=False)["verified"])
        self.assertTrue(self.publish()["verified"])
        path = self.station.home/"robot-status.json"
        stored = read_json(path)
        for change in [dict(id="HW-000000000000"),dict(driver="i2rt"),dict(at=time.time()-31),
                       dict(checked_at=True),dict(calibrated=1),dict(at=time.time()+200)]:
            write_json(path,dict(stored,**change))
            self.assertFalse(self.report()["verified"])
        path.unlink()
        self.assertFalse(self.report()["verified"])
        self.assertNotIn("prompt",self.details())
        with self.assertRaises(ValueError):
            self.publish(checked_at=None)

    def test_do_not_reuse_earlier_manufacturer_result_after_stop(self):
        old = time.time()-2
        self.assertTrue(self.publish(checked_at=old)["verified"])
        self.row["station_check"] = dict(phase="failed",sample="changed",reserved=False)
        self.assertFalse(self.publish(checked_at=old)["verified"])
        time.sleep(.04)  # the new check must be strictly after the stop, including on coarse clocks
        self.assertTrue(self.publish()["verified"])

    def test_fault_disconnect_changed_assignment_or_trial_revokes_local_record(self):
        self.report()
        old = self.details()["prompt"]
        self.row["feedback"]["connection"]="a"*32
        with self.assertRaises(Trouble):
            self.record(prompt=old)
        self.record()
        self.row["arm"]["motion_fault"]="real fault"
        self.assertEqual(self.report()["arm"],"fault")
        self.row["arm"]["motion_fault"]=None
        self.assertFalse(self.report()["verified"])
        self.record()
        self.row["arm"]["connected"]=False
        self.assertEqual(self.report()["arm"],"offline")
        self.row["arm"]["connected"]=True
        self.assertFalse(self.report()["verified"])
        self.record()
        hardware.assign(self.station,dict(self.kit,id="HW-000000000000"))
        self.assertFalse(self.report()["verified"])

    def test_only_an_active_shift_can_follow_its_current_trial(self):
        self.report()
        self.record()
        self.station.memory["shift_end"] = time.time()+60
        self.row.update(station_check=None, trial=dict(id="one",phase="running"))
        self.assertTrue(self.report()["verified"])
        self.row["trial"]["id"]="different"
        self.assertFalse(self.report()["verified"])
        self.assertNotIn("prompt",self.details())

    def test_no_live_connection_no_pass(self):
        frozen = self.get(8737,"/api/status")
        with patch.object(hardware, "local",return_value=frozen):
            self.assertTrue(self.publish()["verified"])
            self.assertEqual(self.report()["arm"],"offline")
        self.row["arm"]["feedback_age_s"]=6
        self.assertFalse(self.publish()["verified"])
        self.row["arm"]["feedback_age_s"]=.2
        self.row["arm"]["pose"]["z"]=True
        self.assertFalse(self.publish()["verified"])
