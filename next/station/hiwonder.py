"""Hiwonder setup and the local bench are independent. This reader never drives the arm."""
import os
import re
import time

from .files import read_json
from .nexarm_status import number
from .robot_check import matches_request


def idle(data):
    """A stopped experiment is history. Its correction must never be active on this path."""
    check = data.get("station_check") or {}
    trial = data.get("trial") or {}
    return (not any(data.get(k) for k in ("station_work", "returning", "measuring", "check_work"))
            and not (trial and trial.get("phase") != "ended") and check.get("reserved") is False
            and check.get("phase") in ("idle", "failed") and not check.get("offset"))


def pose(data):
    arm = data.get("arm") or {}
    value = arm.get("pose") or {}
    if (arm.get("connected") is True and arm.get("motion_fault") is None
            and number(arm.get("feedback_age_s")) and 0 <= arm["feedback_age_s"] < 3
            and all(number(value.get(k)) for k in ("x", "y", "z", "pitch", "roll", "claw"))):
        return value


def forget(mem):
    for key in ("maker_record", "maker_prompt", "maker_feedback", "maker_trial", "maker_source"):
        mem.pop(key, None)


def condition(data):
    check = data.get("station_check") or {}
    return check.get("phase"), check.get("sample"), check.get("frame")


def decoded(mem, data, connection, measured):
    """Check the SDK's interpretation of this very same ESP32 reading, never a saved pose."""
    reply = data["feedback"].get("hiwonder")
    if "hiwonder" not in data["feedback"] and mem.get("sdk_connection") != connection:
        return None  # An older bench can still provide its own status.
    mem["sdk_connection"] = connection
    if not isinstance(reply, dict) or "error" in reply:
        return {"problem": "missing"}
    if (not number(reply.get("measured")) or reply["measured"] != measured
            or type(reply.get("servoCount")) is not int or reply["servoCount"] != 6
            or not isinstance(reply.get("firmware"), str)
            or not re.fullmatch(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}", reply["firmware"])):
        return {"problem": "incomplete"}
    axes = reply.get("pose")
    if (not isinstance(axes, dict) or any(not number(axes.get(key))
            or axes[key] != data["arm"]["pose"][key] for key in ("x","y","z","pitch","roll","claw"))):
        return {"problem": "different"}
    # No raw joint ticks, port, connection ID or service text in page state.
    return {"firmware": reply["firmware"], "servos": 6}


def observe(station, data, connection, measured, sample=None):
    """Use a live manufacturer's report or an explicit local record of a real service check.

    NexArm position feedback alone carries no calibration result. A stopped bench
    diagnostic cannot be promoted into one, and a new diagnostic expires an older result.
    """
    mem = station.memory
    arm = data.get("arm") or {}
    mem.pop("maker_source", None)
    current = time.time()

    def hold(stage, status="check"):
        forget(mem)
        return status, dict(stage=stage)

    if arm.get("motion_fault"):
        return hold("fault", "fault")
    if arm.get("sim") is True or data.get("sim") is True:
        return hold("sim", "sim")
    if not connection or not pose(data):
        return hold("offline", "offline")
    trial = data.get("trial") or {}
    running = bool(trial and trial.get("phase") != "ended")
    if running:
        if (trial.get("calibration_sample") or not trial.get("id") or not mem.get("maker_feedback")
                or mem.get("shift_end", 0) <= current or mem.get("maker_trial", trial["id"]) != trial["id"]):
            return hold("busy")
        mem["maker_trial"] = trial["id"]
    elif not idle(data):
        return hold("busy")
    else:
        mem.pop("maker_trial", None)

    sdk = decoded(mem, data, connection, measured)
    if sdk and sdk.get("problem"):
        forget(mem)
        mem["maker_after"] = current
        mem["robot_detail"] = "sdk"
        return "check", dict(stage="feedback", sdk=sdk)

    previous = mem.get("maker_feedback")
    stamp = data["stamp"]
    elapsed = time.monotonic()
    if previous and previous["connection"] == connection:
        if (measured < previous["measured"] or stamp <= previous["stamp"] or
                abs(stamp-previous["stamp"]-(elapsed-previous["elapsed"])) > 2):
            return hold("offline", "offline")
    else:
        forget(mem)
        # A new arm reading never erases the independent fixed-camera checks.
        mem["view_revision"] = mem.get("view_revision", 0)+1
        previous = None
    if running and not previous:
        return hold("busy")
    event = previous["event"] if running else condition(data)
    if not previous or event != previous["event"]:
        forget(mem)
        mem["maker_prompt"] = os.urandom(12).hex()
        if event[0] == "failed":
            mem["maker_after"] = current
    mem["maker_feedback"] = dict(connection=connection, measured=measured, stamp=stamp, elapsed=elapsed, event=event)
    detail = dict(stage="trial" if running else "manufacturer")
    if sdk:
        detail["sdk"] = sdk
    if event[0] == "failed" and not running:
        detail["stopped"] = True
        target = (arm.get("target") or {}).get("z")
        if number(target):
            detail["height"] = dict(target=target, actual=arm["pose"]["z"])

    # An installed adapter is authoritative. Missing, outdated or conflicting
    # data from that adapter must not fall back to an older installer record.
    path = station.home / "robot-status.json"
    if path.exists() or mem.get("maker_adapter"):
        mem.pop("maker_record", None)
        mem["maker_adapter"] = True
        report = read_json(path) or {}
        if sample is not None and isinstance(report, dict):
            sample.update(report)
        detail["adapter"] = True
        if not (report.get("id") == mem["kit"]["id"] and report.get("driver") == "nexarm"
                and report.get("connection") == connection and number(report.get("at"))
                and 0 <= current-report["at"] <= 30):
            return "check", detail
        if report.get("sim") is True:
            return hold("sim", "sim")
        if report.get("fault") is True:
            return hold("fault", "fault")
        if not (matches_request(mem, report) and report.get("connected") is True and report.get("fault") is False
                and report.get("sim") is False and report.get("calibrated") is True
                and number(report.get("checked_at"))
                and mem.get("maker_after", 0) < report["checked_at"] <= report["at"]):
            return "check", detail
        source = "controller"
    elif mem.get("maker_record") == mem.get("maker_prompt") and mem.get("maker_prompt"):
        source = "installer"
    else:
        if not running:
            detail["prompt"] = mem["maker_prompt"]
        return "check", detail
    mem["maker_source"] = source
    return "online", detail
