"""Movement for two I2RT YAM arms, only while Station keeps renewing its permit.

For the one trusted process that already holds both arms. Nothing here opens a CAN bus, zeroes, homes or
powers an arm. The order is always left, then right: six joints in radians and the gripper from 0 (closed)
to 1 (open), as the maker's SDK reads them.

Any doubt ends in a hold: both arms stay where they are, under power, until somebody restarts the program.
These arms have no brakes, so cutting their power drops them. This is not a safety controller. The guard
around the cell and its stop button protect people, whatever happens in here.
"""

import math
import os
import threading
import time

from . import manufacturer, workcell

GRIPPERS = (6, 13)
JOINTS = tuple(k for k in range(14) if k not in GRIPPERS)
LEASE = 1.8  # the longest permit Station gives at once
BEAT = 0.01


class Held(RuntimeError):
    """The arms are on hold. The message says why."""


def between(a, b, share):
    return tuple(x + (y - x) * share for x, y in zip(a, b))


class Gap:
    """Whether two YAM arms are at least `gap` metres apart, by the maker's model of its two-arm station.

    `share` asks for a part of that gap. Arms trail their setpoints, so what is planned needs all of it and
    where they are needs half.

    It knows the arms, their grippers and wrist cameras. It knows nothing of the table, of what a gripper
    holds or of anything else in the cell, so leave room for those in `gap`.
    """

    def __init__(self, *, gap, spacing=0.61, gripper="linear_4310"):
        if not (workcell.number(gap) and 0.01 <= gap <= 0.3 and workcell.number(spacing) and 0.3 <= spacing <= 2):
            raise ValueError("Measure the distance between the two arm bases and choose a gap.")
        if gripper not in ("linear_4310", "crank_4310"):
            raise ValueError("The maker has no two-arm model with this gripper.")
        import i2rt
        import mujoco

        name = "yam_station_" + gripper + "_d405"
        folder = os.path.join(os.path.dirname(i2rt.__file__), "robot_models", "station", name)
        spec = mujoco.MjSpec.from_file(os.path.join(folder, name + ".xml"))
        self.gap, self.gripper, self.lock, self.mujoco = gap, gripper, threading.Lock(), mujoco

        def mark(body, side):
            if body.name.startswith(("left_", "right_")):
                side = body.name.split("_")[0]
            elif body.name == "top_camera":
                side = None
            if body.name == "right_base":
                body.pos = [0, -spacing, 0]
            for shape in body.geoms:
                solid = bool(shape.contype)
                shape.contype = int(solid and side == "left")
                shape.conaffinity = int(solid and side == "right")
                shape.margin = gap
            for child in body.bodies:
                mark(child, side)

        mark(spec.worldbody, None)
        self.model = spec.compile()
        self.data = mujoco.MjData(self.model)
        joints = [[self.model.joint(f"{side}_joint{n}") for n in range(1, 9)] for side in ("left", "right")]
        self.arms = [[j.qposadr[0] for j in arm[:6]] for arm in joints]
        self.fingers = [[(j.qposadr[0], j.range[1]) for j in arm[6:]] for arm in joints]
        if not (self.model.geom_contype.any() and self.model.geom_conaffinity.any()):
            raise ValueError("The maker's model has no shapes to compare.")

    def fits(self, arms):
        """The model is of two standard YAMs. A Pro, Ultra or BIG YAM has another shape."""
        for arm in arms:
            info = arm.get_robot_info()
            kinds = [getattr(info.get(k), "value", info.get(k)) for k in ("arm_type", "gripper_type")]
            if kinds != ["yam", self.gripper]:
                return False
        return True

    def __call__(self, pose, share=1.0):
        with self.lock:
            for k in (0, 1):
                part = pose[7 * k : 7 * k + 7]
                for place, angle in zip(self.arms[k], part):
                    self.data.qpos[place] = angle
                for place, wide in self.fingers[k]:
                    self.data.qpos[place] = min(max(part[6], 0), 1) * wide
            self.mujoco.mj_kinematics(self.model, self.data)
            self.mujoco.mj_comPos(self.model, self.data)
            self.mujoco.mj_collision(self.model, self.data)
            return not (self.data.contact.dist < self.gap * share).any()


class Pair:
    """The guard that `station.intelligence.PolicyRun` asks for, for two YAM arms.

    cameras()    the newest picture of each view: (when it was taken, time.monotonic; {view: JPEG bytes}).
    interlock()  True only while the guard is closed and the stop is released. It must answer at once.
    apart(pose, share)  True only while the arms are far enough from each other. Use `Gap`.
    lag          how far a joint may trail its setpoint before the arm counts as blocked. These arms are
                 soft: up to 0.39 rad was normal in 75 public runs. The gripper is not checked, as it trails
                 whenever it holds something.
    A job is over when both arms are back in the start pose for `rest` seconds.
    """

    def __init__(self, left, right, *, cameras, interlock, apart, home, limits, step, max_age,
                 lag=0.5, near=0.25, rest=1.0, clock=time.monotonic):
        self.arms = (left, right)
        self.home, self.limits, self.step = tuple(home), tuple(map(tuple, limits)), tuple(step)
        if (
            left is right
            or not all(callable(x) for x in (cameras, interlock, apart))
            or not workcell.vector(self.home, 14)
            or not workcell.vector(self.step, 14)
            or len(self.limits) != 14
            or not all(workcell.vector(v, 2) and v[0] < v[1] for v in self.limits)
            or not all(lo <= x <= hi and d > 0 for x, (lo, hi), d in zip(self.home, self.limits, self.step))
            or not all(workcell.number(x) for x in (lag, near, rest, max_age))
            or not (0 < near < lag <= 1 and 0.5 <= rest <= 10 and 0 < max_age <= 0.8)
        ):
            raise ValueError("Check both arms and their measured limits.")
        self.cameras, self.interlock, self.apart, self.clock = cameras, interlock, apart, clock
        self.lag, self.near, self.rest, self.max_age = lag, near, rest, max_age
        self.lock = threading.RLock()
        self.fault = self.attempt = self.rows = self.finished = None
        self.until = self.played = self.sequence = self.hz = 0
        self.gone, self.back, self.used = False, None, set()
        self.target = self._read()
        self.beaten = clock()
        if not self._at_home(self.target):
            raise ValueError("Put both arms in the start pose by hand first.")
        self._stop, self._thread = threading.Event(), None

    # ------------------------------------------------------------ the arms

    def _read(self):
        pose = []
        for arm in self.arms:
            joints = [float(x) for x in arm.get_joint_pos()]
            if len(joints) != 7:
                raise ValueError("Each arm needs six joints and a gripper.")
            pose += joints
        if not all(map(math.isfinite, pose)):
            raise ValueError("Missing joint reading.")
        return tuple(pose)

    def _send(self, pose):
        for k, arm in enumerate(self.arms):
            arm.command_joint_pos(list(pose[7 * k : 7 * k + 7]))
        self.target = tuple(pose)

    def _hold(self, why):
        """Stop both arms where they are. The first reason is kept. Returns whether both took it."""
        self.fault = self.fault or why
        self.rows, self.until = None, 0
        held = True
        target = list(self.target)
        for k, arm in enumerate(self.arms):
            try:  # one arm that fails must not keep the other one moving
                here = [float(x) for x in arm.get_joint_pos()]
                if len(here) != 7 or not all(map(math.isfinite, here)):
                    raise ValueError
                here[6] = target[7 * k + 6]  # never let go of what it holds
                arm.command_joint_pos(here)
                target[7 * k : 7 * k + 7] = here
            except Exception:
                held = False
        self.target = tuple(target)
        return held

    def _at_home(self, pose):
        return all(abs(pose[k] - self.home[k]) <= self.near for k in JOINTS)

    def _clear(self, rows):
        """Whether the whole way through these setpoints keeps the arms apart, not only its corners."""
        last = self.target
        for row in rows:
            parts = max(1, math.ceil(max(abs(row[k] - last[k]) for k in JOINTS) / 0.05))
            if not all(self.apart(between(last, row, n / parts), 1.0) is True for n in range(1, parts + 1)):
                return False
            last = row
        return True

    # ------------------------------------------------------------ the loop

    def run(self):
        """Start the loop that moves the arms. It asks for nothing by itself."""
        if self._thread:
            raise ValueError("This pair is running already.")
        self._thread = threading.Thread(target=self._loop, name="yam-pair", daemon=True)
        self._thread.start()
        return self

    def _loop(self):
        while not self._stop.wait(BEAT):
            self.beat()

    def beat(self):
        """One turn: check everything, then move a little. Late turns slow the arms and never make them jump."""
        with self.lock:
            now = self.clock()
            passed, self.beaten = now - self.beaten, now
            if self.fault or not self.attempt or self.finished:
                return
            try:
                if passed > 0.5:
                    return self._hold("The control program was interrupted.")
                if self.interlock() is not True:
                    return self._hold("The guard is open or the stop is pressed.")
                if now >= self.until:
                    return self._hold("Station stopped renewing the permit.")
                pose = self._read()
                if any(abs(pose[k] - self.target[k]) > self.lag for k in JOINTS):
                    return self._hold("An arm does not follow. Look for something in its way.")
                if self.apart(pose, 0.5) is not True:
                    return self._hold("The arms came too close to each other.")
                if self.rows:
                    self.played += min(passed, 3 * BEAT) * self.hz
                    k = int(self.played)
                    if k >= len(self.rows) - 1:
                        self._send(self.rows[-1])
                        self.rows = None
                    else:
                        self._send(between(self.rows[k], self.rows[k + 1], self.played - k))
                if not self._at_home(pose):
                    self.gone, self.back = True, None
                elif self.gone:
                    self.back = self.back or now
                    if now - self.back >= self.rest:
                        self.rows, self.finished = None, now
            except Exception:
                self._hold("An arm or the guard did not answer.")

    def close(self):
        """End the loop. The arms keep holding their last setpoint until the maker's program lets go."""
        with self.lock:
            if self.attempt and not self.finished:
                self._hold("The control program ended.")
        self._stop.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=2)

    # ------------------------------------------------------------ what Station's executor asks

    def protected(self):
        with self.lock:
            try:
                return bool(
                    not self.fault
                    and self.clock() - self.beaten < 0.3
                    and self.interlock() is True
                    and all(manufacturer.state(arm) in ("responding", "simulation") for arm in self.arms)
                )
            except Exception:
                return False

    def start(self, label, attempt, seconds):
        with self.lock:
            if self.fault or self.attempt or attempt in self.used or not workcell.label(attempt):
                return False
            pose = self._read()
            if not self._at_home(pose) or self.apart(pose, 1.0) is not True or not self.protected():
                return False
            self._send(pose)
            self.used.add(attempt)
            self.attempt, self.finished, self.rows = attempt, None, None
            self.gone, self.back, self.sequence = False, None, 0
            return self.renew(attempt, seconds)

    def renew(self, attempt, seconds):
        with self.lock:
            if self.fault or attempt != self.attempt or not workcell.number(seconds) or not 0 < seconds <= LEASE:
                return False
            self.until = self.clock() + seconds
            return True

    def stop(self, attempt):
        with self.lock:
            return self._hold("Station withdrew the permit.")

    # ------------------------------------------------------------ what the AI connection asks

    def _current(self, attempt):
        if self.fault:
            raise Held(self.fault)
        if not attempt or attempt != self.attempt:
            raise Held("That job is not running.")

    def needs_chunk(self, attempt):
        with self.lock:
            self._current(attempt)
            return not self.finished and not self.rows

    def commanded(self, attempt):
        with self.lock:
            self._current(attempt)
            return self.target

    def observe(self, attempt):
        taken, images = self.cameras()
        with self.lock:
            self._current(attempt)
            return min(taken, self.clock()), self._read(), images

    def submit(self, attempt, sequence, captured, hz, rows):
        """Take one stretch of setpoints, or hold. Checked again here, whatever was checked before."""
        rows = tuple(map(tuple, rows))
        with self.lock:
            self._current(attempt)
            last, sound = self.target, bool(rows)
            for row in rows:
                sound = sound and workcell.vector(row, 14) and all(
                    lo <= x <= hi and abs(x - was) <= most + 1e-6
                    for x, was, (lo, hi), most in zip(row, last, self.limits, self.step)
                )
                last = row
            now = self.clock()
            if (
                not sound
                or self.finished
                or self.rows
                or sequence != self.sequence
                or type(hz) is not int
                or not 1 <= hz <= 100
                or len(rows) > 2 * hz
                or not 0 <= now - captured <= self.max_age
                or now >= self.until
            ):
                self._hold("The next movement was refused.")
                return False
            if not self._clear(rows):
                self._hold("The next movement would bring the arms too close to each other.")
                return False
            self.rows, self.played, self.hz = (self.target,) + rows, 0, hz
            self.sequence += 1
            return True

    # ------------------------------------------------------------ what Station's job reader asks

    def report(self):
        """The part of `workcell.Runner.tick` that the arms know. The program adds its identity and tool."""
        with self.lock:
            if self.finished and not self.fault and self.clock() - self.finished >= 2:
                self.attempt = self.finished = None  # long enough for Station to have read it
            phase = ("failed" if self.fault else "completed" if self.finished
                     else "running" if self.attempt else "ready")
            pose = self._read()
            return dict(
                phase=phase,
                attempt=self.attempt,
                at=time.time(),
                simulated=any(manufacturer.state(arm) == "simulation" for arm in self.arms),
                joints=[pose[k] for k in JOINTS],
                jointUnit="rad",
            )
