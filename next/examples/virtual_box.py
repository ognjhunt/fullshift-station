"""A pretend I2RT ABC Box. The SDK talks only to the simulated bus, cameras and guard.

    pip install i2rt==1.4.11 pillow
    MUJOCO_GL=egl python -m examples.virtual_box FOLDER

It starts `python -m station.robot FOLDER` in a process of its own, as on the robot's computer, and stands in for what
is plugged into that computer. The program, the maker's SDK, their messages, the page and the calls to an AI are real.

    motors    fourteen motors that answer the SDK's own messages, one by one. They pull on the arms of
              `station.practice`, and hold, fall, warm up, fail and time out as the maker's documents say
    cameras   three D405s with the frames of the RealSense library, drawn from the same cell. Distances are as
              unreliable as the maker says: 2 % at half a metre, and worse with the square of the distance
    guard     a USB serial plug whose CTS pin follows the guard. An open guard also cuts the motors' power
    AI        a small server that finds the red block in the pictures and puts it in the tray, always the same way

It cannot show whether real motors, cables, cameras and light do what the documents say. Warmth, friction, grip, the
weight of cables and the noise of the cameras are guesses. So are the sizes of the camera post and the housing between
the arms, which come from pictures. The maker states no height for this box's camera above. Here it hangs where the
maker's model of a station with the same three cameras has it, 95 cm over the feet of the arms. The feet stand on the
plate of the box, 3 cm over the table.

While it runs, type for example `guard open`, `power off`, `camera wrist off` or `motor left 3 silent`.
"""

import contextlib
import io
import json
import math
import os
import re
import runpy
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

PLACE = "VIRTUAL_BOX"  # the environment variable that tells the stand-ins where the box is
SIDES = ("left", "right")
SERIALS = {"above": "130322270001", "wrist": "130322270002", "wrist2": "130322270003"}
SIZE, UNITS = (640, 480), 0.0001  # a D405 counts in tenths of a millimetre
FOCAL = 433.0  # pixels, at 640 x 480
FRAME = struct.Struct("<HB8s")
STROKE = 6.57  # how far the gripper's motor turns
KINDS = ["DM4340"] * 3 + ["DM4310"] * 4
INERTIA, FRICTION, RATED = {"DM4340": 0.03, "DM4310": 0.0018}, {"DM4340": 0.3, "DM4310": 0.06}, {"DM4340": 9.0, "DM4310": 3.0}
BLOCKS = [["camera post", [-0.24, -0.17], [-0.335, -0.275], [-0.03, 1.0]], ["housing", [-0.17, 0.04], [-0.5, -0.11], [-0.03, 0.12]]]
ROOM = [[-0.35, 0.75], [-1.0, 0.4], [-0.03, 1.1]]
WEIGHT = (1.0, 1.1, 1.1, 1.2, 1.0, 1.0)  # how much heavier than its model the maker found the arm (yam_v1.yml)


# ---------------------------------------------------------------- in the program's process: what stands in

def _place():
    return Path(os.environ[PLACE])


def _bus():
    import can

    class Bus(can.BusABC):
        """A CAN bus to the pretend motors, in place of the one that the Linux kernel gives."""

        def __init__(self, channel, **_):
            super().__init__(channel)
            self.channel_info = f"pretend {channel}"
            self.there = str(_place() / channel)
            self.line = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            self.line.bind(f"{self.there}-{os.getpid()}-{id(self)}")
            if not os.path.exists(self.there):
                raise can.CanInitializationError(f"Could not access SocketCAN device {channel}: No such device", 19)

        def send(self, msg, timeout=None):
            try:
                self.line.sendto(FRAME.pack(msg.arbitration_id, len(msg.data), bytes(msg.data)), self.there)
            except OSError as problem:
                raise can.CanOperationError(f"Failed to transmit: {problem.strerror}", problem.errno) from None

        def _recv_internal(self, timeout):
            self.line.settimeout(max(timeout or 0, 1e-6))
            try:
                number, size, data = FRAME.unpack(self.line.recv(64))
            except (TimeoutError, BlockingIOError):
                return None, False
            return can.Message(timestamp=time.time(), arbitration_id=number, data=data[:size], is_extended_id=False), False

        def shutdown(self):
            super().shutdown()
            with contextlib.suppress(OSError):
                os.unlink(self.line.getsockname())
            self.line.close()

    return Bus


class Pipeline:
    """The few calls of `pyrealsense2` that `station.eyes` makes, with the shapes that library gives."""

    def start(self, config):
        self.file, self.last = _place() / config.serial, None
        if not self.file.exists():
            raise RuntimeError("No device connected")

    def wait_for_frames(self, most=5000):
        import numpy as np

        until = time.monotonic() + most / 1000
        while time.monotonic() < until:
            with contextlib.suppress(FileNotFoundError):
                data = self.file.read_bytes() if self.file.stat().st_mtime_ns != self.last else b""
                if data:
                    self.last, (w, h) = self.file.stat().st_mtime_ns, SIZE
                    lens = SimpleNamespace(fx=FOCAL, fy=FOCAL, ppx=w / 2 - 0.5, ppy=h / 2 - 0.5)
                    shape = SimpleNamespace(as_video_stream_profile=lambda: SimpleNamespace(get_intrinsics=lambda: lens))
                    colour = np.frombuffer(data, np.uint8, w * h * 3).reshape(h, w, 3)
                    depth = np.frombuffer(data, np.uint16, w * h, w * h * 3).reshape(h, w)
                    frame = lambda kind: SimpleNamespace(get_data=lambda: kind, get_units=lambda: UNITS, profile=shape)
                    return SimpleNamespace(get_color_frame=lambda: frame(colour), get_depth_frame=lambda: frame(depth))
            time.sleep(0.005)
        raise RuntimeError(f"Frame didn't arrive within {most}")

    def stop(self):
        pass


class Context:
    def query_devices(self):
        return [SimpleNamespace(get_info=lambda _, one=one: one) for one in SERIALS.values() if (_place() / one).exists()]


class Config:
    def enable_device(self, serial):
        self.serial = serial

    def enable_stream(self, *_):
        pass


class Serial:
    """A USB serial plug, as pyserial gives it. A pulled one fails at every call, and stays so until it is opened again."""

    def __init__(self, port):
        try:
            self.line = os.open(_place() / "guard", os.O_RDONLY)
        except FileNotFoundError:
            raise OSError(2, f"could not open port {port}: No such file or directory") from None
        self.rts = True

    @property
    def cts(self):
        now = os.pread(self.line, 1, 0)
        if now == b"x":
            raise OSError(5, "Input/output error")
        return self.rts and now == b"1"

    def close(self):
        os.close(self.line)


def _virtual_yam(port, cell):
    """Only the separate simulator process has this driver. No physical fallback."""
    import can

    if (port not in ("can0", "can1") or not (_place() / port).is_socket()
            or can.interfaces.BACKENDS.get("socketcan") != ("virtual_box_bus", "Bus")
            or getattr(sys.modules.get("virtual_box_bus"), "Bus", None) is not _installed_bus
            or _installed_bus is None):
        raise ValueError("The simulated motor bus is unavailable.")

    from i2rt.robots.get_robot import get_yam_robot
    from i2rt.robots.utils import GripperType

    from station.yam import Yam, ask

    ask(port)
    arm = Yam(get_yam_robot(channel=port, gripper_type=GripperType(cell["gripper"])))
    lost, pinched = arm.gone(), arm.pinched()
    if lost or pinched:
        arm.close()
    if lost:  # the maker's software gives an arm all the same when its power went meanwhile
        raise RuntimeError(f"The arm at {port} stopped answering while its hand measured itself.")
    if pinched:
        raise ValueError("its gripper did not close and open all the way. If something is in it, take it out. If it is empty, another gripper is mounted than was written down: call Fullshift.")
    return arm


_installed_bus = None


def _no_kernel_can(event, args):
    if event == "socket.__new__" and args[1] == getattr(socket, "AF_CAN", -1):
        raise PermissionError("The simulated box cannot open a physical CAN socket.")


def stand_in():
    """Put the three stand-ins where the program and the maker's SDK look for the real ones."""
    import can

    from station import setups

    global _installed_bus
    sys.addaudithook(_no_kernel_can)
    _installed_bus = _bus()
    sys.modules["virtual_box_bus"] = SimpleNamespace(Bus=_installed_bus)
    can.interfaces.BACKENDS["socketcan"] = ("virtual_box_bus", "Bus")
    sys.modules["pyrealsense2"] = SimpleNamespace(
        config=Config, pipeline=Pipeline, context=Context, camera_info=SimpleNamespace(serial_number=1),
        stream=SimpleNamespace(color=1, depth=2), format=SimpleNamespace(rgb8=1, z16=2),
        align=lambda _: SimpleNamespace(process=lambda frames: frames))
    sys.modules["serial"] = SimpleNamespace(Serial=Serial, SerialException=OSError)
    setups.DRIVERS["yam"] = _virtual_yam
    if (_place() / "grey").exists():  # distances that are the same wherever the hand goes: nobody can make a map of them
        from station import around

        around.Around = lambda *_: None


# ---------------------------------------------------------------- the box itself

class Motor:
    """One DM motor: its messages, its registers and when it lets go. The simulation turns it."""

    def __init__(self, number):
        from i2rt.motor_drivers import utils

        self.kind, self.number, self.utils = KINDS[number - 1], number, utils
        self.scale = c = utils.MotorType.get_motor_constants(self.kind)
        self.registers = {7: number + 16, 8: number, 9: 8000, 10: 1, 13: 1, 14: 1, 20: utils.MotorType.get_gear_ratio(self.kind),
                          21: c.POSITION_MAX, 22: c.VELOCITY_MAX, 23: c.TORQUE_MAX}
        self.power, self.silent, self.code = True, False, 0  # code: 0 off, 1 on, above that a fault
        self.asked, self.heard = (0.0,) * 5, 0.0  # position, speed, kp, kd, torque
        self.angle = self.speed = self.torque = self.turns = 0.0
        self.warm, self.hot = 30.0, None
        self.stays = self.answers = False  # a fault that clearing does not take away, and an answer to the clearing

    def hear(self, number, data):
        """The answer to one message: (its number, its bytes), or None."""
        if not self.power or self.silent:
            return None
        if number == 0x7FF:
            kind = "<f" if data[3] >= 20 or data[3] < 7 else "<I"
            if data[2] == 0x55:
                self.registers[data[3]] = struct.unpack(kind, data[4:])[0]
            return number, bytes(data[:4]) + (struct.pack(kind, self.registers.get(data[3], 0)) if data[2] != 0xAA else b"")
        self.heard = time.monotonic()
        if data[:7] == b"\xff" * 7:
            if data[7] == 0xFC and self.code < 2:
                self.code, self.asked = 1, (0.0,) * 5
            elif data[7] == 0xFD:
                self.code = self.code if self.stays else 0
            elif data[7] == 0xFB:  # by the maker's software a cleared fault is not answered. Nobody has seen it on a real one
                self.code = self.code if self.stays else 0
                if not self.answers:
                    return None
        else:
            c, back = self.scale, self.utils.uint_to_float
            p, v, kp = data[0] << 8 | data[1], data[2] << 4 | data[3] >> 4, (data[3] & 15) << 8 | data[4]
            kd, t = data[5] << 4 | data[6] >> 4, (data[6] & 15) << 8 | data[7]
            self.asked = (back(p, c.POSITION_MIN, c.POSITION_MAX, 16), back(v, c.VELOCITY_MIN, c.VELOCITY_MAX, 12),
                          back(kp, 0, c.KP_MAX, 12), back(kd, 0, c.KD_MAX, 12), back(t, c.TORQUE_MIN, c.TORQUE_MAX, 12))
        return self.number + 16, self._tell()

    def _tell(self):
        c, whole = self.scale, self.utils.float_to_uint
        p = whole(self.angle + self.turns, c.POSITION_MIN, c.POSITION_MAX, 16)
        v, t = whole(self.speed, c.VELOCITY_MIN, c.VELOCITY_MAX, 12), whole(self.torque, c.TORQUE_MIN, c.TORQUE_MAX, 12)
        warm = min(int(self.warm if self.hot is None else self.hot), 255)
        return bytes([self.code << 4 | self.number, p >> 8, p & 255, v >> 4, (v & 15) << 4 | t >> 8, t & 255, warm, warm])

    def switch(self, on):
        """Power. A motor comes back off, and knows its place within one turn only."""
        if on and not self.power:
            self.code, self.turns = 0, -round(self.angle / math.tau) * math.tau
        self.power = on

    def pull(self):
        """What it does with its last message: a torque, and how much of it goes with its place and its speed."""
        lost = self.registers[9] * 5e-5  # 8000 is 0.4 seconds, by README and tool of the maker. 0 is never
        if self.power and self.code == 1 and lost and time.monotonic() - self.heard > lost:
            self.code = 0xD
        if not self.power or self.code != 1:
            return 0.0, 0.0, 0.0
        p, v, kp, kd, torque = self.asked
        return kp * (p - self.turns) + kd * v + torque, kp, kd


class Box:
    """The table, both arms with their motors, three cameras and the guard, until `close`.

    `relay` is what README.md asks for: an open guard cuts the motors' power. Without `draw` the cameras only show grey."""

    def __init__(self, things, *, relay=True, seed=0, draw=True):
        import numpy as np

        from station.practice import Cell
        from station.yam import Gap

        class Table(Cell):
            def _spec(self, gap, things):
                spec = super()._spec(gap, things)
                spec.visual.quality.offsamples = spec.visual.quality.shadowsize = 0  # draws ten times faster
                for name in SIDES:
                    for n, kind in enumerate(KINDS + ["DM4310"], 1):
                        joint, gear = spec.joint(f"{name}_joint{n}"), STROKE / 0.04695 if n > 6 else 0
                        joint.armature, joint.frictionloss = INERTIA[kind], FRICTION[kind]
                        if gear:  # a finger feels the gripper's motor through its gear, and the drag of its slide
                            joint.armature, joint.frictionloss = INERTIA[kind] * gear**2 / 2, 0.2 * gear / 2
                            joint.solref_limit = [0.004, 1]
                return spec

        self.np, self.relay, self.random, self.draw, self.studio = np, relay, np.random.default_rng(seed), draw, None
        self.cell = cell = Table(Gap(gap=0.05, room=ROOM, blocks=BLOCKS), things, table=ROOM[2][0], seed=seed)
        self.motors = [[Motor(n) for n in range(1, 8)] for _ in SIDES]
        self.gear = STROKE / cell.wide  # radians of the gripper's motor for each metre of a finger
        for name in SIDES:
            for n in (7, 8):
                cell.model.dof_damping[cell.model.joint(f"{name}_joint{n}").dofadr[0]] = 0.02 * self.gear**2 / 2
        self.dofs = np.array([cell.model.joint(f"{s}_joint{n}").dofadr[0] for s in SIDES for n in range(1, 7)])
        self.home = tempfile.TemporaryDirectory(prefix="virtual-box-")
        self.place, self.over, self.lines, self.threads = Path(self.home.name), threading.Event(), [None, None], []
        if not draw:
            (self.place / "grey").touch()
        self.eyes = dict.fromkeys(SERIALS, "on")
        self._feel(0)
        for motor in self.motors[0] + self.motors[1]:
            motor.switch(False)
            motor.switch(True)
        for side in (0, 1):
            self.bus(side, True)
        self.door("shut")
        down, across = np.mgrid[0 : SIZE[1], 0 : SIZE[0]] / SIZE[0]
        wave = lambda a, b, c, d: ((a + b * np.sin(5 * across + 6 * c) * np.cos(4 * down + 6 * d)) / 2).astype(np.float32)
        self.wrong = {view: wave(*self.random.uniform(-1, 1, 4)) for view in SERIALS}
        sys.setswitchinterval(0.0005)  # a motor answers within a quarter of a millisecond
        for act in (self._live, self._watch):
            self.threads.append(threading.Thread(target=act, daemon=True))
            self.threads[-1].start()
        until = time.monotonic() + 20  # its cameras are plugged in before anybody starts the program
        while not all((self.place / serial).exists() for serial in SERIALS.values()) and time.monotonic() < until:
            time.sleep(0.02)

    def close(self):
        self.over.set()
        for thread in self.threads:
            thread.join(timeout=5)
        for side in (0, 1):
            self.bus(side, False)
        self.cell.close()
        self.home.cleanup()

    # ------------------------------------------------------------ what can go wrong

    def bus(self, side, on):
        """One arm's CAN adapter, plugged in or pulled out."""
        if on and not self.lines[side]:
            self.lines[side] = line = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            line.bind(str(self.place / f"can{side}"))
            line.settimeout(0.2)
            threading.Thread(target=self._answer, args=(side, line), daemon=True).start()
        elif not on and self.lines[side]:
            (self.place / f"can{side}").unlink()
            line, self.lines[side] = self.lines[side], None
            line.close()

    def power(self, on):
        """The motors' power, for both arms at once. The computer keeps its own."""
        for motor in self.motors[0] + self.motors[1]:
            motor.switch(on)

    def door(self, how):
        """The guard: shut, open, or its plug pulled out of the computer."""
        file = self.place / "guard"
        file.write_bytes({"shut": b"1", "open": b"0", "pulled": b"x"}[how])
        if how == "pulled":  # whoever still holds the old plug gets nothing but errors
            file.unlink()
        if self.relay and how != "pulled":
            self.power(how == "shut")

    def between(self, side, wide):
        """A thing of this width between the fingers of a hand, in metres. It stays there also without power."""
        for n in (7, 8):
            self.cell.model.joint(f"{SIDES[side]}_joint{n}").range[0] = wide / 2

    def camera(self, view, how):
        """on, off (unplugged) or stuck (it sends its last picture again and again)."""
        self.eyes[view] = how

    # ------------------------------------------------------------ what it does by itself

    def _answer(self, side, line):
        """One bus: a message in, the motor's answer out, in the time that both take on a real wire."""
        while True:
            try:
                raw, sender = line.recvfrom(64)
                number, size, data = FRAME.unpack(raw)
                which = data[0] if number == 0x7FF else number
                found = self.motors[side][which - 1].hear(number, data[:size]) if 1 <= which <= 7 else None
                time.sleep(0.00015)
                if found:
                    line.sendto(FRAME.pack(found[0], len(found[1]), found[1]), sender)
            except TimeoutError:
                continue
            except OSError:
                if self.lines[side] is not line:
                    return

    def _live(self):
        """Time goes on as on the clock. What the motors heard last drives the arms until the next turn."""
        cell, done = self.cell, time.monotonic()
        while not self.over.wait(0.002):
            steps = min(int((time.monotonic() - done) / 0.002), 50)
            done = max(done + steps * 0.002, time.monotonic() - 0.1)
            data, weight = cell.data, self.np.array(WEIGHT * 2)
            with cell.lock:
                self._drive()
                for _ in range(steps):
                    data.qfrc_applied[self.dofs] = -weight * data.qfrc_gravcomp[self.dofs]
                    cell.mujoco.mj_step(cell.model, data)
                self._feel(steps * 0.002)

    def _drive(self):
        law, gain = self.cell.model.actuator_biasprm, self.cell.model.actuator_gainprm
        for side, motors in enumerate(self.motors):
            for motor, drive in zip(motors, self.cell.drives[side]):
                torque, kp, kd = motor.pull()
                gain[drive, 0] = 0
                if motor.number < 7:
                    law[drive, :3] = torque, -kp, -kd
                else:  # it turns the other way as its two fingers open, and each gets half
                    half = self.gear / 2
                    for finger in self.cell.drives[side][6:]:
                        gain[finger, 0] = 0
                        law[finger, :3] = -half * torque, -half * self.gear * kp, -half * self.gear * kd

    def _feel(self, passed):
        data = self.cell.data
        for side, motors in enumerate(self.motors):
            for motor, drive, name in zip(motors, self.cell.drives[side], range(1, 8)):
                joint = self.cell.model.joint(f"{SIDES[side]}_joint{name}")
                turn = 1 if name < 7 else -self.gear
                motor.angle, motor.speed = turn * float(data.qpos[joint.qposadr[0]]), turn * float(data.qvel[joint.dofadr[0]])
                motor.torque = float(data.actuator_force[drive]) * (1 if name < 7 else -2 / self.gear)
                motor.warm += passed / 600 * (55 * (motor.torque / RATED[motor.kind]) ** 2 + 30 - motor.warm)

    def _watch(self):
        """The cameras, as fast as this computer draws and at most 15 times a second."""
        np, last, (w, h) = self.np, {}, SIZE
        grain = self.random.normal(0, 2, (2 * h, 2 * w, 3)).round().astype(np.int16)
        while not self.over.is_set():
            begun = time.monotonic()
            for view, how in list(self.eyes.items()):
                file = self.place / SERIALS[view]
                if how == "off":
                    file.unlink(missing_ok=True)
                    continue
                if how == "on" or view not in last:
                    colour, far = self._see(view)
                    y, x = (int(self.random.integers(n)) for n in (h, w))
                    colour = np.clip(colour.astype(np.int16) + grain[y : y + h, x : x + w], 0, 255).astype(np.uint8)
                    last[view] = colour.tobytes() + self.blur(view, far).tobytes()
                (self.place / "new-picture").write_bytes(last[view])
                (self.place / "new-picture").rename(file)
            time.sleep(max(1 / 15 - (time.monotonic() - begun), 0.001))
        if self.studio:
            self.studio[0].close()

    def _see(self, view):
        """What stands before a camera: its colours, and how far away it is in metres. Plain grey without distances if nothing is drawn."""
        cell = self.cell
        if not self.draw:
            return self.np.full((*SIZE[::-1], 3), 128, self.np.uint8), self.np.zeros(SIZE[::-1])
        if not self.studio:  # it may only draw in one thread
            self.studio = cell.mujoco.Renderer(cell.model, SIZE[1], SIZE[0]), cell.mujoco.MjData(cell.model), cell.mujoco.MjvOption()
            self.studio[2].sitegroup[:], self.studio[2].geomgroup[5] = 0, 0
        pen, seen, option = self.studio
        with cell.lock:
            seen.qpos[:] = cell.data.qpos
        cell.mujoco.mj_forward(cell.model, seen)
        pen.update_scene(seen, camera=view, scene_option=option)
        colour = pen.render()
        pen.enable_depth_rendering()
        far = pen.render()
        pen.disable_depth_rendering()
        return colour, far

    def blur(self, view, far):
        """Distances as such a camera gives them, and none below 7 cm. The maker states 2 % at 50 cm, and the error grows
        with the square of the distance. Here most of it is a slow wave over the picture, the rest differs from patch to patch."""
        patch = self.random.normal(0, 0.25, (SIZE[1] // 8, SIZE[0] // 8)).astype(self.np.float32).repeat(8, 0).repeat(8, 1)
        off = 0.04 * far * far * (self.wrong[view] + patch)
        return self.np.where((far < 0.07) | (far > 6), 0, (far + off) / UNITS).clip(0, 65535).astype(self.np.uint16)

    # ------------------------------------------------------------ the truth

    def hand(self, side):
        """Where a hand really is."""
        with self.cell.lock:
            return tuple(float(x) for x in self.cell.data.site("tcp_" + SIDES[side]).xpos)

    def fold(self):
        """What a person does by hand with loose arms: both back on their stops, with open hands.

        Nobody can do that before the motors have heard that they are loose. With their last stiff order they would throw the arm out again."""
        until = time.monotonic() + 2
        while any(motor.code == 1 and motor.asked[2] > 0 for arm in self.motors for motor in arm[:6]) and time.monotonic() < until:
            time.sleep(0.01)
        with self.cell.lock:
            for side in (0, 1):
                for joint, angle in zip(self.cell.joints[side], [0.0] * 6 + [self.cell.wide] * 2):
                    self.cell.data.qpos[joint] = angle
            self.cell.data.qvel[:] = 0

    def pixel(self, view, place):
        """Where in a camera's picture a place in the cell is."""
        lens = self.cell.data.camera(view)
        x, y, far = (lens.xmat.reshape(3, 3) * [1, -1, -1]).T @ (self.np.array(place) - lens.xpos)
        return [float(n / 2 - 0.5 + FOCAL * v / far) for n, v in zip(SIZE, (x, y))]


# ---------------------------------------------------------------- an AI that always does the same

class Ai:
    """The usual chat API with a script behind it. It knows no places: it finds red and white in the pictures and asks where they are."""

    def __init__(self):
        outer, self.asked, self.wait = self, 0, 0.0

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                talk = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["messages"]
                time.sleep(outer.wait)
                data = json.dumps(outer.answer(talk)).encode()
                with contextlib.suppress(OSError):
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def answer(self, talk):
        from PIL import Image
        import base64

        self.asked += 1
        if len(talk) == 1:
            self.script = self.think()
            name, given = next(self.script)
        else:
            new = talk[max(k for k, one in enumerate(talk) if one["role"] == "assistant") + 1 :]
            words = " ".join(one["content"] for one in new if one["role"] == "tool")
            parts = [part for one in new if one["role"] == "user" and isinstance(one["content"], list) for part in one["content"]]
            pictures = [Image.open(io.BytesIO(base64.b64decode(p["image_url"]["url"].split(",")[1]))) for p in parts if p["type"] == "image_url"]
            try:
                name, given = self.script.send((words, dict(zip(SERIALS, pictures[-3:]))))
            except StopIteration:  # it has said that it is done, and was told that it is not
                name, given = "finish", dict(done=False, note=words[-300:])
        call = {"id": f"call-{self.asked}", "type": "function", "function": {"name": name, "arguments": json.dumps(given)}}
        return {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [call]}}], "usage": {}}

    @staticmethod
    def middle(picture, colour):
        """The middle of what is red, or of what is white, in pixels, or None."""
        import numpy as np

        r, g, b = np.moveaxis(np.asarray(picture.convert("RGB")).astype(int), 2, 0)
        found = np.argwhere((r > 110) & (g < r * 0.45) & (b < r * 0.45) if colour == "red" else np.minimum(np.minimum(r, g), b) > 238)
        return [float(v) for v in np.median(found, axis=0)[::-1]] if len(found) > 20 else None

    def think(self):
        """One job, as calls of tools. Each `yield` gives the answer in words and the newest pictures."""
        said, seen = yield "look", {}
        block, tray = (self.middle(seen["above"], colour) for colour in ("red", "white"))
        if not block or not tray:
            yield "finish", dict(done=False, note="The block or the tray is not in the picture.")
        said, _ = yield "where", dict(view="above", points=[block, tray])
        found = [[float(v) for v in spot] for spot in re.findall(r"x (-?[\d.]+), y (-?[\d.]+), z (-?[\d.]+)", said)]
        if len(found) < 2:
            yield "finish", dict(done=False, note=f"The camera above does not say where they are: {said}")
        (x, y, _), (u, v, _) = found
        self.guess = x, y
        for high in (0.14, 0.1):  # from above it is only good to centimetres, so look again from near
            said, seen = yield "move", dict(steps=[dict(left=dict(x=x, y=y, z=high, down=90, turn=0, open=94))])
            spot = seen and self.middle(seen["wrist"], "red")
            if not spot:
                yield "finish", dict(done=False, note=f"The hand camera does not see the block. {said}")
            said, _ = yield "where", dict(view="wrist", points=[spot])
            x, y, top = (float(v) for v in re.search(r"x (-?[\d.]+), y (-?[\d.]+), z (-?[\d.]+)", said).groups())
        self.found = x, y
        said, _ = yield "move", dict(steps=[dict(left=dict(x=x, y=y, z=top - 0.02)), dict(left=dict(open=0)), dict(left=dict(z=0.14))])
        if "it holds something" not in said:
            yield "finish", dict(done=False, note=f"It did not get hold of the block. {said}")
        said, _ = yield "move", dict(steps=[
            dict(left=dict(x=u, y=v, z=0.14, down=60)), dict(left=dict(z=top + 0.03)), dict(left=dict(open=94)), dict(left=dict(z=0.15))])
        yield "finish", dict(done=True, note=f"The block lies in the tray. {said}")


# ---------------------------------------------------------------- the program, and the person at its page

class Program:
    """`python -m station.robot FOLDER` in its own process, used through its page as a person would."""

    def __init__(self, box, folder, ai=None):
        from station import brains
        from station.jobfile import JobFile

        self.box, self.folder = box, Path(folder)
        if not (self.folder / "cell.json").exists():
            cameras = {view: {"source": "realsense:" + serial} for view, serial in SERIALS.items()}
            known = {"cameras": cameras, "known": {"by": "person", "cameras": {view: one["source"] for view, one in cameras.items()}}}
            # The Office says which setup it is, and nobody says anything else. Only grey pictures show nothing.
            (self.folder / "cell.json").write_text(json.dumps({"setup": "abc-box", **({} if box.draw else known)}))
        if ai:
            brains.keep(folder, dict(name="pretend", kind="chat", url=ai.url, model="script"))
        if not JobFile(self.folder / "job").path.exists():
            JobFile(self.folder / "job").write(title="Tidy", do="Put the red block in the white tray.", right="The red block lies in the tray.")
        self.log = open(self.folder / "window.txt", "a+b")
        self.process = subprocess.Popen(
            [sys.executable, "-u", *self.words(folder)], stdout=self.log, stderr=self.log,
            cwd=Path(__file__).resolve().parent.parent, env={**os.environ, PLACE: str(box.place), "FULLSHIFT_PRETEND_BOX": f"{os.getpid()}-{Path(box.place).name[-12:]}-"}, start_new_session=True)
        self.url, self.from_here = None, self.log.tell()

    def words(self, folder):
        return "-m", "examples.virtual_box", "--inside", str(folder), "--no-browser"

    def window(self):
        """What its window says."""
        return re.sub(r"\x1b\[\d*m", "", (self.folder / "window.txt").read_bytes()[self.from_here :].decode(errors="replace"))

    def open(self, seconds=60):
        """Wait for its page. False if it ended or does not get that far."""
        until = time.monotonic() + seconds
        while time.monotonic() < until and self.process.poll() is None:
            found = re.search(r"The robot's page: (\S+)", self.window())
            if found:
                self.url = found[1]
                return True
            time.sleep(0.1)
        return False

    def measure(self):
        """What somebody can still do at the page if the robot cannot measure itself: the sizes by ruler, and seven marks on
        the table for the camera above.

        They click a pixel beside each mark, and their ruler is two millimetres off. Returns how far off the page finds the
        worst mark, in millimetres, or the trouble."""
        for key, value in (("right_foot", [0, -0.61, 0]), ("room", ROOM), ("blocks", BLOCKS)):
            self.call("size", key=key, value=value)
        chance = self.box.random
        for _ in range(6):  # "Take them again", as often as a patient person would
            self.call("still")
            marks = []
            for x, y in ((0.3, 0.2), (0.5, 0.15), (0.6, -0.1), (0.22, -0.15), (0.5, -0.3), (0.22, -0.45), (0.5, -0.6)):
                at = [v + chance.normal(0, 1) for v in self.box.pixel("above", (x, y, ROOM[2][0]))]
                marks.append(dict(at=at, place=[v + chance.normal(0, 0.002) for v in (x, y)]))
            answer = self.call("learn", view="above", marks=marks)
            if "worst" in answer:
                return answer["worst"]
        return answer["trouble"]

    def call(self, path="state", **body):
        """What the page shows, or after a press the trouble that it tells."""
        data = None if path == "state" else json.dumps(body).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(self.url + path, data), timeout=20) as reply:
                return json.loads(reply.read())
        except urllib.error.HTTPError as problem:
            return json.loads(problem.read())

    def until(self, *phases, seconds=60):
        until = time.monotonic() + seconds
        while (now := self.call())["phase"] not in phases:
            if time.monotonic() > until:
                raise TimeoutError(f"Still {now['phase']}: {now['why']}")
            time.sleep(0.05)
        return now

    def end(self, how=signal.SIGKILL):
        """End it at once, or with another signal as Ctrl-C would."""
        self.process.send_signal(how)
        if how == signal.SIGKILL:
            self.process.wait()
            self.log.close()


def main(words):
    if words[:1] == ["--inside"]:
        stand_in()
        sys.argv = ["station.robot", *words[1:]]
        return runpy.run_module("station.robot", run_name="__main__", alter_sys=True)
    if len(words) != 1:
        raise SystemExit(__doc__)
    folder = Path(words[0])
    folder.mkdir(parents=True, exist_ok=True)
    box, ai = Box(THINGS), Ai()
    program = Program(box, folder, ai)
    try:
        if not program.open():
            raise SystemExit(program.window())
        print(f"The page of the pretend box: {program.url}", flush=True)
        for line in sys.stdin:
            try:
                kind, *rest = line.split()
                if kind == "motor":
                    side, number, how = SIDES.index(rest[0]), int(rest[1]) - 1, rest[2]
                    motor = box.motors[side][number]
                    motor.silent, motor.code = how == "silent", int(how, 16) if how.startswith("0x") else motor.code
                    motor.hot = float(how) if how.isdigit() else None
                else:
                    {"guard": box.door, "power": lambda how: box.power(how == "on"), "camera": box.camera,
                     "bus": lambda side, how: box.bus(SIDES.index(side), how == "on")}[kind](*rest)
            except (KeyError, ValueError, TypeError, IndexError):
                print("Say: guard open|shut|pulled, power on|off, camera above|wrist|wrist2 on|off|stuck, bus left|right on|off, "
                      "motor left|right 1-7 silent|0xE|80|well", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        program.end()
        ai.close()
        box.close()


THINGS = {"red block": dict(kind="block", colour="red", at=(0.35, -0.08), turn=15),
          "tray": dict(kind="tray", colour="white", at=(0.36, -0.32), size=0.24)}

if __name__ == "__main__":
    main(sys.argv[1:])
