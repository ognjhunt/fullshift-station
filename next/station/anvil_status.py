"""Read-only Anvil Web v2 status. No activation, bus scan, key or calibration command."""
from datetime import datetime
from http.client import HTTPException
import math
import time

from .robot_check import count


def _vector(row, length):
    return (isinstance(row, list) and len(row) == length
            and all(type(x) in (int, float) and math.isfinite(x) for x in row))


def _layout(workcell, expected):
    arms = (workcell.get("robot") or {}).get("arms")
    if not isinstance(arms, list) or len(arms) != expected:
        return None
    links, lengths = set(), []
    for arm in arms:
        description = arm.get("description") or {}
        bus = arm.get("bus")
        if (arm.get("role") != "follower" or description.get("family") != "openyam"
                or not isinstance(bus, str) or not bus or bus in links):
            return None
        links.add(bus)
        joints = description.get("joints")
        if not isinstance(joints, list) or len(joints) != 6:
            return None
        gripper = description.get("gripper")
        if gripper is not None and (not isinstance(gripper, dict) or not gripper.get("joint")):
            return None
        lengths.append(len(joints) + int(gripper is not None))
    return lengths


def _service(mem, health, cell, get):
    """Look up the same automatic plan as Anvil Web. No commands or joint angles leave Anvil."""
    run = mem.get("robot_check")
    if not run:
        return
    versions = tuple(arm["description"].get("version") for arm in cell["robot"]["arms"])
    if any(type(v) is not int or not 0 < v < 1000 for v in versions):
        return
    # Cache this informational result for one click, only for this set of builds.
    if run.get("anvil_versions") != versions:
        plans = {}
        for version in set(versions):
            try:
                value = get(8026, f"/api/v1/zeroing/plan?variant=openyam%2Fv{version}")
                steps = value.get("steps")
                plans[version] = (len(steps) if isinstance(steps, list) and steps
                                  and all(isinstance(step, dict) and "step" in step for step in steps) else None)
            except (AttributeError, OSError, HTTPException, ValueError, TypeError):
                plans[version] = None
        run.update(anvil_versions=versions, anvil_plans=[plans[v] for v in versions])
    health["plans"] = run["anvil_plans"]


def after_start(mem, data):
    """A result published before this Anvil session cannot verify a newly started arm."""
    try:
        began = datetime.fromisoformat(mem["anvil_clock"][0].replace("Z", "+00:00"))
        return began.tzinfo is not None and began.timestamp() <= data["at"]
    except (ValueError, TypeError, KeyError, OverflowError):
        return False


def read(mem, profile, get):
    status = get(8026, "/api/v1/robot")
    tcp = status.get("tcp")
    q = status.get("q_rad")
    health = {}
    if isinstance(tcp, list) and isinstance(q, list):
        health.update(tools=sum(isinstance(x, dict) for x in tcp),
                      axes=sum(type(x) in (int, float) and math.isfinite(x) for x in q),
                      home=status.get("homed") is True)
        mem["maker_health"] = {"anvil": health}
    expected = count(profile)
    cell = None
    if status and mem.get("robot_check") and not status.get("faults"):
        # A service plan is useful even before homing, including on a simulated workcell.
        try:
            cell = get(8026, "/api/v1/workcell")
            if _layout(cell, expected):
                _service(mem, health, cell, get)
                mem["maker_health"] = {"anvil": health}
        except (AttributeError, OSError, HTTPException, ValueError, TypeError):
            cell = {}
    if status.get("sim") is True:
        return "sim"
    if (status.get("faults") or status.get("hardware_unsupported") or status.get("unreachable_links")
            or status.get("error") or status.get("collisions") or status.get("fault_tick") or status.get("phase") in ("failed", "estopped")
            or (status.get("protection") or {}).get("action") in ("hold","park","disable")):
        return "fault"
    if status.get("sim") is not False or status.get("phase") != "up":
        return "offline"
    if status.get("homed") is not True:
        mem["robot_detail"] = "home"
        return "check"
    if status.get("started_despite"):
        mem["robot_detail"] = "readiness"
        return "check"
    # The tick is the manufacturer's monotonic time, not wall time. Measure
    # progress within a session, never compare clocks across two computers.
    session, tick = status.get("up_since"), status.get("t_ns")
    if not isinstance(session, str) or not session or type(tick) is not int or tick <= 0:
        mem["robot_detail"] = "telemetry"
        return "check"
    now = time.monotonic()
    last = mem.get("anvil_clock")
    if last and last[0] != session:
        mem.pop("confirmed", None)
    if last and last[0] == session and (tick < last[1] or (tick == last[1] and now-last[2] >= 3)):
        mem["robot_detail"] = "expired"
        return "offline"
    if not last or last[:2] != (session, tick):
        mem["anvil_clock"] = (session, tick, now)
    if not isinstance(tcp, list) or len(tcp) != expected:
        mem["robot_detail"] = "count"
        return "check"
    if (any(not isinstance(part, dict) or not _vector(part.get("position_m"),3)
            or not _vector(part.get("orientation"),4) for part in tcp)
            or not isinstance(q, list) or not _vector(q,len(q))):
        mem["robot_detail"] = "telemetry"
        return "check"
    layout = _layout(cell if cell is not None else get(8026, "/api/v1/workcell"), expected)
    if not layout:
        mem["robot_detail"] = "layout"
        return "check"
    if len(q) != sum(layout):
        mem["robot_detail"] = "telemetry"
        return "check"
    zero = get(8026, "/api/v1/zeroing")
    if (not zero or zero.get("polling") is not False or zero.get("run")
            or zero.get("armed") or zero.get("error")):
        mem["robot_detail"] = "zeroing"
        return "check"
    # Neither 'homed' nor a zeroing run's last commit confirms every joint.
    return "online"
