"""Any cameras: what they can tell, how one that stands still is measured, and what happens when one goes away."""

import sys
import time
from importlib.util import find_spec
from types import SimpleNamespace
from unittest.mock import patch

from .bench import unittest

try:
    import numpy as np
    from PIL import Image  # noqa: F401
except ImportError:
    raise unittest.SkipTest("Needs numpy and pillow")

from station import eyes
from station.eyes import Eyes, flat, measure

TURN = np.array([[0.0, -0.866025, 0.5], [-1.0, 0.0, 0.0], [0.0, -0.5, -0.866025]])  # looks ahead and down
PLACE, LENS = np.array([-0.17, -0.3, 0.95]), (600.0, 600.0, 320.0, 240.0)


def pixel(place):
    """Where a point of the cell is in the picture of a camera that stands there."""
    right, down, ahead = TURN.T @ (np.asarray(place) - PLACE)
    return LENS[0] * right / ahead + LENS[2], LENS[1] * down / ahead + LENS[3]


class Camera:
    """One that sees the empty table from there. `far` says whether it measures distance."""

    def __init__(self, far):
        self.far, self.going = far, True
        y, x = np.mgrid[0:480, 0:640]
        rays = np.stack([(x - 320) / 600, (y - 240) / 600, np.ones_like(x, dtype=float)], axis=-1) @ TURN.T
        self.depth = np.where(rays[..., 2] < -0.01, -PLACE[2] / rays[..., 2], 0)

    def read(self):
        time.sleep(0.02)
        if not self.going:
            raise RuntimeError("gone")
        return np.random.randint(0, 255, (480, 640, 3), np.uint8), self.depth if self.far else None, LENS if self.far else None

    def close(self):
        self.going = False


class AnyCamera(unittest.TestCase):
    def make(self, cameras, far=()):
        self.open = {name: Camera(name in far) for name in cameras}
        left = iter(self.open.values())
        with patch.object(eyes, "_open", side_effect=lambda source: next(left)):
            made = Eyes(cameras, SimpleNamespace(frame=lambda pose, body: (PLACE, TURN)), lambda: [0.0] * 14)
        self.addCleanup(made.close)
        return made

    def test_one_plain_camera_is_enough_to_look(self):
        made = self.make({"above": {"source": "/dev/video0"}})
        self.assertEqual((made.views, set(made.look()), made.unmeasured()), (("above",), {"above"}, ["above"]))
        with self.assertRaisesRegex(ValueError, "No camera here can"):
            made.spot("above", 320, 240)
        self.assertIn('`where` does not work in "above"', made.words)

    def test_whether_every_camera_has_sent_something_new(self):
        made = self.make({"above": {"source": "a"}, "side": {"source": "b"}})
        self.assertTrue(made.fresh(time.monotonic() - 1))
        self.assertFalse(made.fresh(time.monotonic() + 1))
        made.alive()
        self.assertIn(made.oldest, made.views)

    def test_a_plain_camera_learns_the_table_from_a_few_clicks(self):
        made = self.make({"hall": {"source": "0", "words": "looks from behind"}, "wrist": {"source": "realsense:1", "on": "left"}}, far=("wrist",))
        made.look()
        corners = [(0.25, 0.1), (0.55, 0.12), (0.52, -0.6), (0.27, -0.55), (0.42, -0.2), (0.33, -0.33)]
        self.assertLess(made.learn("hall", [(pixel((*c, 0)), (*c, 0.0)) for c in corners]), 0.001)
        for place in ((0.3, 0.0, 0.0), (0.5, -0.5, 0.0)):
            self.assertTrue(np.allclose(made.spot("hall", *pixel(place)), place, atol=0.002))
        self.assertEqual(made.unmeasured(), [])
        self.assertIn('"hall" looks from behind.', made.words)
        self.assertIn("nearer to the camera", made.words)
        with self.assertRaisesRegex(ValueError, "do not fit together"):
            made.learn("hall", [(pixel((*c, 0)), (c[0], c[1] + 0.1 * (n == 0), 0.0)) for n, c in enumerate(corners)])
        with self.assertRaisesRegex(ValueError, "do not fit together"):  # one wrong click, which is no wrong side
            made.learn("hall", [((120, 280) if n == 2 else pixel((*c, 0)), (*c, 0.0)) for n, c in enumerate(corners)])
        with self.assertRaisesRegex(ValueError, "under the table"):  # all of them typed on the wrong side
            made.learn("hall", [(pixel((*c, 0)), (c[0], -c[1], 0.0)) for c in corners])
        with self.assertRaisesRegex(ValueError, "one line"):
            made.learn("hall", [((x, 100), (x / 1000, 0.0, 0.0)) for x in (100, 200, 300, 400, 500)])
        with self.assertRaisesRegex(ValueError, "stands still"):
            made.learn("wrist", [])

    def test_what_the_robot_found_out_counts(self):
        """`station.knowing` gives each camera its place, in the cell or on its hand, and a still one its lens too."""
        still, sits = np.c_[TURN, PLACE].tolist(), np.c_[np.eye(3), [0.01, 0, 0]].tolist()
        made = self.make({"hall": {"source": "0", "measured": still, "lens": [600.0, 320.0, 240.0, 0.0]},
                          "wrist": {"source": "realsense:1", "on": "left", "measured": sits}}, far=("wrist",))
        made.look()
        self.assertTrue(np.allclose(made.spot("hall", *pixel((0.4, -0.2, 0.0))), (0.4, -0.2, 0.0), atol=1e-6))
        self.assertIsNone(made.spot("hall", 700, 1))
        self.assertTrue(np.allclose(made.spot("wrist", 320, 240), PLACE + TURN @ [0.01, 0, -PLACE[2] / TURN[2, 2]], atol=0.004))
        self.assertTrue(np.allclose(made.stands("wrist")[0], PLACE + TURN[:, 0] * 0.01))
        self.assertEqual((made.rough("hall"), made.rough("wrist"), made.unmeasured()), (True, False, []))
        self.assertIn("can be a few centimetres off", made.words)
        alone = self.make({"hall": {"source": "0", "measured": still, "lens": [600.0, 320.0, 240.0, 0.0]}})
        self.assertIn("small steps", alone.words)
        with self.assertRaisesRegex(ValueError, "Nobody knows yet"):
            self.make({"hall": {"source": "0"}}).stands("hall")

    @unittest.skipUnless(find_spec("cv2"), "Needs OpenCV")
    def test_a_camera_that_somebody_moved_is_noticed(self):
        marks = np.kron(np.random.default_rng(4).integers(30, 220, (60, 80, 3)), np.ones((8, 8, 1))).astype(np.uint8)
        still = dict(measured=np.c_[TURN, PLACE].tolist(), lens=[600.0, 320.0, 240.0, 0.0])
        made, shown = self.make({"hall": {"source": "0", **still}, "wrist": {"source": "realsense:1", "on": "left"}}), [marks]
        self.open["hall"].read = lambda: (time.sleep(0.02), (np.clip(shown[0] + np.random.normal(0, 2, marks.shape), 0, 255).astype(np.uint8), None, None))[1]
        time.sleep(0.2)
        self.assertEqual(set(made.remember()), {"hall"})
        thing = marks.copy()
        thing[100:200, 300:420] = 90
        for now, moved in ((marks, False), (thing, False), (marks // 2, False), (marks // 100, False), (np.roll(marks, 24, axis=1), True), (marks[::-1], True)):
            shown[0] = now
            for _ in range(2):  # the next picture may have been begun before
                before = made.newest["hall"][0]
                while made.newest["hall"][0] == before:
                    time.sleep(0.01)
            self.assertEqual(bool(made.moved()), moved)

    def test_a_camera_that_measures_distance_tells_places_by_itself(self):
        made = self.make({"wrist": {"source": "realsense:1", "on": "left"}, "above": {"source": "realsense:2"}}, far=("wrist", "above"))
        made.look()
        self.assertTrue(np.allclose(made.spot("wrist", *pixel((0.4, -0.2, 0.0))), (0.4, -0.2, 0.0), atol=0.004))
        self.assertIsNone(made.spot("wrist", 700, 1))
        with self.assertRaisesRegex(ValueError, 'Use "wrist"'):
            made.spot("above", 320, 240)
        marks = [((0.25, 0.1, 0.0)), (0.5, 0.1, 0.0), (0.5, -0.5, 0.0), (0.25, -0.5, 0.0)]
        self.assertLess(made.learn("above", [(pixel(m), m) for m in marks]), 0.005)
        self.assertTrue(np.allclose(made.spot("above", *pixel((0.4, -0.2, 0.0))), (0.4, -0.2, 0.0), atol=0.005))

    def test_one_too_far_away_for_its_distances_goes_by_the_table(self):
        made = self.make({"above": {"source": "realsense:2"}, "wrist": {"source": "realsense:1", "on": "left"}}, far=("above", "wrist"))
        self.assertNotIn("off", made.words)
        self.open["above"].depth = self.open["above"].depth * (1 + 0.05 * np.sin(np.arange(640) / 40))
        time.sleep(0.2)
        made.look()
        marks = [(0.25, 0.1, 0.0), (0.5, 0.1, 0.0), (0.5, -0.5, 0.0), (0.25, -0.5, 0.0), (0.4, -0.3, 0.0)]
        with self.assertRaisesRegex(ValueError, "do not fit"):  # the table tells nothing about a mark that lies higher
            made.learn("above", [(pixel(m), m) for m in [*marks, (0.3, -0.2, 0.05)]])
        self.assertLess(made.learn("above", [(pixel(m), m) for m in marks]), 0.001)
        self.assertTrue(np.allclose(made.spot("above", *pixel((0.4, -0.2, 0.0))), (0.4, -0.2, 0.0), atol=0.002))
        self.assertIn("ask `where` again in the picture of that hand's own camera", made.words)

    def test_a_look_never_shows_a_hand_that_was_still_on_its_way(self):
        """`where` takes a picture and the arms' pose for the same moment. A camera needs time to hand over a picture."""
        there = [0]

        class Late:
            def read(self):
                shown = there[0]
                time.sleep(0.09)
                return np.full((48, 64, 3), shown, np.uint8), None, None

            def close(self):
                pass
        with unittest.mock.patch.object(eyes, "_open", lambda source: Late()):
            made = eyes.Eyes({"above": {"source": "0"}}, None, lambda: there[0])
        self.addCleanup(made.close)
        for place in range(10, 110, 10):
            there[0] = place
            made.look()
            self.assertEqual(made.kept["above"][1][0, 0, 0], made.kept["above"][4])

    def test_one_that_sticks_grows_old_and_that_stops_the_arms(self):
        made = self.make({"above": {"source": "0"}, "side": {"source": "1"}})
        self.assertLess(time.monotonic() - made.alive()[0], 0.2)
        self.open["side"].going = False
        time.sleep(0.4)
        self.assertGreater(time.monotonic() - made.alive()[0], 0.3)

    def test_what_makes_no_sense_is_refused(self):
        for wrong in ({}, None, {"above": {}}, {"Above!": {"source": "0"}}, {"above": {"source": "0", "at": 1}}, {"a": {"source": "0"}, "b": {"source": "0"}},
                      {"a": {"source": "0", "on": "head"}}):
            with self.assertRaises(ValueError, msg=wrong):
                self.make(wrong if isinstance(wrong, dict) else {})

    def test_the_kinds(self):
        rs, cv2 = SimpleNamespace(), SimpleNamespace(CAP_PROP_BUFFERSIZE=1, CAP_PROP_FOURCC=2, CAP_PROP_FRAME_WIDTH=3, CAP_PROP_FRAME_HEIGHT=4, CAP_DSHOW=5,
                                                      CAP_AVFOUNDATION=6, CAP_V4L2=7, CAP_ANY=0, VideoWriter_fourcc=lambda *_: 8, INTER_AREA=3, resize=lambda p, size, interpolation: p[: size[1], : size[0]])
        opened = []

        class Film:
            def __init__(self, source, how):
                opened.append(source)

            set, isOpened, release = lambda *_: None, lambda self: True, lambda self: None
            read = lambda self: (True, np.dstack([np.full((720, 1280), c, np.uint8) for c in (1, 2, 3)]))
        cv2.VideoCapture = Film
        with patch.dict(sys.modules, cv2=cv2):
            for source, given in (("0", 0), ("/dev/video2", "/dev/video2"), ("rtsp://10.0.0.5/live", "rtsp://10.0.0.5/live")):
                picture, depth, lens = eyes._open(source).read()
                self.assertEqual((picture.shape, picture[0, 0].tolist(), depth, lens), ((480, 853, 3), [3, 2, 1], None, None))
                self.assertEqual(opened[-1], given)
        frame = lambda data: SimpleNamespace(get_data=lambda: data, get_units=lambda: 0.001, profile=SimpleNamespace(
            as_video_stream_profile=lambda: SimpleNamespace(get_intrinsics=lambda: SimpleNamespace(fx=1, fy=2, ppx=3, ppy=4))))
        frames = SimpleNamespace(get_color_frame=lambda: frame(np.zeros((480, 640, 3), np.uint8)), get_depth_frame=lambda: frame(np.full((480, 640), 500, np.uint16)))
        rs = SimpleNamespace(config=lambda: SimpleNamespace(enable_device=lambda s: opened.append(s), enable_stream=lambda *a: None),
                             pipeline=lambda: SimpleNamespace(start=lambda c: None, wait_for_frames=lambda most: frames, stop=lambda: None),
                             stream=SimpleNamespace(color=1, depth=2), format=SimpleNamespace(rgb8=1, z16=2), align=lambda s: SimpleNamespace(process=lambda f: f))
        with patch.dict(sys.modules, pyrealsense2=rs):
            _, depth, lens = eyes._open("realsense:128422271347").read()
        self.assertEqual((opened[-1], float(depth[0, 0]), lens), ("128422271347", 0.5, (1, 2, 3, 4)))
        with self.assertRaisesRegex(ValueError, "cannot be loaded"):
            eyes._open("no_such_module:open")

    def test_the_cameras_of_this_computer_that_give_a_picture(self):
        class Film:
            def __init__(self, source):
                if source not in ("/dev/v4l/by-path/a-index0", "/dev/v4l/by-path/b-index0", "0", "1"):
                    raise ValueError
                self.source = source

            def read(self):
                if self.source in ("/dev/v4l/by-path/b-index0", "0"):
                    raise OSError

            close = lambda self: None
        there = ["/dev/v4l/by-path/a-index0", "/dev/v4l/by-path/a2-index0", "/dev/v4l/by-path/b-index0", "/dev/v4l/by-path/c-index0"]
        with patch.object(eyes, "Video", Film):
            with patch.object(eyes.sys, "platform", "linux"), patch.object(eyes.glob, "glob", lambda pattern: there), \
                    patch.object(eyes.os.path, "realpath", lambda path: path.replace("a2", "a")):
                self.assertEqual(eyes.find(), ["/dev/v4l/by-path/a-index0"])
            with patch.object(eyes.sys, "platform", "win32"):
                self.assertEqual(eyes.find(), ["1"])

    def test_the_sums(self):
        marks = [(0.2, 0.1, 0.0), (0.5, 0.1, 0.0), (0.5, -0.4, 0.0), (0.2, -0.4, 0.05)]
        matrix, worst = measure([((np.array(m) - PLACE) @ TURN, m) for m in marks])
        self.assertTrue(worst < 1e-4 and np.allclose(matrix, np.hstack([TURN, PLACE[:, None]]), atol=1e-3))
        self.assertLess(flat([(pixel((*m[:2], 0)), m[:2]) for m in (*marks, (0.33, -0.1, 0))])[1], 1e-6)
        for few in ([], [((0, 0), (0, 0))] * 3, [(pixel((*m[:2], 0)), m[:2]) for m in marks]):
            with self.assertRaises(ValueError):
                flat(few)


if __name__ == "__main__":
    unittest.main()
