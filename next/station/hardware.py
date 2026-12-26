"""Managed installation checks. Only GETs to fixed loopback addresses or a local vendor report.
Never open a serial device, import a controller, run vendor commands or transmit camera frames.
"""
from datetime import datetime
import http.client
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from . import api
from .api import offer, part_of_state
from .files import Trouble, read_json, write_json

ROLES = {"above", "side", "robot", "main"}
DRIVERS = {"nexarm", "anvil", "i2rt", "vendor"}
LIFETIME = 30 * 60


def assign(station, value):
    if not os.environ.get("FULLSHIFT_MANAGED_JOB"):
        return
    valid = (isinstance(value, dict) and set(value) == {"id", "name", "driver", "views"}
             and re.fullmatch("HW-[A-F0-9]{12}", str(value.get("id")))
             and isinstance(value["name"], str) and 1 <= len(value["name"]) <= 80
             and isinstance(value["driver"], str) and value["driver"] in DRIVERS
             and isinstance(value["views"], list) and 1 <= len(value["views"]) <= 4
             and all(isinstance(k, str) and k in ROLES for k in value["views"])
             and len(set(value["views"])) == len(value["views"]))
    profile = value if valid else None
    if station.facts.get("equipment") != profile:
        with station.edit() as facts:
            if profile:
                facts["equipment"] = profile
            else:
                facts.pop("equipment", None)
            facts["photos_since"] = datetime.now().astimezone().isoformat()
    if station.memory.get("kit") != profile:
        station.memory.update(kit=profile, arm_status="offline", commissioning={})
        station.memory.pop("confirmed", None)
        station.memory.pop("shift_end", None)


def local(port, path):
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=1.5)
    try:
        client.request("GET", path)
        response = client.getresponse()
        if response.status != 200:
            return {}
        return json.loads(response.read(2_000_000))
    finally:
        client.close()


def reading(station, driver):
    """Only coarse status leaves this function. Discard names, controller information and keys."""
    if driver == "nexarm":
        status = local(8737, "/api/status")
        arm = status.get("arm") or {}
        if arm.get("motion_fault") or (status.get("station_check") or status.get("check") or {}).get("phase") == "failed":
            return "fault"
        if arm.get("connected") is not True or not 0 <= arm.get("feedback_age_s", 999) < 3:
            return "offline"
        if status.get("returning") or status.get("station_work") or status.get("check_work"):
            return "check"
        return "online"
    if driver == "anvil":
        status = local(8026, "/api/v1/robot")
        if status.get("sim") is True:
            return "sim"
        if (status.get("faults") or status.get("hardware_unsupported") or status.get("unreachable_links")
                or status.get("error") or status.get("fault_tick") or status.get("phase") in ("failed", "estopped")):
            return "fault"
        if status.get("sim") is not False or status.get("phase") != "up":
            return "offline"
        return "online" if status.get("homed") is True else "check"
    data = read_json(station.home / "robot-status.json") or {}
    if (data.get("driver") != driver or data.get("id") != station.memory["kit"]["id"]
            or not 0 <= time.time() - data.get("at", 0) <= 30):
        return "offline"
    if data.get("sim") is True:
        return "sim"
    if data.get("fault") is True:
        return "fault"
    if data.get("connected") is not True:
        return "offline"
    return "online" if data.get("calibrated") is True and data.get("fault") is False and data.get("sim") is False else "check"


def poll(station):
    p = station.memory.get("kit")
    if not p:
        return
    try:
        arm = reading(station, p["driver"])
    except (ValueError, OSError, TypeError, AttributeError, http.client.HTTPException):
        arm = "offline"
    if p != station.memory.get("kit"):
        return
    if arm != "online":
        station.memory.pop("confirmed", None)
    station.memory["arm_status"] = arm
    station.memory["arm_at"] = time.monotonic()


def positions(station):
    kit = station.memory["kit"]
    key = [kit["id"], station.views()]
    now = time.monotonic()
    old = station.memory.get("commissioning") or {}
    active = station.memory.get("shift_end", 0) > time.time()
    if old.get("key") != key or (old.get("active") and not active):
        old = {"key": key, "checked": {}, "at": now}
        station.memory.pop("confirmed", None)
        station.memory["commissioning"] = old
    if not active and now - old["at"] > LIFETIME:
        old.update(checked={}, at=now)
        station.memory.pop("confirmed", None)
    old["active"] = active
    return old


def reference(station):
    saved = read_json(station.home / "alignment.json") or {}
    return saved if saved.get("key") == positions(station)["key"] else {}


@part_of_state("hardware")
def state(station):
    p = station.memory.get("kit")
    if not p:
        return None
    pos = positions(station)
    arm = station.memory.get("arm_status", "offline") if time.monotonic()-station.memory.get("arm_at", -100) < 35 else "offline"
    absent = api.running and api.running.station is station and not api.running.watched()
    views = station.views()
    missing = [r for r in p["views"] if absent or station.live.get(r) != "on" or r not in views]
    for role in missing:
        pos["checked"].pop(role, None)
    saved = reference(station)
    return {**p, "arm": arm, "lens": {k:v["rms"] for k,v in saved.get("lens", {}).items()},
            "samples": {k:len(v["found"]) for k,v in pos.get("samples", {}).items()}, "verified": bool(station.memory.get("confirmed")) and arm == "online",
            "missing": missing, "aligned": [k for k,v in pos["checked"].items() if v],
            "moved": [k for k,v in pos["checked"].items() if not v],
            "saved": list(saved.get("points", {})), "active": pos["active"]}


def report(station):
    poll(station)
    current = state(station)
    if current:
        values = {k: current[k] for k in ("id", "arm", "verified", "missing", "aligned")}
        if station.memory.get("cycle"):
            values["cycle"] = station.memory["cycle"]
        return values


def installation(station, body):
    p = station.memory.get("kit")
    if not p or p["id"] != body.get("id"):
        raise Trouble("Reopen the assigned hardware setup.")
    if positions(station)["active"]:
        raise Trouble("End monitoring before checking the installation.")
    return p


@offer("hardware.verify")
def verify(station, body):
    p = installation(station, body)
    poll(station)
    if p != station.memory.get("kit") or state(station)["arm"] != "online":
        raise Trouble("Check the robot in its own software first.")
    if body.get("confirmed") is not True:
        raise Trouble("Confirm the manufacturer's checks first.")
    station.memory["confirmed"] = True
    station.note("Operator confirmed the manufacturer checks.", hardware=p["id"])


def solve(data):
    python = os.environ.get("FULLSHIFT_HARDWARE_PYTHON") or sys.executable
    try:
        proc = subprocess.run([python, "-I", "-B", str(Path(__file__).with_name("alignment.py"))],
                              input=json.dumps(data).encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=15, check=True)
        output = json.loads(proc.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise Trouble("Check the OpenCV installation and camera image on this computer.") from None
    if "error" in output:
        raise Trouble(output["error"])
    return output


@offer("hardware.align")
def align(station, body):
    p = installation(station, body)
    role = body.get("role")
    if role not in p["views"] or role in state(station)["missing"]:
        raise Trouble("Choose this camera and check its picture first.")
    pos = positions(station)
    pos["checked"][role] = False
    old = reference(station)
    prior = old.get("points", {}).get(role)
    if not prior and body.get("save") is not True:
        raise Trouble("Confirm the approved view before saving the reference.")
    found = solve({"jpeg": body.get("jpeg"), "prior": prior})
    if positions(station) is not pos or p != station.memory.get("kit") or role in state(station)["missing"]:
        raise Trouble("The camera setup changed. Check again.")
    if not prior:
        updated = reference(station)
        points = updated.get("points", {})
        points[role] = found["points"]
        write_json(station.home / "alignment.json", {**updated, "key": pos["key"], "points": points}, private=True)
        station.note("Camera reference saved.", hardware=p["id"], camera=role)
        pos["checked"].pop(role, None)
        return {"saved": True}
    pos["checked"][role] = found["ok"]
    return {"matched": found["ok"], "change": found["change"]}


@offer("hardware.lens")
def lens(station, body):
    """Optional camera intrinsics from varied grid positions. Keep only corners, never photographs."""
    p = installation(station, body)
    role = body.get("role")
    if role not in p["views"] or role in state(station)["missing"]:
        raise Trouble("Connect the assigned camera first.")
    pos = positions(station)
    pos["checked"].pop(role, None)
    samples = pos.setdefault("samples", {}).setdefault(role, {"found": []})
    if body.get("reset") is True:
        pos["samples"].pop(role)
        return {}
    if body.get("finish") is True:
        if len(samples["found"]) < 10:
            raise Trouble("Use at least ten views from different positions and angles.")
        result = solve({"samples": samples["found"], "size": samples["size"]})
        if pos is not positions(station) or pos["active"]:
            raise Trouble("The setup changed. Check again.")
        saved = reference(station)
        saved.setdefault("lens", {})[role] = result
        write_json(station.home / "alignment.json", {**saved, "key": pos["key"]}, private=True)
        pos["samples"].pop(role, None)
        return {"rms": result["rms"]}
    if len(samples["found"]) >= 25:
        raise Trouble("Calculate the lens estimate or restart this set.")
    result = solve({"jpeg": body.get("jpeg")})
    if samples.setdefault("size", result["size"]) != result["size"]:
        raise Trouble("Image size changed. Restart the lens check.")
    xy = result["points"]
    for previous in samples["found"]:
        if min(max(abs(a-b) for u,v in zip(order, previous) for a,b in zip(u,v))
               for order in (xy, xy[::-1])) < .035:
            raise Trouble("This looks like a previous view. Move or tilt the grid.")
    samples["found"].append(xy)
    return {"count": len(samples["found"])}
