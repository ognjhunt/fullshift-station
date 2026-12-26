"""End-to-end status from a local manufacturer adapter to the Hardware button. No real devices."""
import os
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

from .bench import Bench
from station import hardware, manufacturer, vendor_report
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

    def observer(self, **options):
        with self.station.edit() as facts:
            facts["name"] = "FS-0000000000AB"
        return manufacturer.Controller("FS-0000000000AB", self.profile["id"], folder=self.home, **options)

    @staticmethod
    def yam():
        # The same public, cached getters as I2RT. No other methods, even in the fixture.
        motor = type("DMChainCanInterface", (), {"__module__": "i2rt.motor_drivers.dm_driver"})()
        motor.rows = [SimpleNamespace(id=i, pos=0.0, timestamp=time.time(), error_code="0x1") for i in range(7)]
        motor.read_states = lambda: motor.rows
        arm = type("MotorChainRobot", (), {"__module__": "i2rt.robots.motor_chain_robot"})()
        arm.motor_chain = motor
        arm.info = dict(gripper_index=6, arm_type="yam", joint_limits=[(-1, 1)]*6)
        arm.get_robot_info = lambda: arm.info
        arm.q = [0.0]*7
        arm.get_joint_pos = lambda: arm.q
        return arm

    def test_i2rt_motor_health_is_local_only_and_not_proof(self):
        ctrl = self.observer()
        arms = [self.yam(), self.yam()]
        self.assertTrue(ctrl.tick(arms))
        self.assertFalse(ctrl.tick(arms))
        self.assertEqual(self.check()["reason"], "manufacturer")
        self.assertEqual(hardware.state(self.station)["makerHealth"]["yam"], [["responding",6]]*2)
        self.assertNotIn("makerHealth", self.report())
        self.assertFalse(self.report()["verified"])
        self.assertTrue(ctrl.tick(arms, results=lambda: [True, False]))
        self.assertFalse(self.report()["verified"])
        self.check()
        self.assertTrue(ctrl.tick(arms, results=lambda: [True, True]))
        self.assertTrue(self.report()["verified"])
        self.check()
        arms[-1].motor_chain.rows[2].timestamp -= 5
        unavailable = Mock()
        ctrl.tick(arms, results=unavailable)
        unavailable.assert_not_called()
        self.assertFalse(self.report()["verified"])
        self.assertEqual(hardware.state(self.station)["makerHealth"]["yam"][1][0], "stale")
        ctrl.disconnect()
        self.assertEqual(self.check()["reason"], "missing")

    def test_i2rt_wrong_motor_or_invalid_reading_does_not_reuse_an_earlier_result(self):
        for problem, expected in (("limit","limits"), ("fault","fault"), ("empty","incomplete"),
                                  ("duplicate","incomplete"), ("missing_limits","incomplete"),
                                  ("sim","simulation"), ("wrong","unknown"), ("nan","incomplete")):
            with self.subTest(problem=problem):
                self.assign()
                arms = [self.yam(), self.yam()]
                ctrl = self.observer()
                self.check()
                ctrl.tick(arms, results=lambda: [True, True])
                self.assertTrue(self.report()["verified"])
                arm = arms[-1]
                if problem == "limit":
                    arm.q[0] = 2.
                elif problem == "fault":
                    arm.motor_chain.rows[3].error_code = "0x8"
                elif problem == "empty":
                    arm.motor_chain.rows.clear()
                elif problem == "duplicate":
                    arm.motor_chain.rows[3].id = 4
                elif problem == "missing_limits":
                    arm.info["joint_limits"] = None
                elif problem == "sim":
                    arm.info["sim"] = True
                elif problem == "wrong":
                    arm.info["arm_type"] = "unknown"
                elif problem == "nan":
                    arm.q[3] = float("nan")
                self.check()
                ctrl.tick(arms, results=lambda: [True, True])
                self.assertFalse(self.report()["verified"])
                self.assertEqual(hardware.state(self.station)["makerHealth"]["yam"][1][0], expected)
                ctrl.disconnect()

    def test_i2rt_observer_rejects_wrong_installation_and_duplicate_devices(self):
        ctrl = self.observer()
        arms = [self.yam(), self.yam()]
        for bad in ([arms[0]], [arms[0]]*2):
            self.check()
            with self.assertRaises(ValueError):
                ctrl.tick(bad)
        self.check()
        ctrl.tick(arms, results=lambda: [True,True])
        self.assertTrue(self.report()["verified"])
        self.check()
        with self.assertRaises(ValueError):
            ctrl.tick(arms[::-1])
        self.assertFalse(self.report()["verified"])
        self.assign(id="HW-000000000001")
        with self.assertRaises(ValueError):
            ctrl.tick(arms)
        with self.assertRaises(ValueError):
            manufacturer.Controller("../other", self.profile["id"], folder=self.home)
        with self.assertRaises(ValueError):
            manufacturer.Controller("FS-111111111111", self.profile["id"], folder=self.home)

    def test_extracted_station_finds_only_its_assigned_controller(self):
        self.observer()
        root = self.home / "kit"
        root.mkdir()
        job = dict(id="FS-0000000000AB", hardware=self.profile)
        write_json(root/"job.json", job)
        with patch.object(manufacturer, "__file__", str(root/"station/manufacturer.py")), \
                patch.dict(os.environ, FULLSHIFT_STATIONS=str(self.home.parent)):
            observer = manufacturer.Controller.from_package()
            self.assertEqual(observer.folder, self.home)
            job["hardware"] = dict(self.profile, armCount=1)
            write_json(root/"job.json", job)
            with self.assertRaises(ValueError):
                manufacturer.Controller.from_package()
            write_json(root/"job.json", {"id": "FS-0000000000AB"})
            with self.assertRaises(ValueError):
                manufacturer.Controller.from_package()

    def test_custom_reader_requires_explicit_result_and_invalidates_on_replacement(self):
        self.assign(driver="vendor",armCount=1)
        first = self.observer()
        self.check()
        with self.assertRaises(ValueError):
            first.report(lambda: dict(connected=True, fault=False, calibrated=True))
        self.check()
        ready = lambda: dict(connected=True, simulated=False, fault=False, calibrated=True)
        first.report(ready)
        self.assertTrue(self.report()["verified"])
        second = self.observer()
        second.report(ready)
        first.disconnect()
        self.assertFalse(self.report()["verified"])
        self.assertEqual(self.check()["reason"], "passed")
        second.disconnect()
        self.assertFalse(self.report()["verified"])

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
        data = dict(phase="up",sim=False,homed=False,up_since="2026-12-01T12:00:00Z",t_ns=42,
                    q_rad=[0.0]*7, tcp=[dict(position_m=[0.0]*3, orientation=[0.,0.,0.,1.])])
        layout = dict(arms=[dict(bus="left",role="follower",description=dict(family="openyam",joints=[{}]*6,gripper={"joint":{"name":"gripper"}}))])
        def server(port,path):
            self.assertEqual(port,8026)
            return {"/api/v1/robot":data, "/api/v1/workcell":dict(robot=layout),
                    "/api/v1/zeroing":dict(run=None,polling=False,error=None)}[path]
        with patch.object(hardware,"local",side_effect=server) as read:
            self.assertEqual(self.check()["reason"],"home")
            data.update(homed=True)
            self.assertEqual(self.check()["reason"],"manual")
            self.assertFalse(self.report()["verified"])
            self.do("hardware.verify", id=self.profile["id"],confirmed=True)
            self.assertEqual(self.report()["calibration"],"installer")
            data["up_since"]="2026-12-01T12:10:00Z"
            self.assertFalse(self.report()["verified"])
            self.publish(calibrated=False)
            self.assertFalse(self.report()["verified"])
            self.publish()
            self.assertEqual(self.check()["reason"],"passed")
            self.assertEqual(self.report()["calibration"],"controller")
            data["faults"]=["station"]
            self.assertEqual(self.check()["reason"],"fault")
            self.assertFalse(self.report()["verified"])
            self.assertEqual({args[1] for args,kwargs in read.call_args_list},
                             {"/api/v1/robot","/api/v1/workcell","/api/v1/zeroing"})

    def test_anvil_both_tools_plan_and_telemetry_use_read_only_endpoints(self):
        self.assign(driver="anvil")
        tcp = dict(position_m=[0.0]*3, orientation=[0.,0.,0.,1.])
        data = dict(phase="up",sim=False,homed=True,up_since="2026-12-01T12:00:00Z",
                    t_ns=42, q_rad=[0.0]*14, tcp=[tcp,tcp])
        arms = [dict(bus=side, role="follower", description=dict(family="openyam", version=1,
                     joints=[{}]*6, gripper={"joint":{"name":"hand"}})) for side in ("left","right")]
        zero = dict(run=None,polling=False,error=None)
        plan = "/api/v1/zeroing/plan?variant=openyam%2Fv1"
        reads = []

        def server(port,path):
            self.assertEqual(port,8026)
            reads.append(path)
            return {"/api/v1/robot":data, "/api/v1/workcell":{"robot":{"arms":arms}},
                    "/api/v1/zeroing":zero, plan:{"steps":[{"step": 1}]*19}}[path]

        with patch.object(hardware,"local",side_effect=server):
            self.assertEqual(self.check()["reason"], "manufacturer")
            self.assertFalse(self.report()["verified"])
            self.assertEqual(hardware.state(self.station)["makerHealth"]["anvil"]["plans"],[19,19])
            self.assertEqual(reads.count(plan), 1)
            self.publish(arm_results=[True,True])
            self.assertTrue(self.report()["verified"])
            for key,bad,reason in (("tcp",[tcp],"count"), ("q_rad",[0.]*13,"telemetry"),
                                  ("q_rad",[float("nan")]*14,"telemetry"), ("started_despite",["X"],"readiness"),
                                  ("protection",{"action":"hold"},"fault"), ("sim",True,"sim")):
                with self.subTest(key=key):
                    prior = data.get(key)
                    data[key] = bad
                    self.assertEqual(self.check()["reason"], reason)
                    self.assertFalse(self.report()["verified"])
                    data[key] = prior
            arms[1]["bus"] = "left"
            self.assertEqual(self.check()["reason"],"layout")
            arms[1]["bus"] = "right"
            zero.update(run="auto")
            self.assertEqual(self.check()["reason"],"zeroing")
            zero.update(run=None)
            self.assertEqual(self.check()["reason"],"passed")
            clock = self.station.memory["anvil_clock"]
            self.station.memory["anvil_clock"] = (*clock[:2], clock[2]-4)
            self.assertEqual(self.check()["reason"],"expired")
            self.assertFalse(self.report()["verified"])
            data.update(t_ns=43, up_since="2100-01-01T00:00:00Z")
            self.assertEqual(self.check()["reason"],"expired")
            self.assertFalse(self.report()["verified"])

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
