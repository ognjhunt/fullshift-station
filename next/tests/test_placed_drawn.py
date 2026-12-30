"""The look at the cameras before a try, with rendered pictures of the maker's own arm models at 640 x 480: arms that somebody folded a little
differently, other light and things that lie elsewhere are no news, and a camera that was pushed is. Needs i2rt, mujoco, OpenCV and something
to draw with (MUJOCO_GL=egl). On a computer without a graphics card each look takes some seconds."""

import math
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

try:
    import cv2  # noqa: F401
    import i2rt  # noqa: F401
    import mujoco
    import numpy as np

    mujoco.Renderer(mujoco.MjModel.from_xml_string("<mujoco/>"), 8, 8).close()
except Exception:
    raise unittest.SkipTest("Needs i2rt, mujoco, OpenCV and something to draw with") from None

from station import eyes, health, placed
from station.arms import YAM
from station.practice import SIZE, Cell
from station.yam import Gap, Reach

THINGS = {"red block": dict(kind="block", colour="red", at=(0.35, -0.08), turn=15), "tray": dict(kind="tray", colour="white", at=(0.36, -0.32), size=0.24)}
WIDE, TALL = SIZE


class Drawn(eyes.Eyes):
    """Three cameras that measure distance. `moved` = {view: (metres in the camera's own mount, axis, degrees)}, `light` how bright it is."""

    def __init__(self, cell, reach):
        self.np, self.reach, self.cell, self.table, self.views, self.kept = np, reach, cell, 0.0, cell.views, {}
        self.read, self.lock, self.moved, self.light = lambda: cell.read(0) + cell.read(1), threading.Lock(), {}, 1.0
        self.random, self.pen, self.option = np.random.default_rng(1), mujoco.Renderer(cell.model, TALL, WIDE), mujoco.MjvOption()
        self.option.sitegroup[:], self.option.geomgroup[5] = 0, 0
        self.cameras = {"above": {}, "wrist": {"on": "left"}, "wrist2": {"on": "right"}}
        mujoco.mj_forward(cell.model, cell.data)
        lens = cell.data.camera("above")
        self.cameras["above"]["measured"] = np.hstack([lens.xmat.reshape(3, 3) * [1, -1, -1], lens.xpos[:, None]]).tolist()

    def tells(self, view):
        return True

    @property
    def newest(self):
        model, data, found = self.cell.model, self.cell.data, {}
        for view in self.views:
            one = model.camera(view)
            was = one.pos.copy(), one.quat.copy()
            by, axis, degrees = self.moved.get(view, ((0, 0, 0), (0, 0, 1), 0))
            turn = np.zeros(4)
            mujoco.mju_axisAngle2Quat(turn, np.array(axis, float), math.radians(degrees))
            mujoco.mju_mulQuat(one.quat, was[1], turn)
            one.pos[:] = was[0] + by
            mujoco.mj_forward(model, data)
            self.pen.update_scene(data, camera=view, scene_option=self.option)
            colour = np.clip(self.pen.render() * self.light + self.random.normal(0, 2, (TALL, WIDE, 3)), 0, 255).astype(np.uint8)
            self.pen.enable_depth_rendering()
            far = self.pen.render().astype(float) * self.random.normal(1, 0.01, (TALL, WIDE))
            self.pen.disable_depth_rendering()
            one.pos[:], one.quat[:] = was
            focal = TALL / 2 / math.tan(math.radians(one.fovy[0]) / 2)
            found[view] = time.monotonic(), colour, far, (focal, focal, WIDE / 2 - 0.5, TALL / 2 - 0.5)
        mujoco.mj_forward(model, data)
        return found

    def look(self, wait=1.0):
        shots = self.newest
        self.kept = {view: (*shot, self.read()) for view, shot in shots.items()}
        return {view: eyes._jpeg(shot[1]) for view, shot in shots.items()}


class Rendered(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gap = Gap(gap=0.05, room=YAM.room)
        cls.reach, cls.cell = Reach(cls.gap), Cell(cls.gap, THINGS)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.random, self.pictures = np.random.default_rng(2), Path(folder.name)
        self.fold(0)
        self.eyes = Drawn(self.cell, self.reach)
        self.addCleanup(self.eyes.pen.close)
        first = self.eyes.look()
        (self.pictures / "above.jpg").write_bytes(first["above"])
        mine = SimpleNamespace(pictures=self.pictures, rows=[], kept=dict(stood={"above": health._stood(self.eyes, "above")}, lay={"above": self.eyes.read()}))
        self.robot = mine.robot = SimpleNamespace(eyes=self.eyes, reach=self.reach, apart=self.gap, right=self.gap.right, health=mine)
        mine._millimetres = lambda view, shift: health.Health._millimetres(mine, view, shift)
        found, self.kept = placed.look(self.robot, {}, self.pictures)
        self.assertEqual(found, [])

    def fold(self, far):
        """As a person folds them: shoulder and elbow against their stops, everything else by eye."""
        for joints in self.cell.joints:
            for n, place in enumerate(joints[:6]):
                self.cell.data.qpos[place] = far * self.random.uniform(0 if n in (1, 2) else -1, 1)

    def look(self):
        return placed.look(self.robot, self.kept, self.pictures)[0] + placed.odd(self.eyes, self.reach, self.gap)

    def test_folded_arms_and_other_light_are_no_news(self):
        for far, light in ((0.05, 1.0), (0.1, 0.5), (0.15, 1.2), (0.2, 0.8)):
            self.fold(far)
            self.eyes.light = light
            self.assertEqual(self.look(), [], (far, light))

    def test_a_camera_that_was_pushed_or_turned_is_found(self):
        for view, moved in (("above", ((0.04, 0, 0), (0, 0, 1), 0)), ("above", ((0, 0, 0), (1, 0, 0), -3)), ("above", ((0, 0, 0), (0, 0, 1), 4)), ("wrist2", ((0, 0, 0), (1, 0, 0), -12))):
            self.eyes.moved = {view: moved}
            found = self.look()
            self.assertIn("has moved", found[0][0], (view, moved))
            self.assertTrue(found[0][2])

    def test_also_after_somebody_has_folded_the_arms(self):
        self.fold(0.12)
        self.eyes.moved = {"above": ((0, 0.06, 0), (0, 0, 1), 0)}
        self.assertIn("camera above has moved", self.look()[0][0])


if __name__ == "__main__":
    unittest.main()
