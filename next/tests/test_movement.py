"""Local evidence only. No ports, camera devices, serial driver or owner actions."""
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
import time
import unittest
from unittest.mock import patch

from .bench import Bench
from station import hardware, movement, nexarm_evidence as evidence, vendor_report
from station.files import Trouble, write_json


class Instrument(Bench):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, FULLSHIFT_MANAGED_JOB="FS-AAAAAAAAAAAA")
        env.start()
        self.addCleanup(env.stop)
        self.kit = dict(id="HW-123456ABCDEF", name="Second robot", views=["front","robot"],
                        driver="vendor", movement="instrument")
        hardware.assign(self.station, self.kit)
        self.now = time.time()
        source = dict(setup=self.kit["id"], driver="vendor", revision="example-v1",
                      controller="fixture-A", instrument="fixture-B")
        axis = dict(settled=1, error=.5, minimum=2)
        self.plan = dict(source, axes=dict(reach=axis, twist=axis), start=dict(reach=50,twist=0),
                         goals=[dict(reach=55,twist=0),dict(reach=55,twist=-8)])
        self.series = dict(source, began=self.now-8, simulated=False, connection="fixture-link", steps=[])
        before = self.plan["start"]
        for index, goal in enumerate(self.plan["goals"], 1):
            t = self.now-9+index*3
            self.series["steps"].append(dict(step=index, connection="fixture-link", fault=False, observed=True,
                settled=True, before=before, target=goal, after=goal, beforeAt=t, sentAt=t+.2, settledAt=t+2,
                observedAt=t+2.2, travel={k:goal[k]-before[k] for k in before}))
            before = goal

    def publish(self, record, link="fixture-link", **updates):
        options = dict(connected=True, calibrated=True, fault=False, simulated=False)
        vendor_report.publish(self.station.home, self.kit, **{**options, **updates}, connection=link, movement=record)
        return hardware.report(self.station)

    def test_configurable_axes_automatic_verification_and_privacy(self):
        self.assertFalse(self.publish(self.series)["verified"])
        write_json(self.station.home/"motion-plan.json", self.plan)
        out = self.publish(self.series)
        self.assertTrue(out["verified"])
        self.assertEqual(out["motion"], dict(state="measured", checked=2, total=2))
        self.assertNotIn("fixture", json.dumps(out))
        self.assertNotIn("before", json.dumps(out))
        self.assertNotIn("travel", json.dumps(out))
        self.assertFalse(self.publish(self.series,link="other")["verified"])
        self.assertFalse(self.publish(self.series,simulated=True)["verified"])
        self.assertFalse(self.publish(self.series,fault=True)["verified"])
        self.assertFalse(self.publish(self.series,calibrated=False)["verified"])
        with self.assertRaises(Trouble):
            self.do("hardware.verify", id=self.kit["id"],confirmed=True)
        self.assertFalse(self.publish(None)["verified"])
        self.assertFalse(self.publish(dict(self.series,steps=self.series["steps"][:1]))["verified"])

    def test_invalid_records(self):
        invalid = [dict(self.series, **patch) for patch in
                   [dict(setup="HW-000000000000"),dict(controller="fixture-B"),dict(simulated=True),
                    dict(began=self.now-901),dict(revision="other"),dict(connection="new")]]
        for fields in [dict(target=dict(reach=33,twist=0)),dict(travel=dict(reach=-5,twist=0)),
                       dict(travel=dict(reach=0,twist=0)), dict(step=2),dict(fault=True),
                       dict(observed=False), dict(settled=False),dict(signed=True, observedAt=self.now+1),
                       dict(travel=dict(reach=5,twist=2)),dict(connection="reconnected"),
                       dict(after=dict(reach=True,twist=0)), dict(after=dict(reach=float("nan"),twist=0))]:
            example = deepcopy(self.series)
            example["steps"][0].update(fields)
            invalid.append(example)
        for record in invalid:
            with self.assertRaises(movement.Unconfirmed):
                movement.verify_series(self.plan, record, setup=self.kit["id"],driver="vendor",now=self.now)


class BenchFeedback(Bench):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, FULLSHIFT_MANAGED_JOB="FS-AAAAAAAAAAAA")
        env.start()
        self.addCleanup(env.stop)
        self.kit = dict(id="HW-AAAA2222BBBB",name="Bench",driver="nexarm",movement="diagnostic",
                        views=["above","side","robot"])
        hardware.assign(self.station,self.kit)
        self.clock = 8000000.0
        self.row = dict(arm=dict(connected=True, feedback_age_s=1, pose=dict(evidence.HOME,x=188,z=190,pitch=-3.7)),
                        stamp=self.clock,feedback=dict(connection="d"*32,measured=self.clock-1),
                        station_check=dict(phase="idle",reserved=False))
        def snapshot(port, path):
            self.row["stamp"] += .01
            self.row["arm"]["feedback_age_s"] = self.row["stamp"] - self.row["feedback"]["measured"]
            return self.row
        net = patch.object(hardware,"local",side_effect=snapshot)
        self.get = net.start()
        self.addCleanup(net.stop)

    def test_connection_never_certifies_its_own_movement(self):
        result = hardware.report(self.station)
        self.assertFalse(result["verified"])
        self.assertEqual(hardware.state(self.station)["bench"]["measurement"],"missing")
        self.assertNotIn("measurement",json.dumps(result))
        self.assertEqual(result["motion"], dict(state="waiting",total=20,checked=0))
        began = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ-fullshift")
        self.row.update(station_check=dict(phase="enabled",reserved=True,sample=began,frame=21,
                                          offset=dict(z=0,pitch=0)))
        self.row["arm"]["pose"] = dict(evidence.HOME)
        status = hardware.report(self.station)
        self.assertEqual(status["motion"]["state"],"held")
        self.assertFalse(status["verified"])
        self.assertNotIn(began,json.dumps(status))
        self.assertTrue(all(call.args==(8737,"/api/status") for call in self.get.call_args_list))

    def test_only_one_trial_may_consume_the_matching_check(self):
        hardware.report(self.station)
        sample=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ-fullshift")
        self.row["arm"]["pose"]=dict(evidence.HOME)
        self.row.update(station_check=dict(phase="enabled",reserved=True,sample=sample,frame=21,
                                          offset=dict(z=0,pitch=0)))
        self.station.memory["shift_end"]=time.time()+10
        with patch.object(evidence,"audit",return_value=dict(state="reviewed",checked=20,total=20)):
            self.assertTrue(hardware.report(self.station)["verified"])
        self.row.update(trial=dict(id="fixture",phase="running",calibration_sample=sample),station_check=None)
        self.assertTrue(hardware.report(self.station)["verified"])
        self.row["trial"]["calibration_sample"]="another-check"
        self.assertFalse(hardware.report(self.station)["verified"])
        self.row["trial"]["calibration_sample"]=sample
        self.assertFalse(hardware.report(self.station)["verified"])

    def test_enabled_on_first_contact_and_disconnect_during_audit(self):
        sample = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ-fullshift")
        self.row["arm"]["pose"] = dict(evidence.HOME)
        self.row.update(station_check=dict(phase="enabled", reserved=True, sample=sample, frame=21,
                                          offset=dict(z=0,pitch=0)))
        done = dict(state="reviewed", checked=20, total=20)
        with patch.object(evidence, "audit", return_value=done):
            self.assertTrue(hardware.report(self.station)["verified"])
        self.assertEqual(self.station.memory.get("nexarm_sample"), sample)
        def reconnect(*args):
            self.row["feedback"]["connection"] = "f"*32
            return done
        with patch.object(evidence, "audit", side_effect=reconnect):
            result = hardware.report(self.station)
        self.assertFalse(result["verified"])
        self.assertNotIn("motion", result)
        self.assertNotIn("confirmed", self.station.memory)
        self.assertNotIn("nexarm_sample", self.station.memory)

    def test_controller_clock_has_its_own_origin_and_frozen_ticks_fail(self):
        self.assertEqual(hardware.feedback(self.row), ("d"*32, self.clock-1))
        self.assertIn("motion",hardware.report(self.station))
        with patch.object(hardware, "local", return_value=self.row):
            self.assertNotIn("motion",hardware.report(self.station))
        self.row["arm"]["feedback_age_s"] = 2.6
        self.assertEqual(hardware.feedback(self.row), (None, None))

    def test_stopped_lift_is_distinct_from_a_hardware_fault(self):
        self.row["arm"]["pose"] = dict(evidence.HOME,x=196,y=-1,z=211,pitch=-2.5)
        check = self.row["station_check"]
        check.update(phase="review", frame=2, next="1/20 · Lift · z 220 mm",reserved=True)
        self.assertEqual(hardware.report(self.station)["motion"]["state"], "held")
        self.assertEqual(hardware.state(self.station)["bench"]["lift"],
                         dict(actual=211, target=220, limit=8))
        check.update(phase="failed",reserved=False,note="Stopped. Stop requested. No return or retry.")
        out = hardware.report(self.station)
        self.assertFalse(out["verified"])
        self.assertEqual(out["arm"], "check")
        self.assertEqual(hardware.state(self.station)["bench"]["stage"], "stopped")
        self.assertNotIn("211",json.dumps(out))
        self.row["arm"]["pose"]["z"] = 212
        hardware.report(self.station)
        self.assertNotIn("lift",hardware.state(self.station)["bench"])
        self.row["arm"]["motion_fault"] = "real fault"
        self.assertEqual(hardware.report(self.station)["arm"], "fault")

    def test_probe_does_not_allow_motion_or_survive_reconnect(self):
        hardware.report(self.station)
        p = hardware.positions(self.station)
        p["checked"] = dict.fromkeys(self.kit["views"],True)
        pair = dict(pixels=dict(above=[1,1],side=[-1,1],gap=0,wrist=1))
        with patch.object(hardware,"state",return_value={"aligned":self.kit["views"]}), \
                patch.object(evidence,"vision",return_value=pair) as read:
            def check(reconnect=False):
                body=self.do("hardware.probe", id=self.kit["id"])
                time.sleep(.04)  # synthetic frames must be strictly newer than the probe
                when=time.time()*1000
                sets=[{k:dict(jpeg="demo",at=[when+i,when+i+.3]) for k in self.kit["views"]} for i in (0,1)]
                self.row["feedback"]["measured"] += .05
                if reconnect:
                    self.row["feedback"]["connection"]="b"*32
                return self.do("hardware.probe", id=self.kit["id"], **body, sets=sets)
            self.assertEqual(check(),{"state":"steady"})
            with self.assertRaises(Trouble):
                check(True)
            read.assert_called_once()
        self.assertFalse(hardware.report(self.station)["verified"])
        self.assertNotIn("probe",self.station.memory)
        self.assertTrue(all(c.args==(8737,"/api/status") for c in self.get.call_args_list))


class Optics(unittest.TestCase):
    def test_unexpected_direction_and_obscured_grasp(self):
        good=dict(pixels=dict(above=[-32,0],side=[40,0],gap=0,wrist=1))
        evidence.direction(good,"x",1)
        for axis, sign in (("x",-1),("z",1),("y",1),("claw",1)):
            with self.assertRaises(movement.Unconfirmed):
                evidence.direction(good,axis,sign)
        with self.assertRaises(movement.Unconfirmed):
            evidence.direction(dict(pixels=dict(gap=-33)),"claw",1)
        with self.assertRaises(movement.Unconfirmed):
            evidence.direction(dict(pixels=dict(above=[0,0],side=[0,7],wrist=0,gap=0)),"z",1)

    def test_stalled_shoulder_and_extra_correction(self):
        home, lift = evidence.HOME, dict(evidence.HOME,z=220)
        event = dict(before=home,pose=lift,target=lift,wire_target=lift,sent=True,outcome="reached",
                     before_servos=[0]*6,servos=[0,4,0,0,0,0])
        def check(**fields):
            return evidence.readings(1, dict(step=1,goal=lift),dict(event, **fields),home,[])
        self.assertEqual(check(),("z",1))
        for fields in [dict(servos=[0]*6),dict(sent=None),dict(outcome="unknown"),dict(wire_target=home),
                       dict(pose=home),dict(correction={"gained":1}),dict(hold={"sent":True})]:
            with self.assertRaises(movement.Unconfirmed):
                check(**fields)
