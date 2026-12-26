"""End-to-end status from a local manufacturer adapter to the Hardware button. No real devices."""
import os
import time
from unittest.mock import Mock, patch

from .bench import Bench
from station import hardware, vendor_report
from station.files import Trouble, read_json, write_json


class RobotCheck(Bench):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, FULLSHIFT_MANAGED_JOB="FS-TEST")
        env.start()
        self.addCleanup(env.stop)
        self.home = self.station.home
        self.profile = dict(id="HW-123456ABCDEF", name="Work cell", driver="i2rt", views=["main"], armCount=2)
        self.assign()
        self.results = dict(connected=True, simulated=False, fault=False, calibrated=True, connection="session")

    def assign(self, **updates):
        self.profile.update(updates)
        hardware.assign(self.station, self.profile)

    def check(self, **updates):
        return self.do("hardware.check", **{"id": self.profile["id"], **updates})

    def publish(self, **updates):
        vendor_report.publish(self.home, self.profile, **{**self.results, **updates})

    def report(self):
        return hardware.report(self.station)

    def test_both_yams_required_no_confirmation_or_camera_dependency(self):
        left, right = Mock(), Mock()
        for arm in (left, right):
            arm.get_joint_pos.return_value = [0.0]*6

        def send(arms, status):
            vendor_report.i2rt(self.home, self.profile, arms, calibrated=status, fault=False, simulated=False)

        send([left], True)
        self.assertEqual(self.check()["reason"], "offline")
        send([left,left], [True,True])
        self.assertFalse(self.report()["verified"])
        send([left,right], True)
        self.assertEqual(self.check()["reason"], "count")
        send([left,right], [True,False])
        self.assertEqual(self.check()["results"], [True,False])
        self.assertFalse(self.report()["verified"])
        send([left,right], [True,True])
        result = self.report()
        self.assertTrue(result["verified"])
        self.assertEqual(result["calibration"], "controller")
        self.assertEqual(result["missing"], ["main"])
        self.assertNotIn("results",result)
        self.assertEqual(result["armsVerified"], 2)
        self.assertEqual(hardware.state(self.station)["robotCheck"]["reason"], "passed")
        self.assertEqual({call[0] for call in left.method_calls}, {"get_joint_pos"})
        right.get_joint_pos.return_value = [float("nan")]*6
        send([left,right], [True,True])
        self.assertFalse(self.report()["verified"])
        right.get_joint_pos.return_value = [0.0]*6
        send([left,right], [True,True])
        self.assertFalse(self.report()["verified"])
        self.assertEqual(self.check()["reason"], "passed")

    def test_yam_reply_to_an_earlier_click_cannot_pass_a_later_check(self):
        left, right = Mock(), Mock()
        for arm in (left, right):
            arm.get_joint_pos.return_value = [0.0]*6
        data = dict(calibrated=[True,True], fault=False, simulated=False)
        self.check()

        def delayed():
            self.check()
            return data

        def send(callback):
            return vendor_report.on_check(self.home, self.profile, callback, yam_arms=[left,right])

        self.assertTrue(send(delayed))
        self.assertFalse(self.report()["verified"])
        self.assertEqual(hardware.state(self.station)["robotCheck"]["reason"], "pending")
        self.assertTrue(send(lambda:data))
        self.assertTrue(self.report()["verified"])
        self.assertNotIn("reply_to", self.report())
        self.assertEqual(self.check()["reason"], "pending")
        self.assertFalse(self.report()["verified"])
        self.assertTrue(send(lambda:dict(data, fault=True)))
        self.assertEqual(self.report()["arm"], "fault")
        for arm in (left, right):
            self.assertEqual(arm.get_joint_pos.call_count, 2)

    def test_controller_callback_once_only_and_tied_to_setup(self):
        self.assign(driver="vendor",armCount=1,serviceStep="Maker reference A")
        self.assertEqual(self.check()["reason"],"missing")
        callback = Mock(return_value=self.results)
        self.assertTrue(vendor_report.on_check(self.home,self.profile,callback))
        self.assertFalse(vendor_report.on_check(self.home,self.profile,callback))
        callback.assert_called_once_with()
        self.assertTrue(self.report()["verified"])
        self.publish(connection="new")
        self.assertFalse(self.report()["verified"])
        self.assertEqual(self.check()["reason"], "passed")
        self.station.memory["cycle"]=1
        self.assertFalse(self.report()["verified"])
        path = self.home/"robot-check-request.json"
        write_json(path, dict(read_json(path), at=time.time()-50))
        self.assertFalse(vendor_report.on_check(self.home,self.profile,callback))
        self.check()
        self.assign(id="HW-000000000000")
        self.assertFalse(vendor_report.on_check(self.home,self.profile,callback))
        self.assertFalse(self.report()["verified"])
        self.assertEqual(self.check()["reason"],"wrong")
        callback.assert_called_once_with()

    def test_no_stale_bad_simulated_or_injected_results(self):
        self.assign(driver="vendor",armCount=1)
        self.publish()
        self.assertEqual(self.check()["reason"], "passed")
        with self.assertRaises(ValueError):
            vendor_report.on_check(self.home,self.profile,lambda: {"connected":True})
        self.assertFalse(self.report()["verified"])
        self.publish()
        path = self.home/"robot-status.json"
        data = read_json(path)
        for changes, reason in (({"sim":True},"sim"),({"fault":True},"fault"),
                                ({"at":time.time()-40},"expired"),({"at":time.time()+20},"expired"),
                                ({"calibrated":1},"manufacturer"),({"arms":[1]},"count")):
            write_json(path,{**data,**changes})
            self.assertEqual(self.check()["reason"],reason)
            self.assertFalse(self.report()["verified"])
        with self.assertRaises(Trouble):
            self.check(passed=True)
        with self.assertRaises(Trouble):
            self.check(id="HW-000000000000")
        self.station.memory["shift_end"]=time.time()+120
        with self.assertRaises(Trouble):
            self.check()

    def test_anvil_home_is_separate_from_calibration(self):
        self.assign(driver="anvil",armCount=1)
        data = dict(phase="up",sim=False,homed=False)
        with patch.object(hardware,"local",return_value=data) as read:
            self.assertEqual(self.check()["reason"],"home")
            data.update(homed=True)
            self.assertEqual(self.check()["reason"],"manual")
            self.assertFalse(self.report()["verified"])
            self.do("hardware.verify", id=self.profile["id"],confirmed=True)
            self.assertEqual(self.report()["calibration"],"installer")
            self.publish(calibrated=False)
            self.assertFalse(self.report()["verified"])
            self.publish()
            self.assertEqual(self.check()["reason"],"passed")
            self.assertEqual(self.report()["calibration"],"controller")
            data["faults"]=["station"]
            self.assertEqual(self.check()["reason"],"fault")
            self.assertFalse(self.report()["verified"])
            self.assertTrue(all(args==(8026,"/api/v1/robot") for args,kwargs in read.call_args_list))

    def test_nexarm_requires_current_manufacturer_evidence(self):
        self.assign(driver="nexarm",armCount=1,calibration="manufacturer")
        connection="a"*32
        def status(port,path):
            self.assertEqual((port,path),(8737,"/api/status"))
            stamp=time.perf_counter()
            return dict(arm=dict(connected=True,feedback_age_s=.2,
                        pose=dict(x=196,y=0,z=211,pitch=-2,roll=0,claw=-40)),
                        stamp=stamp,feedback=dict(connection=connection,measured=stamp-.2),
                        station_check=dict(phase="failed",reserved=False,sample="earlier"))
        with patch.object(hardware,"local",side_effect=status):
            self.assertEqual(self.check()["reason"],"manufacturer")
            self.assertFalse(self.report()["verified"])
            self.publish(connection=connection,checked_at=time.time()-120)
            self.assertFalse(self.report()["verified"])
            time.sleep(.04)
            self.publish(connection=connection,checked_at=time.time())
            self.assertEqual(self.check()["reason"],"passed")
            self.assertEqual(self.report()["calibration"],"controller")
            self.publish(connection="b"*32,checked_at=time.time())
            self.assertFalse(self.report()["verified"])
