"""Raised-start positioning for the private, three-view NexArm installation.

No USB, page gestures, network, saved requests or timers. The controller must own
the motion lease, stop channel and camera acquisition. The web app uses preview
only. An approach never approves calibration, applies a profile or starts a run.
"""
import time
from dataclasses import dataclass
from threading import Lock

from .nexarm_status import START, inspect, number

ROLES = ("above", "side", "robot")
# The bench's near-home and level bounds only limit where a short approach
# can originate. They do not replace the narrower calibration acceptance window.
NEAR_MM, NEAR_DEG = 15, 5
JITTER = dict(x=1, y=1, z=1, pitch=.4, roll=.4, claw=.4)


class Hold(ValueError):
    pass


def pose_ok(pose):
    return isinstance(pose, dict) and all(number(pose.get(k)) for k in START)


def at_start(pose):
    return pose_ok(pose) and all(abs(pose[k]-goal) <= tol for k, (goal, tol) in START.items())


def same(a, b):
    return pose_ok(a) and pose_ok(b) and all(abs(a[k]-b[k]) <= JITTER[k] for k in START)


def plan(pose):
    """A fixed, single lifted approach only. No downward or sideways recovery, roll or grasp."""
    if not pose_ok(pose):
        raise Hold("pose")
    if not -50 <= pose["claw"] <= -46:
        raise Hold("range")
    if at_start(pose):
        return {}
    if (abs(pose["x"]-200) > NEAR_MM or not 200-NEAR_MM <= pose["z"] <= 200
            or abs(pose["pitch"]) > NEAR_DEG or abs(pose["y"]) > START["y"][1]
            or abs(pose["roll"]) > START["roll"][1]):
        raise Hold("range")
    # Do not ask this shoulder to make a tiny lift. Leave an in-range height alone.
    goal = {k: pose[k] for k in START}
    for axis in ("x", "z", "pitch"):
        target, tolerance = START[axis]
        if abs(pose[axis]-target) > tolerance:
            goal[axis] = target
    if not at_start(goal) or goal["z"] <= pose["z"]:
        raise Hold("range")
    return goal


def preview(pose):
    try:
        goal = plan(pose)
    except Hold as error:
        return {"state": str(error)}
    if not goal:
        return {"state": "at_start"}
    return {"state": "planned", "change": {k: round(goal[k]-pose[k], 1)
                                           for k in START if goal[k] != pose[k]}}


@dataclass(frozen=True)
class Observation:
    """A synchronized sample from the bench. Optical travel must be independently measured."""
    at: float
    connection: str
    setup: str
    status: dict
    cameras: tuple  # (device identity, frame sequence) in ROLES order
    matches: tuple
    clear: bool
    empty: bool

    def pose(self, now):
        if (not number(self.at) or not 0 <= now-self.at < 1 or not self.connection or not self.setup
                or self.clear is not True or self.empty is not True):
            raise Hold("unconfirmed workspace or stale sample")
        if (len(self.cameras) != 3 or len({device for device, _ in self.cameras}) != 3
                or any(not device or type(seq) is not int or seq < 0 for device, seq in self.cameras)
                or len(self.matches) != 3 or not all(m is True for m in self.matches)):
            raise Hold("unconfirmed camera views")
        status = self.status
        check = status.get("station_check") or {}
        if (check.get("phase") != "idle" or check.get("reserved") is not False
                or inspect(status)[1].get("stage") not in ("position", "start")):
            raise Hold("bench unavailable")
        return dict(status["arm"]["pose"])


class Approach:
    """One attempt in one controller session. Implements the bench's command/observe contract."""
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self._claim = Lock()
        self.stage = "new"

    def _sample(self, controller):
        if self.stop.is_set():
            raise Hold("stop")
        sample = controller.sample()
        pose = sample.pose(self.clock())
        if self.stop.is_set():
            raise Hold("stop")
        previous = self.previous
        if previous is not None:
            if (sample.connection != previous.connection or sample.setup != previous.setup
                    or sample.at <= previous.at or any(d != old or frame <= prior
                        for (d, frame), (old, prior) in zip(sample.cameras, previous.cameras))):
                raise Hold("connection, camera or sample changed")
        self.previous = sample
        return pose

    def run(self, controller, stop):
        """Called once by the local controller, never by an HTTP read or a background poll.

        position_once must use the controller's existing stop/deadline handling,
        call command immediately before dispatch, and observe on settled feedback.
        """
        if not self._claim.acquire(blocking=False):
            raise Hold("attempt consumed")
        self.stop, self.previous = stop, None
        self.stage = "checking"
        try:
            first = self._sample(controller)
            self.before = self._sample(controller)
            if not same(first, self.before) or plan(first) != plan(self.before):
                raise Hold("unsettled start")
            self.goal = plan(self.before)
            if not self.goal:
                self.stage = "already_at_start"
                return self.stage
            self.baseline = self.previous
            self.deadline = self.baseline.at + 1
            self.stage = "prepared"
            controller.position_once(dict(self.goal), self, stop, self.deadline)
            if self.stage != "measured" or stop.is_set():
                raise Hold("no settled feedback")
            after = self._sample(controller)
            if not same(after, self.end) or not at_start(after):
                raise Hold("position changed after approach")
            # The optical reader sees only the image pair. Never pass it the goal or encoder delta.
            travel = controller.optical_travel(self.baseline.cameras, self.previous.cameras)
            for k in ("x", "z", "pitch"):
                delta = self.end[k] - self.before[k]
                if (not isinstance(travel, dict) or not number(travel.get(k))
                        or abs(travel[k]-delta) > max(1 if k == "pitch" else 2, .3*abs(delta))):
                    raise Hold("camera travel disagrees")
            final = self._sample(controller)
            if not same(final, after) or not at_start(final):
                raise Hold("unsettled arrival")
            self.stage = "positioned"
            return self.stage
        except BaseException:
            self.stage = "held"
            raise

    def command(self, before, goal):
        if self.stage != "prepared":
            self.stage = "held"
            raise Hold("no pending approach")
        self.stage = "held"
        if (self.stop.is_set() or self.clock() >= self.deadline or not same(before, self.before)
                or goal != self.goal or plan(before) != self.goal):
            raise Hold("start changed or expired")
        self.stage = "sent"
        return dict(self.goal)

    def observe(self, row):
        if self.stage != "sent":
            self.stage = "held"
            raise Hold("unexpected observation")
        self.stage = "held"
        if (self.stop.is_set() or row.get("sent") is not True or row.get("outcome") != "reached"
                or row.get("correction") or row.get("hold") or row.get("target") != self.goal
                or row.get("wire_target") != self.goal or not same(row.get("before"), self.before)
                or not at_start(row.get("pose"))):
            raise Hold("unconfirmed move")
        self.end = dict(row["pose"])
        for k in START:
            expected = self.goal[k]-self.before[k]
            actual = self.end[k]-self.before[k]
            if expected and not .55 <= actual/expected <= 1.45:
                raise Hold("unexpected travel")
            if not expected and abs(actual) > JITTER[k]:
                raise Hold("unexpected drift")
        ticks = [row.get(k) for k in ("before_servos", "servos")]
        if (any(not isinstance(t, (list, tuple)) or len(t) != 6 or not all(map(number, t)) for t in ticks)
                or ticks[1][1]-ticks[0][1] <= 3):
            raise Hold("shoulder lift unconfirmed")
        self.stage = "measured"
