"""Raw exposures and telemetry through the live reader. All inputs are synthetic."""
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from station import field, field_run
from station.files import read_json, write_json
from tests.test_field import example
from tests.test_stereo import configuration, cv2

if cv2:
    import numpy as np
    from station import field_sensor


def plate(x,y,z):
    return [[x+u,y+v,z] for u,v in ((-10,-10),(10,-10),(10,10),(-10,10))]


def rig():
    spec = configuration()
    spec.pop("tool")
    spec.update(kind="stereo-aruco-v1", baseRotation=spec["rotation"], baseOriginMm=[-130,0,480],
                minContrast=2, wristSize=[1280,720], leverMm=350, maxDriftMm=2, padBelowCenterMm=5,
                base=dict(marker=3, pointsMm=plate(100,-60,0)),
                table=dict(marker=4, pointsMm=plate(100,60,0)),
                left=dict(marker=5, pointsMm=plate(0,-40,-20)),
                right=dict(marker=6, pointsMm=plate(0,-40,-20)),
                part=dict(marker=7, pointsMm=plate(0,0,-15)))
    return spec


def exposures(t, pts, seq=1, *, lift=0, raised=None, gap=50, shift=0, table=0, hidden=None,
              rotate=False, duplicate=False, glare=False):
    """Pinhole projection independent of the recovery code, no motion or model input."""
    # Moving the contact point and part independently makes a false grip observable.
    if raised is None:
        raised = lift
    labels = [(3,-30,-60,0),(4,-30,60,table),(5,70-gap/2,-40,lift),(6,70+gap/2,-40,lift),(7,70,0,raised)]
    if duplicate:
        labels.append((7,70,60,raised))
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    batch = {}
    for i, (name, dx) in enumerate((("above",0), ("side",-120), ("wrist",10))):
        canvas = np.full((720,1280),242,np.uint8)
        for tag,x,y,z in labels:
            if hidden == tag or (glare and name == "wrist"):
                continue
            scale = 1200/(480+z)
            u,v = int(640.5+scale*(x+dx+shift)), int(360.5+scale*y)
            d = round(scale*10)
            image = cv2.aruco.generateImageMarker(dictionary,tag,d*2)
            canvas[v-d:v+d,u-d:u+d] = np.rot90(image) if rotate and tag == 7 else image
        canvas[4:18,4:18] = seq*12 + i*15
        jpeg = cv2.imencode(".jpg",canvas,[cv2.IMWRITE_JPEG_QUALITY,98])[1].tobytes()
        meta = dict(id=name, width=1280, height=720, bytes=len(jpeg), utc=t, sample_pts_seconds=pts)
        batch[name] = meta,jpeg
    return batch


def readers(batch):
    def camera(name):
        feed = SimpleNamespace(closed=threading.Event(), config={"it":name}, current=lambda:{"it":batch[name]})
        return SimpleNamespace(feed=feed)
    return SimpleNamespace(lock=threading.Lock(), called={n+"0":n for n in batch},
                           open={n+"0":camera(n) for n in batch})


@unittest.skipUnless(cv2,"optional OpenCV instrument")
class Sensor(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.record,self.row = example(now=100)
        self.record["survey"]["instrument"] = rig()
        self.row["configuration"] = field.binding(self.record)
        del self.row["cameras"], self.row["frames"]
        for check in self.record["tested"].values():
            check["configuration"] = self.row["configuration"]
        write_json(self.home/"installation.json",self.record)
        self.path = self.home/"field-sample.json"
        write_json(self.path,self.row)
        self.batch = exposures(99.99,9.99)
        self.eyes = readers(self.batch)
        clock = patch.object(time,"time",return_value=100.)
        monotonic = patch.object(time,"monotonic",return_value=10.)
        self.clock, self.monotonic = clock.start(), monotonic.start()
        self.addCleanup(clock.stop)
        self.addCleanup(monotonic.stop)
        self.monitor = field_run.Monitor(self.home,self.record,self.eyes)

    def advance(self,i,**options):
        self.clock.return_value, self.monotonic.return_value = 100+i, 10+i
        self.batch.update(exposures(99.99+i,9.99+i,seq=i+1,**options))
        self.row.update(at=100+i,robotAt=100+i)
        write_json(self.path,self.row)

    def test_native_pipe_and_exposure_time(self):
        def stream():
            yield json.dumps(self.row)
            row,_ = self.monitor.read()
            self.assertEqual(row,self.monitor.read()[0])
            self.assertAlmostEqual(row["frames"]["side"]["at"],99.99)
            track = row["tracking"]
            np.testing.assert_allclose(track["object"],[200,0,15],atol=.4)
            np.testing.assert_allclose(track["tip"],[200,0,20],atol=.4)
            self.assertAlmostEqual(track["opening"],50,delta=.3)
            self.assertGreater(field.closing_margin(self.record["survey"],row,dict(x=200,y=0,z=20),["center"]),0)
            self.advance(1,rotate=True)
            self.assertAlmostEqual(abs(self.monitor.read()[0]["tracking"]["yaw"]),90,delta=.5)
        field_run.capture(self.home,stream())
        self.assertFalse(read_json(self.path)["connected"])
        with self.assertRaises(field.Hold):
            self.monitor.read()

    def test_contact_lift_retention_release_and_retreat(self):
        grip = field.Grip(3)
        for i,(action,gap,lift,raised,stage) in enumerate([
            ("close",30,0,0,"contact"),("travel",30,20,20,"lifted"),("travel",30,20,20,"retained"),
            ("travel",30,0,0,"retained"),("release",50,0,0,"released"),("travel",50,20,0,"stable")],1):
            self.advance(i,gap=gap,lift=lift,raised=raised)
            row,_ = self.monitor.read()
            self.assertEqual(grip.observe(dict(row["tracking"],action=action,at=row["robotAt"],contact=i<5)), stage)
        self.assertEqual(grip.picks,1)

    def test_false_contact_and_mid_transfer_loss(self):
        for first in (True,False):
            grip = field.Grip(3)
            for i in range(1,3 if first else 5):
                self.advance(i,gap=30,lift=0 if i==1 else 20,raised=0 if first or i in (1,4) else 20)
                row,_ = field_run.Monitor(self.home,self.record,self.eyes).read()
                event = dict(row["tracking"],action="close" if i==1 else "travel",contact=True,at=i)
                if i == (2 if first else 4):
                    with self.assertRaises(field.Hold) as caught:
                        grip.observe(event)
                    self.assertEqual(caught.exception.code,"lift" if first else "slip")
                else:
                    grip.observe(event)

    def test_camera_and_table_moves_missing_or_ambiguous_evidence(self):
        for options in (dict(shift=6),dict(table=20),dict(hidden=7),dict(duplicate=True),dict(glare=True)):
            with self.subTest(options=options), self.assertRaises(field.Hold):
                self.advance(1,**options)
                field_run.Monitor(self.home,self.record,self.eyes).read()

    def test_no_precomputed_fallback(self):
        with self.assertRaises(field.Hold):
            field_run.Monitor(self.home,self.record)
        with self.assertRaises(field.Hold):
            field_run.capture(self.home,[json.dumps(dict(self.row,tracking={"visible":True}))])
        write_json(self.path,dict(self.row,tracking={"visible":True}))
        with self.assertRaises(field.Hold):
            self.monitor.read()

    def test_frozen_content_latches_and_ignores_later_restoration(self):
        self.monitor.read()
        frozen = self.batch["side"][1]
        self.advance(1)
        meta,_ = self.batch["side"]
        self.batch["side"] = dict(meta,bytes=len(frozen)),frozen
        with self.assertRaises(field.Hold):
            self.monitor.read()
        self.advance(2)
        with self.assertRaises(field.Hold):
            self.monitor.read()

    def test_clock_jump_device_swap_and_delay(self):
        for diff in (dict(id="above"),dict(sample_pts_seconds=9.70),dict(width=640)):
            self.batch = exposures(99.99,9.99)
            self.batch["side"][0].update(diff)
            with self.assertRaises(field.Hold):
                field_run.Monitor(self.home,self.record,readers(self.batch)).read()
        self.clock.return_value += .2
        with self.assertRaises(field.Hold):
            self.monitor.read()
