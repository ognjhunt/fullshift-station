"""Local controller integration. Import in the *existing* robot process, never open another bus.

I2RT 1.1.2 exposes joint readings and per-motor reply times. Its startup and
gripper checks don't establish joint accuracy. Only publish a service result
when the selected setup has one from an independent, approved source.
"""
import math
import os
from pathlib import Path
import re
import time

from .files import read_json, write_json
from .robot_check import count, take_request
from .vendor_report import publish

YAMS = {"yam": 6, "yam_pro": 6, "yam_ultra": 6, "yam_ultra_2": 6, "big_yam": 6,
        "yam_7dof_left": 7, "yam_7dof_right": 7}
# Arms at rest or at work read a hair outside the model's range: up to 0.009 rad in 54,378 readings of two
# YAMs (RoboColosseum, October 2026). The maker's own start-up check allows 0.1.
SLACK = 0.02


def _class(obj):
    return type(obj).__module__ + "." + type(obj).__name__


def _finite(values):
    return all(not isinstance(x, (str, bytes, bool)) and math.isfinite(float(x)) for x in values)


def _joint_snapshot(arm):
    """Use cached SDK state only. No factory, serial/CAN, activation, zero or command APIs."""
    info = arm.get_robot_info()
    kind = _class(arm)
    chain = getattr(arm, "motor_chain", None)
    simulated = (info.get("sim") is True or kind == "i2rt.robots.sim_robot.SimRobot"
                 or _class(chain) == "i2rt.robots.sim_motor_chain.SimMotorChain")
    if not simulated and (kind != "i2rt.robots.motor_chain_robot.MotorChainRobot"
                           or _class(chain) != "i2rt.motor_drivers.dm_driver.DMChainCanInterface"):
        return "unknown", 0
    if not simulated and getattr(chain, "running", True) is False:
        return "fault", 0
    joints = tuple(arm.get_joint_pos())
    axes = info.get("gripper_index")
    axes = len(joints) if axes is None else int(axes)
    if axes not in (6, 7) or len(joints) not in (axes, axes+1) or not _finite(joints):
        return "incomplete", 0
    if simulated:
        return "simulation", axes
    model = getattr(info.get("arm_type"), "value", info.get("arm_type"))
    if YAMS.get(model) != axes:
        return "unknown", axes
    # DMChainCanInterface.read_states copies its most recent replies, including
    # each motor's actual receive timestamp. A repeated read is not a heartbeat.
    states = chain.read_states()
    if len(states) != len(joints) or len({m.id for m in states}) != len(joints):
        return "incomplete", axes
    now = time.time()
    if any(not _finite((m.timestamp, m.pos)) or not 0 <= now - m.timestamp < 3 for m in states):
        return "stale", axes
    if any(m.error_code != "0x1" for m in states):
        return "fault", axes
    limits = info.get("joint_limits")
    if limits is None or len(limits) < axes:
        return "incomplete", axes
    for angle, bounds in zip(joints[:axes], limits):
        if len(bounds) != 2 or not _finite(bounds) or not bounds[0] - SLACK <= angle <= bounds[1] + SLACK:
            return "limits", axes
    return "responding", axes


def state(arm):
    """One word for the health of a running I2RT arm. Only "responding" is a real arm that answers."""
    return _joint_snapshot(arm)[0]


def _assigned(folder, job, setup, drivers):
    facts = read_json(Path(folder) / "station.json")
    if not isinstance(facts, dict) or facts.get("name") != job:
        return None
    p = facts.get("equipment")
    if (not isinstance(p, dict) or p.get("id") != setup or p.get("driver") not in drivers
            or type(count(p)) is not int or count(p) not in (1, 2)):
        return None
    return dict(id=setup, driver=p["driver"], armCount=count(p))


class Controller:
    """One observer per installed controller session. Call tick from a non-realtime loop."""

    drivers = ("i2rt", "vendor", "anvil")

    @classmethod
    def from_package(cls):
        """Use only the assigned IDs from the extracted on-site package, never a job-supplied path."""
        job = read_json(Path(__file__).resolve().parents[1] / "job.json")
        profile = job.get("hardware") if isinstance(job, dict) else None
        if not isinstance(profile, dict):
            raise ValueError("Open the extracted Station package for this installation first.")
        observer = cls(job.get("id"), profile.get("id"))
        if observer.profile["driver"] != profile.get("driver") or count(observer.profile) != count(profile):
            raise ValueError("The running Station has a different controller assignment.")
        return observer

    def __init__(self, job, setup, *, folder=None):
        if not (isinstance(job, str) and isinstance(setup, str)
                and re.fullmatch("FS-[0-9A-F]{12}", job) and re.fullmatch("HW-[0-9A-F]{12}", setup)):
            raise ValueError("Use the assigned job and hardware references.")
        self.job, self.setup = job, setup
        base = Path.home() / ".local/share"
        roots = [base / name / job / "data" for name in ("fullshift-stations", "fullshift-v2/stations")]
        if os.environ.get("FULLSHIFT_STATIONS"):
            roots = [Path(os.environ["FULLSHIFT_STATIONS"])]
        choices = ([Path(folder)] if folder is not None else
                   [f.parent for root in roots for f in root.glob("*/station.json")])
        assigned = [(f, _assigned(f, job, setup, self.drivers)) for f in choices]
        found = [(f, p) for f, p in assigned if p]
        if len(found) != 1:
            raise ValueError("Open the matching Station first. Select its local folder if there are two copies.")
        self.folder, self.profile = found[0]
        self.connection = os.urandom(16).hex()
        self._arms = None
        self._last = float("-inf")

    def _check(self):
        if self.profile != _assigned(self.folder, self.job, self.setup, self.drivers):
            raise ValueError("Station changed. Pair the assigned hardware again.")
        token = take_request(self.folder, self.profile)
        now = time.monotonic()
        if not token and now - self._last < 2:
            return None
        self._last = now
        return token or ""

    def tick(self, arms, *, results=None, protection=None):
        """For I2RT. One call per second in the existing process. Pass live service results if available.

        results is a function returning one bool per arm, in the approved order.
        When absent, Station shows joint health but cannot grant calibration.
        """
        if self.profile["driver"] != "i2rt":
            raise ValueError("These SDK readings need the I2RT setup.")
        token = self._check()
        if token is None:
            return False
        try:
            arms = tuple(arms)
            chains = [getattr(a, "motor_chain", None) for a in arms]
            if (len(arms) != count(self.profile) or len(set(map(id, arms))) != len(arms)
                    or len({id(c if c is not None else a) for a, c in zip(arms, chains)}) != len(arms)
                    or (self._arms is not None and not all(a is b for a, b in zip(self._arms, arms)))):
                raise ValueError("Use one distinct running I2RT object per assigned arm, in the same order.")
            self._arms = arms
            rows = []
            for arm in arms:
                try:
                    rows.append(_joint_snapshot(arm))
                except Exception:
                    rows.append(("fault", 0))
            simulated = any(state == "simulation" for state, _ in rows)
            fault = any(state in ("fault", "limits") for state, _ in rows)
            connected = all(state == "responding" for state, _ in rows)
            checked = None
            if connected and results is not None:
                checked = results()
                if checked is not None and (not isinstance(checked, (tuple, list)) or len(checked) != len(arms)):
                    raise ValueError("Supply the actual check result for every arm.")
            publish(self.folder, self.profile, connected=connected, simulated=simulated,
                    fault=fault, connection=self.connection, calibrated=checked is not None,
                    arm_results=checked, _reply=token or None, _health=rows,
                    protection=protection() if protection is not None else None)
            return True
        except Exception:
            write_json(self.folder / "robot-status.json", {}, private=True)
            raise

    def report(self, inspect):
        """For another maker's existing loop. Only an explicit manufacturer response can pass."""
        if self.profile["driver"] == "i2rt":
            raise ValueError("Use tick with the running YAM objects.")
        token = self._check()
        if token is None:
            return False
        try:
            fields = inspect()
            if not isinstance(fields, dict) or "simulated" not in fields:
                raise ValueError("Supply the controller's explicit simulation flag.")
            publish(self.folder, self.profile, connection=self.connection, _reply=token or None, **fields)
            return True
        except Exception:
            write_json(self.folder / "robot-status.json", {}, private=True)
            raise

    def disconnect(self):
        """Invalidate our own last status. Never close or stop the manufacturer's equipment."""
        path = self.folder / "robot-status.json"
        row = read_json(path)
        if isinstance(row, dict) and row.get("connection") == self.connection:
            write_json(path, {}, private=True)
