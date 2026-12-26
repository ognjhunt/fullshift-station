"""Independent, synthetic camera geometry. Never opens a device."""
import base64
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
import sys
from unittest.mock import patch

from station import optical_feed as reader
from station.nexarm_position import Hold

try:
    import cv2
    import numpy as np
except ImportError:
    if os.environ.get("REQUIRE_OPENCV"):
        raise
    cv2 = None

if cv2:
    from station.stereo import Stereo


def plate(x, y):
    return [[x-30,y-30,0],[x+30,y-30,0],[x+30,y+30,0],[x-30,y+30,0]]


def configuration():
    lens = dict(matrix=[[1200,0,640],[0,1200,360],[0,0,1]], size=[1280,720], distortion=[0]*5)
    return dict(roles=["above","side"], lenses=dict(above=lens,side=lens),
        rotation=[[1,0,0],[0,1,0],[0,0,1]], translationMm=[-120,0,0],
        base=dict(marker=5, pointsMm=plate(-15,-60)), tool=dict(marker=18, pointsMm=plate(0,0)))


def points(x, z, pitch):
    # Projection is independent of the triangulation function. It never consults the controller.
    views = {}
    spec = configuration()
    for name in ("base","tool"):
        model = np.array(spec[name]["pointsMm"],float)
        if name == "tool":
            th = np.deg2rad(pitch)
            a,b = np.cos(th),np.sin(th)
            model = model @ np.array([[a,0,b],[0,1,0],[-b,0,a]]) + [100+x,60,z]
        model[:,2] += 480
        views[name] = {}
        for role, shift in (("above",0), ("side",-120)):
            view = model + [shift,0,0]
            views[name][role] = view[:,:2] / view[:,2,None] * 1200 + [640,360]
    return views


def pictures(x, offset=0):
    views = points(x,0,0)
    spec = configuration()
    result = {}
    for role in spec["roles"]:
        canvas = np.full((720,1280),242, np.uint8)
        for name in views:
            u,v = np.rint(views[name][role][0]).astype(int)
            tag = cv2.aruco.generateImageMarker(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50),
                                               spec[name]["marker"], 150)
            canvas[v:v+150,u:u+150] = tag
        canvas[5:15,5:15] = offset
        result[role] = base64.b64encode(cv2.imencode(".jpg",canvas,[cv2.IMWRITE_JPEG_QUALITY,98])[1]).decode()
    return result


class IsolatedReader(unittest.TestCase):
    def test_worker_accepts_only_complete_native_ready_lines(self):
        for line in (b"ready\n", b"ready\r\n", b" ready\n", b"ready\r\r\n", b"ready"):
            code = f"import sys; sys.stdout.buffer.write({line!r})"
            with self.subTest(line=line), patch.object(
                    reader.workers, "command", return_value=[sys.executable, "-I", "-c", code]):
                if line in (b"ready\n", b"ready\r\n"):
                    worker = reader.StereoWorker(None)
                    worker.close()
                else:
                    with self.assertRaises(Hold):
                        reader.StereoWorker(None)

    def test_silence_and_eof_never_supply_a_measurement(self):
        for done in ("", "import time; time.sleep(10)"):
            code = "print('ready', flush=True); input()\n" + done
            with patch.object(reader.workers, "command", return_value=[sys.executable, "-I", "-c", code]):
                worker = reader.StereoWorker(None)
                self.addCleanup(worker.close)
                with self.assertRaises(Hold):
                    worker.exchange(b"{}", timeout=.2)
                self.assertIsNotNone(worker.process.poll())
                with self.assertRaises(Hold):
                    worker.exchange(b"{}")

    def test_preparation_cannot_extend_the_lifetime_of_a_frame(self):
        observer = reader.BenchObserver.__new__(reader.BenchObserver)
        observer.connection, observer.setup = "connected", "assigned"
        batch = reader.Batch(time.monotonic() - 2, (), {}, {})
        observer.workspace = lambda value: dict(connection=observer.connection, setup=observer.setup,
            at=time.monotonic(), clear=True, empty=True, frames=value.cameras,
            matches={k: True for k in reader.NATIVE})
        with self.assertRaisesRegex(Hold, "live workspace unconfirmed"):
            observer.guard(batch)


@unittest.skipUnless(cv2, "needs the local OpenCV worker")
class Measurement(unittest.TestCase):
    def test_controller_reader_with_real_jpeg_worker_and_synthetic_inputs(self):
        link, setup = "d"*32, "HW-0123456789AB"
        spec = configuration()
        ids = {name:"sim-"+name for name in reader.NATIVE.values()}
        manifest = dict(driver="nexarm",setup=setup,revision="simulated",geometry=spec,
                        cameras={k:dict(id=ids[n],size=[1280,720]) for k,n in reader.NATIVE.items()})
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"optical-profile.json"
            path.write_text(json.dumps(manifest))
            self.assertEqual(reader.read_profile(path,setup), manifest)
            with self.assertRaises(Hold):
                reader.read_profile(path,"HW-000000000000")
            duplicate=path.with_name("alias")
            duplicate.symlink_to(path)
            with self.assertRaises(Hold):
                reader.read_profile(duplicate,setup)
        samples=[]
        for i,x in enumerate([0,0,12,12]):
            images = pictures(x,20*i)
            images["robot"] = pictures(0,100+i*20)["above"]
            samples.append({reader.NATIVE[k]:base64.b64decode(v) for k,v in images.items()})

        class Source:
            changed = threading.Condition()
            closed = threading.Event()
            config = ids
            def current(self,after=0):
                if after:
                    self.frames={name:(dict(id=ids[name],sample_pts_seconds=time.monotonic(),utc=time.time(),
                                            width=1280,height=720),data) for name,data in samples.pop(0).items()}
                return self.frames

        clear = True
        def workspace(batch):
            return dict(clear=clear,empty=True,setup=setup,frames=batch.cameras,at=time.monotonic(),
                        connection=link,matches={k:True for k in reader.NATIVE})
        reader1 = reader.BenchObserver(Source(),manifest,connection=link,setup=setup,workspace=workspace)
        self.assertFalse(reader1.current())
        reader1.capture()
        process = reader1.worker.process
        before = reader1.capture()
        self.assertIs(process, reader1.worker.process)
        self.assertTrue(reader1.current())
        after = reader1.capture()
        travel = reader1.travel(before.cameras,after.cameras)
        self.assertAlmostEqual(travel["x"],12,delta=.25)
        with self.assertRaises(Hold):
            reader1.travel(before.cameras,after.cameras)
        reader1.capture()
        self.assertIsNotNone(process.poll())
        clear = False
        with self.assertRaises(Hold):
            reader1.current()
        self.assertFalse(samples)

    def test_rigid_travel_and_reverse(self):
        camera = Stereo(configuration())
        a = camera.pose(points(0,0,-3.7))
        b = camera.pose(points(12,10,0))
        for axis, expected in dict(x=12, y=0, z=10, pitch=3.7).items():
            self.assertAlmostEqual(camera.travel(a,b)[axis], expected, places=4)
            self.assertAlmostEqual(camera.travel(b,a)[axis], -expected, places=4)

    def test_marker_image_pair(self):
        camera = Stereo(configuration())
        travel = camera.travel(camera.markers(pictures(0)),camera.markers(pictures(12,11)))
        self.assertAlmostEqual(travel["x"],12,delta=.25)
        self.assertAlmostEqual(travel["z"],0,delta=.25)

    def test_wrong_view_missing_scale_and_changed_reference(self):
        camera = Stereo(configuration())
        for broken in ("hidden","swap","nonsensical","drift","duplicate"):
            example = points(0,0,0)
            tool = example["tool"]["side"]
            if broken == "hidden": tool[2] = [-1.,0.]
            if broken == "swap": tool[[0,2]] = tool[[2,0]]
            if broken == "nonsensical": tool[2,0] = np.inf
            if broken == "drift": tool[2,1] += 3
            if broken == "duplicate": tool[0] = tool[1]
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                camera.pose(example)
        for bad in (dict(translationMm=[0]*3),dict(rotation=np.zeros((3,3))),dict(roles=["above"]*2)):
            with self.assertRaises(ValueError):
                Stereo(dict(configuration(),**bad))
        wrong = configuration()
        wrong["translationMm"]=[-100,0,0]
        with self.assertRaises(ValueError):
            Stereo(wrong).pose(points(0,0,0))
        before = camera.pose(points(0,0,0))
        changed = points(12,10,3)
        for role in camera.roles:
            changed["base"][role] += [10,0]
        with self.assertRaises(ValueError):
            camera.travel(before,camera.pose(changed))

    def test_ambiguous_tag_or_different_mode(self):
        for bad in ("duplicated", "missing", "mode"):
            cfg = configuration()
            if bad == "duplicated": cfg["tool"]["marker"] = cfg["base"]["marker"]
            if bad == "missing": cfg["tool"]["marker"] = 19
            if bad == "mode": cfg["lenses"]["above"]["size"] = [1920,1080]
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                Stereo(cfg).markers(pictures(0))
