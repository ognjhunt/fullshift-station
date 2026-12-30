"""Everything around Station's program for a real robot, simulated: what is plugged in, who calls, who stands there.

What runs for real: `station.robot` as `python -m station.robot FOLDER` starts it, its page over HTTP, the driver of the
YAM arms with the maker's own software (i2rt 1.4.11, its threads, its gravity compensation, its force limit), the camera
class for RealSense, the wire of the guard, the AI over HTTP and the check-ins with the Office.

What stands in, each at the last step before a cable:

    motors    fourteen. The maker's software gives each one an order and hears where it is. They pull on the arms of
              `station.practice`. One that fails, or hears nothing for 0.4 seconds, lets go, and its arm falls: no brakes
    cameras   three D405s. Their pictures are painted, not photographed: flat colours, without shadows and without
              the arms. Station never looks into a picture, only an AI does. The distances are exact
    guard     the USB plug. An open guard also cuts the motors' power, as README.md asks for
    network   calls to the AI and to the Office fail or get no answer while it is gone
    AI        a small server that finds the red block in the pictures and puts it in the tray, always the same way
    Office    another one, that names the AI and keeps what it is told

What is only guessed: grip, friction, weight and warmth. What is left out: the maker's software measures both grippers
when it starts, by closing and opening them. Here it is told the answer, which saves four seconds.
"""

import base64
import contextlib
import http.client
import io
import json
import math
import os
import re
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import numpy as np

SIDES = ("left", "right")
VIEWS = {"above": "130322270001", "wrist": "130322270002", "wrist2": "130322270003"}
WIDE, TALL, FOCAL = 320, 240, 216.5  # pixels of a painted picture
LOST, STROKE = 0.4, 6.57  # seconds without an order until a motor lets go, and how far the gripper's motor turns
GEAR = STROKE / 0.04695  # radians of the gripper's motor for each metre of a finger
BEAT, FRAME = 0.01, 0.12  # seconds between two rounds of orders, and between two pictures. Both are two or three times as fast in reality
KINDS = ["DM4340"] * 3 + ["DM4310"] * 4
INERTIA, FRICTION = {"DM4340": 0.03, "DM4310": 0.0018}, {"DM4340": 0.3, "DM4310": 0.06}
WEIGHT = (1.0, 1.1, 1.1, 1.2, 1.0, 1.0)  # how much heavier than its model the maker found the arm
HAND = "left"  # the one that the scripted AI works with. `bench.Situation.hand` changes it
THINGS = {"red block": dict(kind="block", colour="red", at=(0.33, -0.08)),
          "tray": dict(kind="tray", colour="white", at=(0.34, -0.26), size=0.2)}
AWAY = {"person": (0.3, 2.5, 0.5), "obstacle": (0.3, 3.5, 0.5)}  # where these two wait until they are put in the way
FOOT = np.array([0.16, 0.17, 0.2])  # what the arms are screwed on
FLOOR = np.array([0.35, 0.36, 0.38]), np.array([0.72, 0.66, 0.56])  # the colours of the floor and of the table


# ---------------------------------------------------------------- the arms

class Motor:
    """One motor. What can be wrong with it is a plain value, to be changed at any moment."""

    def __init__(self, number):
        self.number, self.asked, self.heard = number, (0.0,) * 5, 0.0  # position, speed, kp, kd, torque
        self.angle = self.speed = self.torque = self.turns = 0.0
        self.power, self.code = True, 0  # code: 0 off, 1 on, above that a fault, such as 0xB for too hot
        self.silent = False  # it neither hears nor answers
        self.deaf = False  # it answers, but goes on with the last order
        self.heat = 30.0  # degrees Celsius, as it reports them
        self.off = 0.0  # radians by which it reads wrong, as after a slip
        self.share = 1.0  # the part of its torque that arrives

    def switch(self, on):
        """Power. A motor comes back off, and knows its place within one turn only."""
        if on and not self.power:
            self.code, self.turns = 0, -round(self.angle / math.tau) * math.tau
        self.power = on

    def reads(self):
        return self.angle + self.turns + self.off

    def pull(self):
        """What it does with its last order: a torque, and how much of it goes with its place and its speed."""
        if self.code == 1 and time.monotonic() - self.heard > LOST:
            self.code = 0xD
        if not self.power or self.code != 1:
            return 0.0, 0.0, 0.0
        p, v, kp, kd, torque = self.asked
        return tuple(self.share * x for x in (kp * (p - self.turns - self.off) + kd * v + torque, kp, kd))


class Cable:
    """In place of the maker's `DMSingleMotorCanInterface`: one arm's motors behind one plug."""

    def __init__(self, rig, side):
        self.rig, self.side, self.motors, self.next = rig, side, rig.motors[side], 0.0

    def set_control(self, motor_id, motor_type, pos, vel, kp, kd, torque):
        from i2rt.motor_drivers.utils import FeedbackFrameInfo

        motor = self.motors[motor_id - 1]
        if motor_id == 1:
            time.sleep(max(self.next - time.monotonic(), 0))
            self.next = max(self.next, time.monotonic() - BEAT) + BEAT
        if motor.silent or not motor.power or self.rig.unplugged[self.side]:
            time.sleep(0.3)  # fifteen tries of 20 milliseconds each
            raise AssertionError(f"fail to communicate with the motor {motor_id}")
        motor.heard = time.monotonic()
        if not motor.deaf:
            if motor_id < 7 and kp > 0 and (abs(pos - motor.asked[0]) > 1e-3 or not motor.asked[2]):
                self.rig.ordered[self.side] = motor.heard  # the maker's force limit moves the gripper's orders all the time
            motor.asked = (pos, vel, kp, kd, torque)
        if motor.code != 1:
            raise RuntimeError(f"Motor error detected: motor id: {motor_id}, error: {motor.code:#x}")
        return FeedbackFrameInfo(motor_id, "0x1", "normal", motor.reads(), motor.speed, motor.torque, motor.heat, motor.heat)

    def motor_on(self, motor_id, motor_type):
        motor = self.motors[motor_id - 1]
        if motor.code in (0, 0xD) or motor.code > 1 and motor.heat < 100:
            motor.heard, motor.asked = time.monotonic(), (0.0,) * 5
            motor.code = 1
        return self.set_control(motor_id, motor_type, 0, 0, 0, 0, 0)

    def clean_error(self, motor_id):
        pass

    def try_receive_message(self, *_, **__):
        return None

    def _drain_bus(self, **_):
        return 0

    def close(self):
        pass


def _table(gap, things, seed):
    """The practice cell with real motors' weight and friction, and with a person and an obstacle that wait outside."""
    from station.practice import Cell

    class Table(Cell):
        def _spec(self, gap, things):
            spec, mujoco = super()._spec(gap, things), self.mujoco
            for name in SIDES:
                for n, kind in enumerate(KINDS + ["DM4310"], 1):
                    joint = spec.joint(f"{name}_joint{n}")
                    joint.armature, joint.frictionloss = INERTIA[kind], FRICTION[kind]
                    if n > 6:  # a finger feels the gripper's motor through its gear, and the drag of its slide
                        joint.armature, joint.frictionloss = INERTIA[kind] * GEAR**2 / 2, 0.1 * GEAR
                        joint.damping, joint.solref_limit = [0.01 * GEAR**2, 0, 0], [0.004, 1]
            for name, shape, size in (("person", mujoco.mjtGeom.mjGEOM_CAPSULE, [0.04, 0.15, 0]), ("obstacle", mujoco.mjtGeom.mjGEOM_BOX, [0.04, 0.04, 0.15])):
                body = spec.worldbody.add_body(name=name, mocap=True, pos=AWAY[name])
                body.add_geom(name=name, type=shape, size=size, rgba=[0.55, 0.4, 0.3, 1])
            return spec

    return Table(gap, things, seed=seed)


# ---------------------------------------------------------------- the cameras

class Camera:
    """One camera. `moved` = (metres ahead, to the left, up), degrees: how far it was pushed away from where it was measured."""

    def __init__(self, rig, view):
        self.rig, self.view, self.last, self.at = rig, view, None, 0.0
        self.there = True  # plugged in
        self.frozen = False  # it sends its last picture again and again
        self.moved, self.bare = ((0.0, 0.0, 0.0), 0.0), None
        self.change = lambda colour, far: (colour, far)  # what else happens to its picture, such as darkness or a cloth
        across, down = np.meshgrid((np.arange(WIDE) + 0.5 - WIDE / 2) / FOCAL, (np.arange(TALL) + 0.5 - TALL / 2) / FOCAL)
        self.rays = np.stack([across, down, np.ones_like(across)], axis=2).astype(np.float32)
        self.random = np.random.default_rng([rig.seed, int(VIEWS[view])])
        self.grain = self.random.normal(0, 2, (2 * TALL, 2 * WIDE, 3)).astype(np.float32)

    def stands(self):
        """Where it really is, and its axes: right, down and ahead of it."""
        with self.rig.cell.lock:
            lens = self.rig.cell.data.camera(self.view)
            place, axes = lens.xpos.copy(), lens.xmat.reshape(3, 3) * [1, -1, -1]
        shift, turn = self.moved
        c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
        tilt = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])  # it tips over to the side
        return place + shift, axes @ tilt

    def frame(self, seconds):
        """Its next picture and the distances in it, or None if none comes."""
        until = time.monotonic() + seconds
        while not self.there:
            if time.monotonic() > until:
                return None
            time.sleep(0.02)
        time.sleep(max(self.at + FRAME - time.monotonic(), 0))
        self.at = time.monotonic()
        if not self.frozen or self.last is None:
            colour, far = self.change(*self._paint())
            y, x = self.random.integers(0, (TALL, WIDE))
            self.last = np.clip(colour * 255 + self.grain[y : y + TALL, x : x + WIDE], 0, 255).astype(np.uint8), (far * 10_000).clip(0, 65535).astype(np.uint16)
        return self.last

    def _paint(self):
        place, axes = self.stands()
        where = place.round(5).tobytes() + axes.round(5).tobytes() + self.rig.cell.data.geom_xpos[self.rig.feet].round(5).tobytes() + b"%f" % self.rig.cell.table
        if self.bare is None or self.bare[0] != where:  # the empty table and the feet of the arms, which stand still. Only the camera above looks at them
            self.bare = where, *self._empty(place, axes)
        _, colour, far, rays = self.bare
        colour, far = colour.copy(), far.copy()
        self._boxes(self.rig.shown, place, axes, rays, colour, far)
        return colour, far

    def _empty(self, place, axes):
        cell, rays = self.rig.cell, self.rays @ axes.T.astype(np.float32)
        with np.errstate(divide="ignore", invalid="ignore"):
            far = (cell.table - place[2]) / rays[:, :, 2]
            on = place[:2] + rays[:, :, :2] * far[:, :, None]
        far[~(far > 0)] = 0
        table = (abs(on[:, :, 0] - 0.3) < 0.6) & (abs(on[:, :, 1] + 0.305) < 0.75) & (far > 0)
        colour = np.where(table[:, :, None], FLOOR[1], FLOOR[0])
        if self.view == "above":
            self._boxes(self.rig.feet, place, axes, rays, colour, far)
        return colour, far, rays

    def _boxes(self, geoms, place, axes, rays, colour, far):
        cell = self.rig.cell
        for geom in geoms:
            with cell.lock:
                middle, turn = cell.data.geom_xpos[geom].copy(), cell.data.geom_xmat[geom].reshape(3, 3).copy()
            size, foot = cell.model.geom_size[geom], geom in self.rig.feet
            half = size if cell.model.geom_type[geom] == cell.mujoco.mjtGeom.mjGEOM_BOX else size[[0, 0, 1]]
            if foot:
                middle, half = middle + turn @ cell.model.geom_aabb[geom][:3], cell.model.geom_aabb[geom][3:]
            corners = middle + (np.array(np.meshgrid(*[(-1, 1)] * 3)).reshape(3, 8).T * half) @ turn.T
            seen = (corners - place) @ axes
            if (seen[:, 2] < 0.03).any():
                continue
            x, y = (seen[:, k] / seen[:, 2] * FOCAL + n / 2 for k, n in ((0, WIDE), (1, TALL)))
            box = slice(*np.clip([y.min(), y.max() + 1], 0, TALL).astype(int)), slice(*np.clip([x.min(), x.max() + 1], 0, WIDE).astype(int))
            with np.errstate(divide="ignore", invalid="ignore"):
                start, way = (place - middle) @ turn, rays[box] @ turn
                near, late = np.sort(np.stack([(-half - start) / way, (half - start) / way]), axis=0)
            enters = near.max(axis=2)
            hit = (enters < late.min(axis=2)) & (enters > 0.03) & ((enters < far[box]) | (far[box] == 0))
            shade = np.array([0.8, 0.8, 1.0])[near.argmax(axis=2)]
            far[box] = np.where(hit, enters, far[box])
            paint = FOOT if foot else cell.model.geom_rgba[geom][:3]
            colour[box] = np.where(hit[:, :, None], paint * shade[:, :, None], colour[box])


def _realsense(rig):
    """The few calls of `pyrealsense2` that `station.eyes` and `station.setups` make."""
    class Pipeline:
        def start(self, config):
            self.camera = next((c for c in rig.cameras.values() if VIEWS[c.view] == config.serial and c.there), None)
            if not self.camera:
                raise RuntimeError("No device connected")

        def wait_for_frames(self, most=5000):
            found = self.camera.frame(most / 1000)
            if found is None:
                raise RuntimeError(f"Frame didn't arrive within {most}")
            lens = SimpleNamespace(fx=FOCAL, fy=FOCAL, ppx=WIDE / 2 - 0.5, ppy=TALL / 2 - 0.5)
            shape = SimpleNamespace(as_video_stream_profile=lambda: SimpleNamespace(get_intrinsics=lambda: lens))
            colour, depth = (SimpleNamespace(get_data=lambda one=one: one, get_units=lambda: 0.0001, profile=shape) for one in found)
            return SimpleNamespace(get_color_frame=lambda: colour, get_depth_frame=lambda: depth)

        def stop(self):
            pass

    there = lambda: [SimpleNamespace(get_info=lambda _, one=VIEWS[c.view]: one) for c in rig.cameras.values() if c.there]
    return SimpleNamespace(
        pipeline=Pipeline, context=lambda: SimpleNamespace(query_devices=there),
        config=_Config, align=lambda _: SimpleNamespace(process=lambda frames: frames), camera_info=SimpleNamespace(serial_number=1),
        stream=SimpleNamespace(color=1, depth=2), format=SimpleNamespace(rgb8=1, z16=2))


class _Config:
    def enable_device(self, serial):
        self.serial = serial

    def enable_stream(self, *_):
        pass


class Plug:
    """The guard's USB plug, as pyserial gives it. A pulled one fails at every call until it is opened again."""

    def __init__(self, rig):
        if rig.pulled:
            raise OSError(2, "could not open port: No such file or directory")
        self.rig, self.rts = rig, True

    @property
    def cts(self):
        if self.rig.pulled:
            raise OSError(5, "Input/output error")
        return self.rts and self.rig.shut


# ---------------------------------------------------------------- far away: the AI and the Office

class Far:
    """The AI and Fullshift's Office behind one address, and the network that leads there.

    `answers` may be changed: it gets the AI's answer and returns (status, bytes) of what really arrives."""

    def __init__(self):
        far = self
        self.up, self.office_up, self.heard, self.notes, self.told, self.asked = True, True, [], [], [], 0
        self.linger, self.thinking = None, threading.Event()  # (words, seconds): how long it thinks once it has been told these words
        self.answers = lambda answer: (200, json.dumps(answer).encode())
        self.script, self.act, self.last = None, job, None

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                status, data = far.office(body) if self.path.startswith("/api") else far.ai(body)
                while not far.up:  # the answer comes through once the network is back
                    time.sleep(0.02)
                with contextlib.suppress(OSError):
                    self.send_response(status)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        connect = socket.create_connection

        def wire(address, *more, **named):
            if address[1] == self.port and not self.up:
                raise socket.gaierror(-3, "Temporary failure in name resolution")
            return connect(address, *more, **named)
        socket.create_connection = wire

    def office(self, body):
        if not self.office_up:
            return 503, b"busy"
        self.told.append((time.monotonic(), body))
        brain = dict(name="SECRETNAME-7", kind="chat", url=f"http://127.0.0.1:{self.port}/v1", model="script", key="")
        return 200, json.dumps({"ai": brain, "setup": "abc-box", "heard": (body.get("stop") or {}).get("id")}).encode()

    def ai(self, body):
        from PIL import Image

        talk, self.asked = body["messages"], self.asked + 1
        if self.last and self.last[0] == talk:  # the same question once more, because the answer did not arrive
            return self.answers(self.last[1])
        if len(talk) == 1:
            self.script, words, pictures = self.act(), "", []
        else:
            new = talk[max(k for k, one in enumerate(talk) if one["role"] == "assistant") + 1 :]
            words = " ".join(one["content"] for one in new if one["role"] == "tool")
            parts = [part for one in new if one["role"] == "user" and isinstance(one["content"], list) for part in one["content"]]
            pictures = [Image.open(io.BytesIO(base64.b64decode(p["image_url"]["url"].split(",")[1]))) for p in parts if p["type"] == "image_url"]
            self.heard.append((time.monotonic(), words))
        try:
            name, given = self.script.send((words, dict(zip(VIEWS, pictures[-3:]))) if len(talk) > 1 else None)
        except StopIteration:  # it has said how it went, and was told that it cannot end yet
            name, given = "finish", dict(done=False, note=words[-300:])
        if name == "finish":
            self.notes.append(given["note"])
        if self.linger and self.linger[0] in words:
            self.thinking.set()
            time.sleep(self.linger[1])
        call = {"id": f"call-{self.asked}", "type": "function", "function": {"name": name, "arguments": json.dumps(given)}}
        self.last = talk, {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [call]}}], "usage": {}}
        return self.answers(self.last[1])


def middle(picture, colour):
    """The middle of what is red, or of what is white, in pixels, or None. Only its lightest part counts: its top."""
    r, g, b = np.moveaxis(np.asarray(picture.convert("RGB")).astype(int), 2, 0)
    good = (r > 60) & (g < r * 0.45) & (b < r * 0.45) if colour == "red" else np.minimum(np.minimum(r, g), b) > 200
    found = np.argwhere(good & (r > 0.9 * r[good].max())) if good.sum() > 12 else ()
    return [float(v) for v in found.mean(axis=0)[::-1]] if len(found) else None


def lies_in(picture):
    """Whether the red block has white all around it, as far as a picture from above can tell."""
    red, pixels = middle(picture, "red"), np.asarray(picture.convert("RGB")).astype(int).min(axis=2)
    if not red:
        return False
    x, y = map(int, red)
    ring = [pixels[min(max(y + b, 0), TALL - 1), min(max(x + a, 0), WIDE - 1)] > 180 for a, b in ((14, 0), (-14, 0), (0, 14), (0, -14))]
    return bool(sum(ring) >= 3)


def _move(steps):
    """One call of the tool, and the same once more if somebody's words ended it on the way."""
    said, seen = yield "move", dict(steps=steps)
    if "You were stopped on the way" in said:
        said, seen = yield "move", dict(steps=steps)
    return said, seen


def _hand(place):
    """One step of the hand that does the job."""
    return {HAND: place}


def job():
    """The scripted AI: the red block into the tray. Each `yield` is one call and gives the answer in words and the newest
    pictures. It says nothing of its own about trouble: its note at the end only passes on what Station told it."""
    give_up = lambda why: ("finish", dict(done=False, note=why))
    said, seen = yield "look", {}
    for again in (True, False):
        spots = [seen and middle(seen["above"], colour) for colour in ("red", "white")]
        if not all(spots):
            return (yield give_up("The block or the tray is not in the picture. " + said))
        answer, _ = yield "where", dict(view="above", points=spots)
        places = [[float(v) for v in spot] for spot in re.findall(r"x (-?[\d.]+), y (-?[\d.]+), z (-?[\d.]+)", answer)]
        if len(places) < 2:
            return (yield give_up(answer))
        (x, y, z), (u, v, _) = places
        said, seen = yield from _move([
            _hand(dict(x=x, y=y, z=0.1, down=90, turn=0)), _hand(dict(z=max(z - 0.02, 0.015))), _hand(dict(open=0)), _hand(dict(z=0.12))])
        if f"{HAND} hand" not in said:
            return (yield give_up(said))
        if "it holds something" in said:
            break
        if not again:
            return (yield give_up("It did not get hold of the block. " + said))
        said, seen = yield from _move([_hand(dict(open=94))])
    said, seen = yield from _move([_hand(dict(x=u, y=v, z=0.12, down=90, turn=0)), _hand(dict(z=0.07)), _hand(dict(open=94)), _hand(dict(z=0.14))])
    if not seen or not lies_in(seen["above"]):
        return (yield give_up("The block is not in the tray. " + said))
    yield "finish", dict(done=True, note="The block lies in the tray.")


def short_job():
    """A try that only looks, for what has to happen between two tries."""
    yield "look", {}
    yield "finish", dict(done=False, note="Only looked.")


# ---------------------------------------------------------------- the whole robot

class Rig:
    """The robot, the program that runs it, and the hands of the person beside it. Everything stands ready when it is made."""

    def __init__(self, folder, things=None, seed=0):
        import i2rt.motor_drivers.dm_driver as driver
        import i2rt.robots.motor_chain_robot as maker
        import serial
        from station import robot, yam

        self.folder, self.seed, self.over = Path(folder), seed, threading.Event()
        self.motors = [[Motor(n) for n in range(1, 8)] for _ in SIDES]
        self.shut, self.pulled, self.relay, self.unplugged = True, False, True, [False, False]
        self.loose, self.ordered, self.touched, self.let_go = set(), [0.0, 0.0], {}, {}  # `ordered`: when an arm last got a new place to go. `let_go`: arms without power, and whether they lay folded then
        self.track, self.late = [], 0.0  # the truth every 20 ms: when, both hands, the block. And the longest pause of this computer
        self.far = Far()
        self.things = {**THINGS, **(things or {})}
        self.robot = self.server = None
        self._cell()
        self.cameras = {view: Camera(self, view) for view in VIEWS}
        self._write()
        driver.DMSingleMotorCanInterface = lambda channel, **_: Cable(self, int(channel[-1]))
        driver.run_startup_checks = lambda *_, **__: None
        maker.detect_gripper_limits = self._stroke
        robot.TAKEN += f"{os.getpid()}-"  # another simulated robot on this computer has cables of its own
        serial.Serial = lambda port: Plug(self)
        yam.ask = self._ask
        sys.modules["pyrealsense2"] = _realsense(self)
        threading.Thread(target=self._live, name="world", daemon=True).start()
        self.begin()

    def _cell(self):
        from station.arms import YAM
        from station.yam import Gap

        self.cell = cell = _table(Gap(gap=0.05, room=YAM.room), self.things, self.seed)
        m = cell.model
        self.dofs = np.array([m.joint(f"{s}_joint{n}").dofadr[0] for s in SIDES for n in range(1, 7)])
        self.shown = [g for g in range(m.ngeom) if m.body(m.geom_bodyid[g]).name in (*self.things, *AWAY)]
        self.feet = [g for g in range(m.ngeom) if m.body(m.geom_bodyid[g]).name in ("left_base", "right_base") and m.geom_contype[g] + m.geom_conaffinity[g] and m.geom_group[g] != 5]
        names = [m.body(m.geom_bodyid[g]).name if m.geom_bodyid[g] else m.geom(g).name for g in range(m.ngeom)]
        self.of = [n.split("_")[0] + " arm" if n.startswith(("left_", "right_")) else n for n in names]
        self._feel()
        for motor in self.motors[0] + self.motors[1]:  # as after the power has come on
            motor.switch(False)
            motor.switch(True)

    def _stroke(self, motor_chain, gripper_index, **_):
        """What the maker's software would find by closing and opening the gripper: both ends, as its motor reads them."""
        motor = self.motors[int(motor_chain.channel[-1])][gripper_index]
        return tuple((end + motor.turns - motor_chain.motor_offset[gripper_index]) * motor_chain.motor_direction[gripper_index] for end in (0.0, -STROKE))

    def _ask(self, port):
        """What Station asks each motor before the maker's software takes it. How long a motor holds on is not asked here."""
        side = int(port[-1])
        for motor in self.motors[side]:
            if motor.silent or not motor.power or self.unplugged[side]:
                raise RuntimeError(f"fail to communicate with the motor {motor.number}")
            if motor.code > 1 and motor.heat >= 100:
                raise ValueError(f"its motor {motor.number} reports: overheated. If it is hot, wait some minutes.")

    def _write(self):
        """What a technician has left on this computer: the sizes, where the camera above stands, the job and the key."""
        from station.arms import YAM
        from station.files import write_json
        from station.jobfile import JobFile

        place, axes = self.cameras["above"].stands()
        cameras = {view: dict(source="realsense:" + serial) for view, serial in VIEWS.items()}
        cameras["above"]["measured"] = np.hstack([axes, place[:, None]]).tolist()
        self.folder.mkdir(parents=True, exist_ok=True)
        write_json(self.folder / "cell.json", {"setup": "abc-box", "cameras": cameras, "room": [list(v) for v in YAM.room], "measured": ["blocks", "right_foot", "room"],
                                                "known": {"by": "person", "at": time.time(), "cameras": {view: "realsense:" + serial for view, serial in VIEWS.items()}}})  # painted hands are nothing to look at (`station.knowing`)
        write_json(self.folder / ".fullshift.json", {"key": "robot.key"}, private=True)
        JobFile(self.folder / "job").write(title="Tidy", do="Put the red block in the white tray.", right="The block lies in the tray.")

    # ------------------------------------------------------------ the program

    def begin(self):
        """Start Station's program, as its `main` does."""
        from station import brains, fullshift, robot

        for name in getattr(self.robot, "taken", ()):
            name.close()  # a program that died has left them too
        fullshift.ADDRESS = f"http://127.0.0.1:{self.far.port}/api/fleet"
        brains.ask_office(self.folder, "ready", [])
        self.robot = robot.real(self.folder)
        self.robot.listen()
        self.server = robot.Page(self.robot)
        threading.Thread(target=self.server.server.serve_forever, daemon=True).start()

    def end(self):
        """End it, as Ctrl-C or a restart of the computer does."""
        self.server.server.shutdown()
        self.robot.quit()
        time.sleep(LOST + 0.1)  # the motors hold on until they miss their orders. Nobody can fold an arm before that

    def page(self, path="state", seconds=5, **body):
        """What the page gets: the state, or after a press the state or {"trouble"}. None if no answer comes."""
        body = dict(body, clear=True) if path == "start" else body  # somebody has looked, and ticked that
        line = http.client.HTTPConnection("127.0.0.1", self.server.server.server_port, timeout=seconds)
        try:
            line.request("GET" if path == "state" else "POST", f"/{self.server.word}/{path}", None if path == "state" else json.dumps(body))
            return json.loads(line.getresponse().read())
        except (OSError, http.client.HTTPException, ValueError):
            return None
        finally:
            line.close()

    # ------------------------------------------------------------ what a person does, and what happens to the robot

    def later(self, seconds, act):
        threading.Timer(seconds, act).start()

    def door(self, shut):
        """The guard. Open, its relay cuts the motors' power, and what they had is lost."""
        self.shut = shut
        if self.relay:
            self.power(shut)

    def power(self, on):
        for motor in self.motors[0] + self.motors[1]:
            motor.switch(on)

    def motor(self, side, number):
        return self.motors[SIDES.index(side)][number - 1]

    def fold(self):
        """Take both arms by hand and fold them back on their stops, with open hands. Nothing moves if they are not loose."""
        time.sleep(0.2)  # until the motors have heard that they are loose: with their last order they would throw the arms out again
        self._set([(joint, angle) for side in (0, 1) for joint, angle in zip(self.cell.joints[side], [0.0] * 6 + [self.cell.wide] * 2)])

    def lay(self):
        """Lay the things ready again, and step back until every camera has seen it."""
        self.cell.reset()
        time.sleep(3 * FRAME)

    def shift(self, name, x=0.0, y=0.0, z=0.0):
        """Push a thing on the table."""
        first = self.cell.model.joint(self.cell.model.body(name).jntadr[0]).qposadr[0]
        with self.cell.lock:
            self.cell.data.qpos[first : first + 3] += (x, y, z)

    def put(self, name, at=None):
        """A `person`'s forearm or an `obstacle` at a place in the cell, or away again."""
        with self.cell.lock:
            self.cell.data.mocap_pos[self.cell.model.body(name).mocapid[0]] = at or AWAY[name]

    def finger(self, side, fast):
        """The screw of one finger. A loose one slides freely, whatever the motor and the other finger do."""
        (self.loose.discard if fast else self.loose.add)(side)
        cell, dof = self.cell, self._dof(side, 7)
        with cell.lock:
            for k in range(cell.model.neq):  # what makes the two fingers move as one
                if cell.model.eq_obj1id[k] == cell.model.joint(f"{side}_joint7").id:
                    cell.data.eq_active[k] = fast
            for name, loose in (("frictionloss", 0.02), ("armature", 0.05), ("damping", 0.1)):
                getattr(cell.model, "dof_" + name)[dof] = getattr(cell.model, "dof_" + name)[self._dof(side, 8)] if fast else loose
            cell.mujoco.mj_setConst(cell.model, cell.mujoco.MjData(cell.model))

    def jam(self, side, stuck=True):
        """The gripper's drive sticks where it is, or runs again."""
        with self.cell.lock:
            for n in (7, 8):
                self.cell.model.dof_damping[self._dof(side, n)] = 1e6 if stuck else 0.01 * GEAR**2

    def _dof(self, side, n):
        return self.cell.model.joint(f"{side}_joint{n}").dofadr[0]

    def clock(self, seconds):
        """The computer's clock is put forward or back. How time passes does not change."""
        now = time.time
        time.time = lambda: now() + seconds

    def _set(self, places):
        with self.cell.lock:
            for place, value in places:
                self.cell.data.qpos[place] = value
            self.cell.data.qvel[:] = 0

    # ------------------------------------------------------------ what happens by itself

    def _live(self):
        """Time goes on as on the clock. What the motors were asked last drives the arms until the next turn."""
        cell, done = self.cell, time.monotonic()
        weight = np.array(WEIGHT * 2)
        while not self.over.wait(0.002):
            passed = time.monotonic() - done
            steps, self.late = min(int(passed / 0.002), 50), max(self.late, passed)
            done = max(done + steps * 0.002, time.monotonic() - 0.1)
            with cell.lock:
                self._drive()
                for _ in range(steps):
                    cell.data.qfrc_applied[self.dofs] = -weight * cell.data.qfrc_gravcomp[self.dofs]
                    cell.mujoco.mj_step(cell.model, cell.data)
                self._feel()
                self._touch()
                if not self.track or done - self.track[-1][0] >= 0.02:
                    self.track.append((done, *self.hands(), self.cell.where("red block")))

    def _drive(self):
        law, gain = self.cell.model.actuator_biasprm, self.cell.model.actuator_gainprm
        for side, motors in enumerate(self.motors):
            pulls = [motor.pull() for motor in motors]
            limp = any(motor.code != 1 or not motor.power for motor in motors[:6])
            if not limp:
                self.let_go.pop(side, None)
            elif side not in self.let_go:
                self.let_go[side] = self.folded(side)
            for (torque, kp, kd), drive in zip(pulls[:6], self.cell.drives[side]):
                gain[drive, 0], law[drive, :3] = 0, (torque, -kp, -kd)
            torque, kp, kd = pulls[6]
            for n, drive in enumerate(self.cell.drives[side][6:]):  # it turns the other way as its fingers open, and each gets half
                share = 0.0 if n == 0 and SIDES[side] in self.loose else GEAR / 2
                gain[drive, 0], law[drive, :3] = 0, (-share * torque, -share * GEAR * kp, -share * GEAR * kd)

    def _feel(self):
        data = self.cell.data
        for side, motors in enumerate(self.motors):
            for motor, name in zip(motors, (1, 2, 3, 4, 5, 6, 8)):  # the finger that never comes loose tells the gripper's place
                joint, turn = self.cell.model.joint(f"{SIDES[side]}_joint{name}"), 1 if name < 7 else -GEAR
                motor.angle, motor.speed = turn * float(data.qpos[joint.qposadr[0]]), turn * float(data.qvel[joint.dofadr[0]])
                motor.torque = float(data.actuator_force[self.cell.drives[side][name - 1]]) * (1 if name < 7 else -2 / GEAR)

    def _touch(self):
        """The hardest push so far of an arm against anything but the things it works with, in newtons."""
        data, force = self.cell.data, np.zeros(6)
        for k, (a, b) in enumerate(data.contact.geom):
            pair = sorted((self.of[a], self.of[b]), key=lambda n: not n.endswith(" arm"))
            if pair[0].endswith(" arm") and pair[0] != pair[1] and pair[1] not in self.things:
                self.cell.mujoco.mj_contactForce(self.cell.model, data, k, force)
                self.touched[tuple(pair)] = max(self.touched.get(tuple(pair), 0.0), float(np.linalg.norm(force[:3])))

    # ------------------------------------------------------------ the truth

    def hands(self):
        """Where both hands really are."""
        with self.cell.lock:
            return [tuple(float(x) for x in self.cell.data.site("tcp_" + side).xpos) for side in SIDES]

    def folded(self, side):
        """Whether this arm really lies in its start pose."""
        with self.cell.lock:
            return all(abs(self.cell.data.qpos[joint]) < 0.25 for joint in self.cell.joints[side][:6])

    def in_tray(self):
        return self.cell.judge()["red block"]
