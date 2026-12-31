"""Projected aligned color and depth only. No controller, SDK or hardware."""
import base64
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from station import field
from .test_field_sensor import cv2, plate, rig
from .field_fixtures import fixture, bind

if cv2:
    import numpy as np
    from station.field_sensor import WorkcellStereo


def instrument(index):
    spec = rig()
    for key in ("rotation", "translationMm", "wristSize"):
        del spec[key]
    lens = dict(matrix=[[600,0,320],[0,600,240],[0,0,1]], size=[640,480], distortion=[0]*5)
    spec.update(kind="aligned-depth-aruco-v1", roles=["above"], lenses=dict(above=lens),
                mmPerUnit=1, maxResidualMm=.4, baseOriginMm=[-165,0,240])
    # 21 mm puts the measured contact inside the surveyed volume (z >= 20).
    for part in ("left", "right"):
        spec[part]["pointsMm"] = plate(0, -40, -21)
    for part in ("left","right","part"):
        spec[part]["marker"] += index * 3
    return spec


def tray():
    record, row = fixture("tray", 100)
    record["observed"]["cameras"]["above"]["mount"] = "fixed"
    record["survey"]["instruments"] = {key: instrument(n) for n,key in enumerate(row["arms"])}
    bind(record, row, 100)
    return record, row


def render(row, seq, gap=50, lift=0, raised=0, dropped=False, bad=False):
    markers = [(3,-65,-60,0), (4,-65,60,0)]
    for n in range(2):
        tag, y = 5+3*n, 80*n
        markers.extend([(tag,35-gap/2,y-40,lift), (tag+1,35+gap/2,y-40,lift),
                        (tag+2,35,y,0 if n == 1 and dropped else raised)])
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    plane = np.full((480,640),242,np.uint8)
    depth = np.zeros_like(plane, dtype="<u2")
    for tag,x,y,z in markers:
        scale = 600/(240+z)
        u,v = round(320+scale*x), round(240+scale*y)
        d = round(scale*10)
        plane[v-d:v+d,u-d:u+d] = cv2.aruco.generateImageMarker(dictionary,tag,2*d)
        depth[v-d:v+d,u-d:u+d] = 240+z
        if tag == 10 and bad:
            depth[v-4:v+4,u-4:u+4] = 0 if bad == "missing" else 275
    # Distinguish sequential synthetic exposures even when held still.
    plane[5:18,5:18] = seq*15
    depth[5:18,5:18] = 600 + seq
    jpg = cv2.imencode(".jpg", plane, [cv2.IMWRITE_JPEG_QUALITY,98])[1]
    row["images"] = dict(above=base64.b64encode(jpg).decode())
    row["depths"] = dict(above=dict(sensor="above", at=row["robotAt"], id=seq,
                                    z16=base64.b64encode(depth).decode()))


@skipUnless(cv2, "OpenCV instrument")
class Depth(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.record, self.row = tray()
        render(self.row, 1)

    def test_both_hands_from_one_overhead_view(self):
        reader = WorkcellStereo(self.record, self.home)
        reader.observe(self.row)
        self.assertNotIn("depths", self.row)
        self.assertNotIn("images", self.row)
        for i, hand in enumerate(("left", "right")):
            track = self.row["hands"][hand]
            self.assertAlmostEqual(track["object"][1], i*80, delta=1)
            self.assertAlmostEqual(track["opening"], 50, delta=1)

    def test_bad_depth_cannot_be_replaced_with_color_or_reported_pose(self):
        for change in (dict(at=99), dict(at=101), dict(id=0), dict(sensor="wrist"),
                       dict(z16="missing"), dict(z16=None)):
            row = deepcopy(self.row)
            row["depths"]["above"].update(change)
            with self.subTest(change=change), self.assertRaises(field.Hold):
                WorkcellStereo(self.record, self.home).observe(row)
        for problem in ("missing", "nonplanar"):
            row = deepcopy(self.row)
            render(row, 1, bad=problem)
            with self.subTest(problem=problem), self.assertRaises(field.Hold):
                WorkcellStereo(self.record, self.home).observe(row)
        del self.row["depths"]
        with self.assertRaises(field.Hold):
            WorkcellStereo(self.record, self.home).observe(self.row)

    def test_frozen_depth_and_unqualified_camera(self):
        reader = WorkcellStereo(self.record, self.home)
        row = deepcopy(self.row)
        reader.observe(row)
        row = deepcopy(self.row)
        render(row, 2)
        row["depths"]["above"].update(at=100.01, z16=self.row["depths"]["above"]["z16"])
        row["frames"]["above"].update(id=2, at=100.01)
        with patch("time.time", return_value=100.01), self.assertRaises(field.Hold):
            reader.observe(row)
        self.record["observed"]["cameras"]["above"]["mount"] = "moving"
        with self.assertRaises(field.Hold):
            WorkcellStereo(self.record, self.home)

    def test_aliasing_two_hands_is_refused(self):
        specs = self.record["survey"]["instruments"]
        specs["right"]["part"]["marker"] = specs["left"]["part"]["marker"]
        with self.assertRaises(field.Hold):
            WorkcellStereo(self.record, self.home)
