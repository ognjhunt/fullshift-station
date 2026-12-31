"""Synthetic measurement producer. No transport, real serial, valid job or physical approval."""
import copy
import json
import math
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from station import field, field_run, setups
from station.files import read_json, write_json


def example(kind="desk", now=100):
    kit = field.CONTRACT[kind]
    arms = [dict(id=side, side=side, bus="can"+str(n), firmware="1.0.2", tool=kit["tool"],
                 model=kit["model"], payload=1) for n, side in enumerate(kit["arms"])]
    cameras = {k: dict(id=k, source="usb:"+k, bus="root", external=True, model=model,
                       stream=kit.get("stream")) for k, model in kit["cameras"].items()}
    seen = dict(arms=arms, cameras=cameras, host=kit["host"], mode=kit["mode"], job="test", rules="rev1",
                owner="local", build="fixture", controller="test", sdk="test", model="A", verifier="B",
                protection={k:k for k in kit["protection"]}, limits=dict(temperature=50, reserveBytes=500),
                workZones=["center","edge"])
    group = dict(table=0, bounds=[[120,300],[-100,100],[20,250]], checks=[
        dict(temperature=t, direction=d, heldOut=True, target=[200,0,20], predicted=[201,0,20],
             fingertips=[202,0,20]) for t in ("cold","warm") for d in ("forward","reverse")])
    survey = dict(part=[30,30,30], opening=50, yaw=0, wear=.25, uncertainty=.5, engagement=10,
                  basePlane=0, trackingTolerance=3, zones=dict(center=group, edge=copy.deepcopy(group)))
    for check in survey["zones"]["edge"]["checks"]:
        for name in ("predicted","fingertips","target"):
            check[name][0] += 80
    record = dict(version=field.VERSION, requested=kind, observed=seen, survey=survey)
    key = field.binding(record)
    record["tested"] = {k: dict(configuration=key, physical=True, passed=True, evidence="fixture", at=now-10,
                                expires=now+10) for k in "travel recovery stop tool alignment stream guard left right swept startup powerLoss".split()}
    sample = dict(at=now, configuration=key, arms=kit["arms"], cameras={k:k for k in cameras},
                  connected=True, responsive=True, powered=True, protected=True, fault=False, freeBytes=1000,
                  temperature=39, drift=.2, wear=.01, robotAt=now,
                  drives=[dict(id=k,side=k,at=now,healthy=True,powered=True,following=True) for k in kit["arms"]],
                  frames={k:dict(at=now, clock="station", clear=True, id=1, depth=True) for k in cameras})
    return record, sample


def pick():
    return [dict(at=i, action=a, contact=i<4, visible=True, tip=[0,0,z], object=[0,0,h], separated=i==5)
            for i,(a,z,h) in enumerate([("close",20,15),("travel",40,35),("travel",40,35),
                                         ("travel",20,15),("release",20,15),("travel",40,15)])]


class Field(unittest.TestCase):
    def test_discovery_does_not_grant_physical_permission(self):
        from station.equipment import capabilities
        self.assertFalse(capabilities("ur10e")["simulation"])
        self.assertFalse(capabilities("xarm6")["simulation"])
        self.assertTrue(capabilities("xarm6")["feedback"])
        self.assertFalse(capabilities("arx")["feedback"])
        self.assertFalse(capabilities("anvil",2)["requested"])
        self.assertEqual(capabilities("i2rt",2)["requested"],"tray")
        for kind in ("desk","tray"):
            record=field.draft(kind)
            self.assertTrue(all(t["passed"] is False for t in record["tested"].values()))
            with self.assertRaises(ValueError):
                field.binding(record)

    def test_budget(self):
        spec = example()[0]["survey"]
        self.assertEqual(field.survey(spec)["center"]["clearance"], 10)
        spec["yaw"] = 45
        self.assertAlmostEqual(field.survey(spec)["center"]["clearance"], (50-30*math.sqrt(2))/2)
        self.assertEqual(field.survey(spec, drift=2)["center"]["issue"], "accuracy")
        spec["zones"]["center"]["table"] = -20
        with self.assertRaises(field.Hold):
            field.survey(spec)

    def test_current_rotation_and_actual_fingertips_consume_clearance(self):
        config, row = example()
        row["tracking"] = dict(yaw=0,opening=50,visible=True,object=[200,0,15],tip=[202,0,20])
        check = lambda: field.closing_margin(config["survey"], row, dict(x=200,y=0,z=20),["center"])
        self.assertGreater(check(),0)
        row["tracking"]["yaw"]=45
        with self.assertRaisesRegex(field.Hold, "clearance"):
            check()
        row["tracking"].update(yaw=0,tip=[200,0,31])
        with self.assertRaises(field.Hold):
            check()

    def test_held_out(self):
        spec = example()[0]["survey"]
        group = spec["zones"]["edge"]
        group["checks"][0]["fingertips"][1] += 16
        result = field.survey(spec)
        self.assertIsNone(result["center"]["issue"])
        self.assertEqual(result["edge"]["issue"], "play")
        group["checks"].pop()
        with self.assertRaises(field.Hold):
            field.survey(spec)

    def test_capture_latches_early_disconnect_and_bad_samples(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config, row = example(now=time.time())
            write_json(home/"installation.json",config)
            path = home/"field-sample.json"
            def stream():
                yield json.dumps(row)
                self.assertTrue(field_run.diagnosis(home)["readyForReview"])
                self.assertEqual(read_json(path)["robotAt"],row["robotAt"])
            field_run.capture(home,stream())
            self.assertFalse(read_json(path)["connected"])
            with self.assertRaisesRegex(field.Hold, "power"):
                field_run.capture(home,[json.dumps(dict(row,powered=False))])
            self.assertEqual(field_run.diagnosis(home)["issue"],"power")
            with self.assertRaisesRegex(field.Hold,"Camera"):
                field_run.capture(home,[json.dumps(row)]*2)
            self.assertFalse(field_run.diagnosis(home)["readyForReview"])

    def test_other_arms_cannot_borrow_the_tray_record(self):
        from station.production import Executor
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            plan = dict(tool="linear_4310")
            assigned = dict(id="HW-000000000001", driver="i2rt", armCount=2,
                            views=["above","robot","wrist2"], workcell=plan)
            write_json(home/"station.json", dict(name="test", equipment=assigned))
            runner = SimpleNamespace(job="test", setup=assigned["id"], folder=home,
                                     profile=dict(driver="i2rt",armCount=2), plan=plan)
            def make():
                return Executor(runner, asset="unit", revision="v1", camera="above",crop=[0,0,1,1],
                                classes=dict(idle=[0,0,0],red=[255,0,0]),margin=10,tolerance=15,
                                start=None,stop=None,renew=None,protected=None)
            with self.assertRaisesRegex(ValueError,"two-arm"):
                make()
            config, _ = example("tray")
            config["observed"].update(rules=field.fingerprint(plan), controller="v1", owner="unit",
                                      hardware=runner.setup)
            write_json(home/"installation.json",config)
            self.assertEqual(make().field.key,field.binding(config))
            for change in (dict(views=["above"]), dict(id="HW-000000000002"),
                           dict(workcell=dict(tool="other"))):
                write_json(home/"station.json", dict(name="test", equipment=dict(assigned, **change)))
                with self.assertRaisesRegex(ValueError, "assigned views"):
                    make()
            write_json(home/"station.json", dict(name="test", equipment=assigned))
            for driver in ("anvil","ur5e","xarm6","nexarm"):
                runner.profile["driver"]=driver
                with self.assertRaisesRegex(ValueError,"I2RT"):
                    make()

    def test_pairing(self):
        config, sample = example("tray")
        self.assertEqual(field.inspect(config, sample, 100)["stage"], "supervised")
        with self.assertRaises(field.Hold):
            field.inspect(config, dict(sample, arms=["right","left"], protected=False), 100)
        for change in [dict(at=99), dict(following=False),dict(powered=False)]:
            lost = copy.deepcopy(sample)
            lost["drives"][1].update(change)
            with self.assertRaises(field.Hold):
                field.inspect(config,lost,100)
        for k in ("left","right","swept","guard","startup","powerLoss"):
            copy_ = copy.deepcopy(config)
            copy_["tested"][k]["passed"] = False
            with self.assertRaises(field.Hold):
                field.inspect(copy_,sample,100)
        config["observed"]["arms"][0]["firmware"] = "upgraded"
        with self.assertRaises(field.Hold):
            field.inspect(config,sample,100)

    def test_tray_identity(self):
        cams = setups.full({"setup":"two-yams"})["cameras"]
        dev = [("1","Intel RealSense D435"),("2","D405"),("3","D405")]
        _, unbound = setups.tray_cameras(cams, dev)
        self.assertEqual(len(unbound),3)
        bound = {k:dict(source="realsense:"+str(i)) for i,k in enumerate(cams,1)}
        self.assertEqual(setups.tray_cameras(bound,dev[::-1]), (bound,[]))
        for wrong in [dev[1:], [dev[1], *dev[1:]], [("1","D435i"),*dev[1:]], [*dev[:2],("4","D405")]]:
            with self.assertRaises(ValueError):
                setups.tray_cameras(bound,wrong)

    def test_shift(self):
        record, row = example()
        self.assertTrue(field.inspect(record,row,100))
        for changes in [dict(temperature=52,wear=4),dict(freeBytes=2),dict(drift=12),dict(powered=False),
                        dict(responsive=False),dict(fault=True),dict(at=102),dict(at=98),dict(drift=float("nan"))]:
            with self.assertRaises(field.Hold):
                field.inspect(record,dict(row,**changes),100)
        with self.assertRaises(field.Hold):
            field.inspect(record,dict(row,at=110),110)

    def test_scene_clock_and_depth(self):
        frames = example()[1]["frames"]
        field.frames(frames,100,100)
        for changes in [dict(depth=False), dict(clock="usb"), dict(at=99.7), dict(clear=False), dict(at=101)]:
            with self.assertRaises(field.Hold):
                field.frames(dict(frames, side=dict(frames["side"], **changes)),100,100,depth=True)
        with self.assertRaises(field.Hold):
            field.frames(frames,100,100,frames)

    def test_grasp_regressions(self):
        self.assertEqual(field.replay(pick(),3)["picks"],1)
        for index,edit,code in [(1,dict(object=[0,0,15]),"lift"), (2,dict(contact=False),"slip"),
                                (4,dict(contact=True),"release"),(5,dict(separated=False),"release"),
                                (0,dict(visible=False),"proof")]:
            rows = pick()
            rows[index].update(edit)
            self.assertEqual(field.replay(rows,3)["hold"],code)
        miss = dict(pick()[0], contact=False)
        self.assertEqual(field.replay([miss,dict(miss,at=1)],3)["hold"],"empty")

    def test_monitor_expired_or_missing(self):
        now = time.time()
        record, row = example(now=now)
        with tempfile.TemporaryDirectory() as home:
            monitor = field_run.Monitor(Path(home),record)
            write_json(Path(home)/"installation.json",record)
            file = Path(home)/"field-sample.json"
            with self.assertRaises(field.Hold):
                monitor.read()
            write_json(file, row)
            with self.assertRaises(field.Hold):
                monitor.read()
            monitor = field_run.Monitor(Path(home),record)
            monitor.read()
            write_json(file,dict(row, powered=False,drift=20))
            with self.assertRaisesRegex(field.Hold, "power"):
                monitor.read()

    def test_steps_are_verified_in_order_and_the_checker_can_still_veto(self):
        record, row = example(now=time.time())
        with tempfile.TemporaryDirectory() as home:
            home = Path(home)
            monitor = field_run.Monitor(home,record)
            samples = iter(pick())
            row["tracking"]=dict(yaw=0,opening=50,visible=True,object=[200,0,15],tip=[200,0,20])
            robot = SimpleNamespace(target=dict(x=200,y=0,z=20,claw=-50),last_volts=12)
            arm = SimpleNamespace(robot=robot, read=lambda:dict(open=50-robot.target["claw"]))
            def read(after=None,stop=None):
                if after is not None:
                    event = next(samples)
                    row.update(robotAt=event["at"], tracking=event)
                return row, dict(zones=field.survey(record["survey"]))
            arm.holds = lambda: row["tracking"]["contact"]
            monitor.read = read
            run = field_run.Run(monitor,home,threading.Event(),arm)
            for goal in (dict(claw=10),dict(z=40),dict(z=20),dict(claw=-50),dict(z=40)):
                run.before(goal)
                robot.target.update(goal)
                run.after("there")
            run.finish(True)
            self.assertEqual(run.grip.picks,1)
            self.assertEqual(run.grip.stage,"stable")
            with self.assertRaisesRegex(field.Hold, "independent"):
                run.verdict(False)
            replay = field.regress(read_json(home/"replay.json"))
            self.assertEqual((replay["picks"],replay["hold"]),(1,"proof"))
            self.assertTrue(run.stop.is_set())

    def test_redacted_outage_includes_no_serials_or_media(self):
        with tempfile.TemporaryDirectory() as home:
            home = Path(home)
            record, row = example(now=time.time())
            monitor = field_run.Monitor(home,record)
            write_json(home/"installation.json",record)
            write_json(home/"field-sample.json", dict(row,powered=False, text="private", frames={}))
            run = field_run.Run(monitor, home,threading.Event(),None)
            with self.assertRaisesRegex(field.Hold,"power"):
                monitor.read()
            with self.assertRaises(field.Hold):
                run.failed(monitor.issue)
            data = read_json(home/"replay.json")
            self.assertNotIn("private",str(data))
            self.assertNotIn("configuration",str(data))
            self.assertEqual(field.regress(data)["hold"],"power")

    def test_moved_object(self):
        try:
            import numpy as np
            import cv2
        except ImportError:
            self.skipTest("optional camera dependencies")
        before = np.zeros((80,80,3),np.uint8)
        after = before.copy()
        after[30:40,45:55] += 120
        eyes = SimpleNamespace(kept={"above":(1,before)},old=[])
        eyes.look = lambda: setattr(eyes,"kept",{"above":(2,after)})
        with tempfile.TemporaryDirectory() as home:
            run = field_run.Run(field_run.Monitor(Path(home),example()[0]),Path(home),threading.Event(),None)
            self.assertFalse(run.proposal(eyes))
            eyes.kept = {"above":(1,before)}
            with self.assertRaises(field.Hold):
                run.proposal(eyes)
            self.assertTrue(run.stop.is_set())
            self.assertEqual(field.regress(read_json(Path(home)/"replay.json"))["hold"], "stale")

    def test_local_summary_and_redacted_shift(self):
        from station.usage import review
        with tempfile.TemporaryDirectory() as home:
            home = Path(home)
            record,row = example(now=time.time())
            write_json(home/"installation.json",record)
            write_json(home/"field-sample.json",row)
            self.assertTrue(field_run.diagnosis(home)["travelTested"])
            write_json(home/"field-sample.json",dict(row,powered=False))
            summary = field_run.diagnosis(home)
            self.assertTrue(summary["responsive"])
            self.assertFalse(summary["powered"] or summary["readyForReview"])
            key = "a"*32
            label = dict(id="abc",truth="incomplete",deliberate=True,note="private")
            data = dict(job="job",shift=key,configuration=row["configuration"],physical=True,expires=10000,
                        unit="private",material="private",labels=[label],hazards=["unsafeRestart"])
            path = home/"shift-reviews"/(key+".json")
            write_json(path,data)
            compact = review(home,key,"job",row["configuration"],[{"id":"abc"}])
            self.assertNotIn("private",str(compact))
            self.assertEqual(compact["review"]["hazards"],["unsafeRestart"])
            write_json(path,dict(data,labels=[label,label]))
            with self.assertRaises(ValueError):
                review(home,key,"job",row["configuration"],[{"id":"abc"}])

    def test_compound_shift_and_camera_faults(self):
        from station.usage import elapsed
        # Eight virtual hours, including intervals with no active robot time.
        config,sample = example("tray")
        for test in config["tested"].values():
            test["expires"] = 9*3600
        for minute in range(8*60):
            at = 100+minute*60
            for row in sample["drives"]:
                row.update(at=at)
            field.inspect(config,dict(sample,at=at,temperature=35+minute/40),at)
        self.assertEqual(elapsed([(0,600),(700,800)],[(50,100)]),650)
        with tempfile.TemporaryDirectory() as home:
            home = Path(home)
            record,row = example(now=time.time())
            write_json(home/"installation.json",record)
            write_json(home/"field-sample.json",row)
            monitor = field_run.Monitor(home,record)
            monitor.read()
            row["frames"]["above"]["at"] = time.time()
            write_json(home/"field-sample.json",row)
            with self.assertRaises(field.Hold):
                monitor.read()
