"""A cell to practise in: two arms, a table, some things on it and the cameras, all simulated.

Which arms and which cameras is a choice from `station.arms`. The YAMs are the maker's own model, with the maker's
own gains, so they sag, trail and push much like real ones. Of the others `station.arms` says where they come from.
Grip, weight and light are only guesses. A job that works here has shown that the connection, the limits and the
instructions hold together. It has not shown that the job works on real arms.
"""

import io
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .arms import LAYOUTS

GRIP = 40.0  # newtons a finger
SIZE = (640, 480)
COLOURS = {"red": (0.8, 0.12, 0.1, 1), "green": (0.15, 0.55, 0.2, 1), "blue": (0.12, 0.25, 0.75, 1),
           "yellow": (0.9, 0.75, 0.1, 1), "white": (0.9, 0.9, 0.88, 1), "grey": (0.45, 0.47, 0.5, 1)}


class Arm:
    """One simulated arm, as `station.pair` wants it."""

    def __init__(self, cell, side):
        self.cell, self.side = cell, side
        self.lag, self.stuck = cell.arm.lag, cell.arm.stuck

    def read(self):
        return self.cell.read(self.side)

    def send(self, pose):
        self.cell.send(self.side, pose)

    def free(self):
        self.cell.free(self.side)

    def state(self):
        return "simulation"

    def heat(self):
        return None


class Cell:
    """The whole cell. `things` are {name: dict(kind, colour, at=(x, y), ...)}, `cameras` a layout of `station.arms`."""

    def __init__(self, gap, things, *, table=0.0, seed=0, cameras="wrists"):
        import mujoco
        import numpy as np

        self.mujoco, self.np, self.lock = mujoco, np, threading.RLock()
        self.random = np.random.default_rng(seed)
        self.table, self.shut, self.again = table, True, None
        self.arm, self.words, self.sees = gap.arm, LAYOUTS[cameras]["words"], LAYOUTS[cameras]["views"]
        self.cameras = {view: {"on": {"left_camera": "left", "right_camera": "right"}.get(stand) if isinstance(stand, str) else None}
                        for view, (stand, _) in self.sees.items()}  # as `station.eyes` has them
        spec = self._spec(gap, things)
        self.model, self.things = spec.compile(), dict(things)
        self.data = mujoco.MjData(self.model)
        m = self.model
        self.joints = [[m.joint(f"{side}_joint{n}").qposadr[0] for n in range(1, 9)] for side in ("left", "right")]
        self.drives = [[m.actuator(f"{side}_{n}").id for n in range(1, 9)] for side in ("left", "right")]
        self.wide = float(m.joint("left_joint7").range[1])
        self.arms = (Arm(self, 0), Arm(self, 1))
        self.views, self.renderer = tuple(self.sees), None
        self.studio = ThreadPoolExecutor(max_workers=1, thread_name_prefix="practice-pictures")  # it may only draw in one
        for side in (0, 1):
            self.send(side, [*self.arm.home, 1.0])
            self.data.qpos[self.joints[side][:6]] = self.arm.home
            for n in (6, 7):
                self.data.qpos[self.joints[side][n]] = self.wide
        for _ in range(500):  # let everything come to rest
            mujoco.mj_step(m, self.data)
        self._stop, self._thread = threading.Event(), None

    def _spec(self, gap, things):
        mujoco, arm = self.mujoco, gap.arm
        spec = arm.load(gap.gripper)
        spec.option.timestep = 0.002
        spec.option.integrator = mujoco.mjtIntegrator.mjINT_IMPLICITFAST
        spec.option.cone = mujoco.mjtCone.mjCONE_ELLIPTIC
        spec.option.impratio = 10
        spec.visual.global_.offwidth, spec.visual.global_.offheight = SIZE
        spec.visual.headlight.ambient = [0.35] * 3
        spec.visual.headlight.diffuse = [0.45] * 3
        for body in spec.bodies:
            if body.name == "right_base":
                body.pos = gap.right
                turn = math.radians(gap.turn) / 2
                body.quat = [math.cos(turn), 0, 0, math.sin(turn)]
            if body.name.startswith(("left_", "right_")):
                body.gravcomp = 1  # the maker's software carries the arm's own weight, not what it holds
                for shape in body.geoms:
                    if gap.one and body.name.startswith("right_"):  # there is no right arm here
                        shape.contype = shape.conaffinity = 0
                        shape.group = 5
                    if "tip" in body.name:
                        shape.friction, shape.condim = [1.2, 0.02, 0.001], 4
        for side in ("left", "right"):
            for n in range(1, 9):
                drive = spec.add_actuator(name=f"{side}_{n}", target=f"{side}_joint{n}")
                drive.trntype = mujoco.mjtTrn.mjTRN_JOINT
                kp, kd, most = (arm.stiff[n - 1], arm.damp[n - 1], arm.torque[n - 1]) if n < 7 else (800.0, 30.0, GRIP)
                drive.set_to_position(kp=kp, kv=kd)
                drive.forcelimited, drive.forcerange = True, [-most, most]
        world = spec.worldbody
        world.add_light(pos=[0.3, 0.6, 1.6], dir=[0, -0.5, -1], castshadow=True)
        box, plane = mujoco.mjtGeom.mjGEOM_BOX, mujoco.mjtGeom.mjGEOM_PLANE
        middle = gap.right[1] / 2
        world.add_geom(name="table", type=box, pos=[0.3, middle, self.table - 0.02], size=[0.6, 0.75, 0.02],
                       rgba=[0.72, 0.66, 0.56, 1], friction=[0.8, 0.01, 0.001])
        world.add_geom(name="floor", type=plane, pos=[0, 0, self.table - 0.8], size=[4, 4, 0.1], rgba=[0.35, 0.36, 0.38, 1])
        for name, *sides in gap.blocks:
            world.add_geom(name=name, type=box, pos=[(a + b) / 2 for a, b in sides], size=[(b - a) / 2 for a, b in sides], rgba=[0.12, 0.12, 0.13, 1])
        for name, thing in things.items():
            self._thing(world, name, **thing)
        for stand in ("top_camera", "left_camera", "right_camera"):
            for shape in spec.body(stand).geoms:
                shape.group = 5  # the housings would hide the view, so no picture shows them
                if stand not in (used for used, _ in self.sees.values()):
                    shape.contype = shape.conaffinity = 0  # there is none. The check of the distance still leaves room for it
        for view, (stand, fovy) in self.sees.items():
            if isinstance(stand, str):
                # The maker's cameras look along their own third axis, MuJoCo's look the other way.
                spec.body(stand).add_camera(name=view, fovy=fovy, quat=[0, 1, 0, 0])
            else:
                place, back = stand[0], self.np.subtract(*stand)
                side = self.np.cross([0, 0, 1], back)
                eye = world.add_camera(name=view, fovy=fovy, pos=place)
                eye.alt.type, eye.alt.xyaxes = mujoco.mjtOrientation.mjORIENTATION_XYAXES, [*side, *self.np.cross(back, side)]
        return spec

    def _thing(self, world, name, kind, colour, at, size=0.04, turn=0.0, tall=None, grams=30):
        mujoco = self.mujoco
        box, cylinder = mujoco.mjtGeom.mjGEOM_BOX, mujoco.mjtGeom.mjGEOM_CYLINDER
        paint, half = list(COLOURS[colour]), size / 2
        body = world.add_body(name=name, quat=[math.cos(math.radians(turn) / 2), 0, 0, math.sin(math.radians(turn) / 2)])
        rub = dict(friction=[1.0, 0.01, 0.001], condim=4, rgba=paint)
        if kind == "tray":  # `size` is its length, `tall` the height of its rim
            rim, wide = tall or 0.03, size * 0.7
            body.pos = [*at, self.table]
            body.add_geom(type=box, pos=[0, 0, 0.003], size=[wide / 2, half, 0.003], **rub)
            for x, y, a, b in ((wide / 2, 0, 0.003, half), (-wide / 2, 0, 0.003, half),
                               (0, half, wide / 2, 0.003), (0, -half, wide / 2, 0.003)):
                body.add_geom(type=box, pos=[x, y, rim / 2], size=[a, b, rim / 2], **rub)
            return  # it is fixed to the table
        up = (tall or size) / 2
        body.pos = [*at, self.table + up + 0.001]
        body.add_freejoint()
        shape = dict(type=cylinder, size=[half, up, 0]) if kind == "can" else dict(type=box, size=[half, half, up])
        body.add_geom(mass=grams / 1000, **shape, **rub)

    # ------------------------------------------------------------ the arms

    def read(self, side):
        with self.lock:
            q = [float(self.data.qpos[k]) for k in self.joints[side]]
        return q[:6] + [(q[6] + q[7]) / (2 * self.wide)]

    def send(self, side, pose):
        with self.lock:
            for drive, value in zip(self.drives[side], [*pose[:6], pose[6] * self.wide, pose[6] * self.wide]):
                self.data.ctrl[drive] = value

    def free(self, side):
        """Nobody can take a simulated arm by the hand, so it folds itself."""
        with self.lock:
            for place, value in zip(self.joints[side], [0.0] * 6 + [self.wide] * 2):
                self.data.qpos[place] = value
        self.send(side, [0, 0, 0, 0, 0, 0, 1.0])

    # ------------------------------------------------------------ time

    def step(self, seconds):
        with self.lock:
            for _ in range(round(seconds / 0.002)):
                self.mujoco.mj_step(self.model, self.data)

    def run(self):
        """Let time pass by itself, as fast as the clock on the wall."""
        def loop():
            done = time.monotonic()
            while not self._stop.is_set():
                behind = min(time.monotonic() - done, 0.1)
                done = time.monotonic()
                self.step(max(behind, 0.002))
                time.sleep(0.004)
        self._thread = threading.Thread(target=loop, name="practice", daemon=True)
        self._thread.start()
        return self

    def close(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        self.studio.submit(lambda: self.renderer and self.renderer.close()).result()
        self.studio.shutdown()

    # ------------------------------------------------------------ the cameras

    def look(self):
        """A new JPEG of every camera. `spot` then tells where in the cell a point of these pictures is."""
        return self.studio.submit(self._draw).result()

    def spot(self, view, x, y):
        """The place that a camera sees at this pixel of its newest picture, or None."""
        return self.studio.submit(self._spot, view, int(x), int(y)).result()

    def alive(self):
        """What `station.pair` asks before each movement. No camera can stick here, so nothing is drawn for it."""
        now = time.monotonic()
        return now, {view: f"{view} {now}".encode() for view in self.views}

    def _draw(self):
        # Drawn from a copy, so that the arms never wait for a camera.
        if self.renderer is None:
            self.renderer = self.mujoco.Renderer(self.model, SIZE[1], SIZE[0])
            self.option = self.mujoco.MjvOption()
            self.option.sitegroup[:] = 0
            self.option.geomgroup[5] = 0
        self.seen, self.depths = self.mujoco.MjData(self.model), {}
        with self.lock:
            self.seen.qpos[:] = self.data.qpos
        self.mujoco.mj_forward(self.model, self.seen)
        return {view: self._jpeg(self._view(view)) for view in self.views}

    def _view(self, view):
        self.renderer.update_scene(self.seen, camera=view, scene_option=self.option)
        return self.renderer.render().copy()

    def _spot(self, view, x, y):
        if not self.renderer or not (0 <= x < SIZE[0] and 0 <= y < SIZE[1]):
            return None
        if view not in self.depths:
            self.renderer.enable_depth_rendering()
            try:
                self.depths[view] = self._view(view)
            finally:
                self.renderer.disable_depth_rendering()
        far = float(self.depths[view][y, x])
        lens = self.seen.camera(view)
        focal = SIZE[1] / 2 / math.tan(math.radians(self.model.camera(view).fovy[0]) / 2)
        ray = self.np.array([(x + 0.5 - SIZE[0] / 2) / focal, (SIZE[1] / 2 - y - 0.5) / focal, -1.0])
        return tuple(float(v) for v in lens.xpos + lens.xmat.reshape(3, 3) @ ray * far) if far < 3 else None

    def _jpeg(self, picture):
        from PIL import Image

        grain = self.random.normal(0, 2, picture.shape)  # like a real camera
        out = io.BytesIO()
        Image.fromarray(self.np.clip(picture + grain, 0, 255).astype("uint8")).save(out, "JPEG", quality=85)
        return out.getvalue()

    def peek(self, view):
        """One picture as things are now, without a change to what `spot` answers about."""
        def draw():
            kept = getattr(self, "seen", None), getattr(self, "depths", None)
            if self.renderer is None:
                self._draw()
                kept = self.seen, self.depths
            self.seen = self.mujoco.MjData(self.model)
            with self.lock:
                self.seen.qpos[:] = self.data.qpos
            try:
                self.mujoco.mj_kinematics(self.model, self.seen)
                self.mujoco.mj_camlight(self.model, self.seen)
                return self._jpeg(self._view(view))
            finally:
                self.seen, self.depths = kept
        return self.studio.submit(draw).result()

    # ------------------------------------------------------------ the truth, which no robot tells

    def where(self, name):
        with self.lock:
            return tuple(float(x) for x in self.data.body(name).xpos)

    def reset(self):
        """Everything back on the table, somewhere else if `again` says where."""
        new = self.again() if self.again else self.things
        with self.lock:
            for name, thing in new.items():
                if thing["kind"] != "tray":
                    k, half = self.model.joint(self.model.body(name).jntadr[0]).qposadr[0], math.radians(thing.get("turn", 0)) / 2
                    up = (thing.get("tall") or thing.get("size", 0.04)) / 2
                    self.data.qpos[k : k + 7] = [*thing["at"], self.table + up + 0.001, math.cos(half), 0, 0, math.sin(half)]
                    v = self.model.joint(self.model.body(name).jntadr[0]).dofadr[0]
                    self.data.qvel[v : v + 6] = 0

    def judge(self):
        """Which things lie in the tray, by the simulation itself."""
        tray = next((t for t in self.things.values() if t["kind"] == "tray"), None)
        if tray is None:
            return None
        lies = {name: self.where(name) for name, thing in self.things.items() if thing["kind"] != "tray"}
        return {name: abs(x - tray["at"][0]) < tray["size"] * 0.35 and abs(y - tray["at"][1]) < tray["size"] / 2 and z < self.table + 0.07
                for name, (x, y, z) in lies.items()}
