"""Same independent evidence contract across the public profiles, never a device."""
import base64
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from station import equipment, field, field_run, setups
from station.files import read_json, write_json
from .field_fixtures import fixture, bind
from .test_field import pick
from .test_field_sensor import cv2, exposures, rig


class Fleet(unittest.TestCase):
    def test_all_catalogued_profiles_bind_their_own_installation(self):
        self.assertFalse(set(setups.SETUPS)-{"two-yams","own"}-field.PROFILES.keys())
        for kind, kit in field.PROFILES.items():
            with self.subTest(kind=kind):
                capability = equipment.capabilities(kit["driver"],kit["arms"])
                self.assertIn(kind,capability["profiles"])
                self.assertEqual(len(field.draft(kind)["observed"]["arms"]),kit["arms"])
                record,sample = fixture(kind,100)
                status = field.inspect(record,sample,100)
                if not kit["feedback"]:
                    self.assertEqual(status["stage"],"simulated")
                for change in (dict(powered=None),dict(connected=False),dict(at=92),
                               dict(protected=False),dict(fault=True),dict(temperature=97),
                               dict(freeBytes=1),dict(arms=["other"])):
                    with self.assertRaises(field.Hold):
                        field.inspect(record,dict(sample,**change),100)
                if kind != "desk":
                    for change in (dict(healthy=False),dict(following=False),dict(powered=None),
                                   dict(at=99),dict(id="other")):
                        broken = deepcopy(sample)
                        broken["drives"][-1].update(change)
                        with self.assertRaises(field.Hold):
                            field.inspect(record,broken,100)
                record["observed"]["arms"][0]["firmware"] += "-new"
                with self.assertRaises(field.Hold):
                    field.inspect(record,sample,100)

    def test_interrupted_or_unconfirmed_cycles_never_resume(self):
        with TemporaryDirectory() as folder:
            home = Path(folder)
            record,row = fixture("two-openyam",100)
            with patch("time.time",return_value=90):
                a = field_run.Cycle(home,row["configuration"])
                b = field_run.Cycle(home,row["configuration"])
                a.begin("one")
                with self.assertRaises(field.Hold):
                    b.begin("two")
            with self.assertRaises(field.Hold):
                field_run.Cycle(home,row["configuration"])
            rows = [dict(step,at=91+i) for i,step in enumerate(pick())]
            row["proof"] = dict(at=99,attempt="one",agrees=True,independent=True,stable=True,grips=dict(left=rows))
            with patch("time.time",return_value=100):
                with self.assertRaises(field.Hold):
                    a.verify(record,row,"one")
                row["proof"]["grips"]["right"] = rows
                for change in [dict(attempt="old"),dict(agrees=False),dict(independent=False),dict(stable=False)]:
                    with self.assertRaises(field.Hold):
                        a.verify(record,dict(row,proof=dict(row["proof"],**change)),"one")
                a.verify(record,row,"one")
                self.assertFalse(a.path.exists())

    def test_process_only_job_uses_independent_error_without_jaw_readback(self):
        record,row = fixture("ur10e",100)
        record["survey"] = dict(operation="process",zones={k:dict(tolerance=2,uncertainty=.3)
                                                          for k in ("center","edge")})
        bind(record,row,100)
        row["error"] = dict(center=.2,edge=.4)
        self.assertEqual(field.inspect(record,row,100)["stage"],"monitoring")
        row["error"]["edge"] = 1.5
        with self.assertRaises(field.Hold):
            field.inspect(record,row,100)

    @unittest.skipUnless(cv2, "OpenCV stereo measurements")
    def test_existing_camera_owner_can_supply_jpegs_outside_the_desk(self):
        with TemporaryDirectory() as folder, patch("time.time",return_value=100) as clock:
            home = Path(folder)
            record,row = fixture("xarm6",100,("above","side"))
            for camera in record["observed"]["cameras"].values():
                camera["mount"] = "fixed"
                camera["stream"].update(width=1280,height=720)
            record["survey"]["instruments"] = dict(single=rig())
            bind(record,row,100)
            write_json(home/"installation.json",record)
            cycle = field_run.Cycle(home,row["configuration"])
            cycle.begin("test")
            def stream():
                for i,(action,gap,lift,raised) in enumerate([
                        ("approach",50,0,0),("close",30,0,0),("travel",30,20,20),
                        ("travel",30,20,20),("travel",30,0,0),("release",50,0,0),("travel",50,20,0)],1):
                    now = clock.return_value = 100+i/10
                    batch = exposures(now,now,i,gap=gap,lift=lift,raised=raised)
                    images = {r:base64.b64encode(batch[r][1]).decode() for r in ("above","side")}
                    row.update(at=now,robotAt=now,attempt="test",images=images,
                               steps=dict(single=dict(action=action,contact=2<=i<=5)))
                    for frame in row["frames"].values():
                        frame.update(at=now,id=i)
                    row["drives"][0]["at"] = now
                    if i==7:
                        row["proof"] = dict(independent=True,at=now,attempt="test",stable=True,agrees=True)
                    yield json.dumps(row)
                    sample = read_json(home/"field-sample.json")
                    self.assertNotIn("images",sample)
                    self.assertAlmostEqual(sample["hands"]["single"]["opening"],gap,delta=1)
                cycle.verify(record,sample,"test")
            field_run.capture(home,stream())
            self.assertFalse(cycle.path.exists())
