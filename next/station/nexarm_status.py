"""Read the NexArm bench's calibration state. No camera, network or motion access."""
import math
import re
from datetime import datetime, timezone

# Mirror the bench's station_calibration.HOME and WINDOW for display and fail-closed checks.
# These are acceptance limits, never commands. The bench remains authoritative.
START = {"x": (200, 6), "y": (0, 6), "z": (200, 9),
         "pitch": (0, 3), "roll": (0, 3), "claw": (-49, 3)}
SESSION_SECONDS = 900
STEPS = 20
# The bench's three-sample fit uses an 8 mm maximum single-lift error, even
# though its general near-position test accepts 9 mm. Show the problem early.
LIFT_LIMIT = 8


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def current_check(check):
    """The bench timestamps each check folder in UTC and expires the profile in 15 minutes."""
    try:
        began = datetime.strptime(check.get("sample", ""), "%Y%m%dT%H%M%S.%fZ-fullshift").replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return False
    return 0 <= (datetime.now(timezone.utc) - began).total_seconds() < SESSION_SECONDS


def inspect(data):
    """Only allow fixed labels, numeric measurements and step numbers into the local page."""
    arm = data.get("arm") or {}
    if arm.get("motion_fault"):
        return "fault", {"stage": "fault"}
    age = arm.get("feedback_age_s")
    if arm.get("connected") is not True or not number(age) or not 0 <= age < 3:
        return "offline", {}
    check = data.get("station_check") or data.get("check") or {}
    phase = check.get("phase")
    if data.get("station_work") or data.get("check_work") or data.get("returning") or data.get("measuring"):
        return "check", {"stage": "busy"}
    stopped = phase == "failed" and check.get("note") == "Stopped. Stop requested. No return or retry."
    if phase == "failed" and not stopped and not (check.get("frame") == 1 and str(check.get("note", "")).startswith(
            "Stopped. Need a raised, level arm near ")):
        return "fault", {"stage": "failed"}
    trial = data.get("trial") or {}
    if trial and trial.get("phase") != "ended":
        return "check", {"stage": "trial"}
    pose = arm.get("pose") or {}
    if not all(number(pose.get(axis)) for axis in START):
        return "check", {"stage": "unknown"}
    if stopped or phase in ("ready", "review"):
        step = re.match(r"^(\d{1,2})/20\b", str(check.get("next", "")))
        index = int(step[1]) if step else None
        detail = {"stage": "stopped" if stopped else phase, "step": index}
        if ((stopped or phase == "review") and index in (1, 13, 15) and check.get("frame") == index+1
                and abs(pose["z"]-220) > LIFT_LIMIT):
            detail["lift"] = {"target":220, "actual":pose["z"], "limit":LIFT_LIMIT}
        return "check", detail
    outside = [{"axis": axis, "actual": pose[axis], "target": goal, "tolerance": tolerance}
               for axis, (goal, tolerance) in START.items() if abs(pose[axis] - goal) > tolerance]
    if outside:
        return "check", {"stage": "position", "outside": outside}
    if phase in ("verified", "enabled"):
        offset = check.get("offset") or {}
        if (check.get("reserved") is True and check.get("frame") == STEPS + 1 and current_check(check)
                and not check.get("issue") and not check.get("next")
                and number(offset.get("z")) and 0 <= offset["z"] <= 8
                and number(offset.get("pitch")) and abs(offset["pitch"]) <= 3):
            return "online", {"stage": phase}
        return "check", {"stage": "incomplete"}
    return "check", {"stage": "start" if phase in ("failed", "idle") and not check.get("issue") else "unknown"}
