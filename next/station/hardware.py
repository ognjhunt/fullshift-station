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

from . import api, nexarm_position, nexarm_status
from .api import offer, part_of_state
from .files import Trouble, lock, now, read_json, write_json

ROLES = {"above", "side", "robot", "opposite", "front", "wrist2", "main"}
DRIVERS = {"nexarm", "anvil", "i2rt", "vendor"}
LIFETIME = 30 * 60


def assign(station, value):
    if not os.environ.get("FULLSHIFT_MANAGED_JOB"):
        return
    valid = (isinstance(value, dict) and set(value) - {"models", "alignment"} == {"id", "name", "driver", "views"}
             and re.fullmatch("HW-[A-F0-9]{12}", str(value.get("id")))
             and isinstance(value["name"], str) and 1 <= len(value["name"]) <= 80
             and value.get("alignment", "scene") in ("scene", "grid")
             and isinstance(value["driver"], str) and value["driver"] in DRIVERS
             and isinstance(value["views"], list) and 1 <= len(value["views"]) <= 4
             and all(isinstance(k, str) and k in ROLES for k in value["views"])
             and len(set(value["views"])) == len(value["views"])
             and ("main" not in value["views"] or len(value["views"]) == 1)
             and set(value["views"]) - {"robot", "wrist2"}
             and isinstance(value.get("models", {}), dict)
             and all(k in value["views"] and isinstance(v, str) and 0 < len(v) <= 80
                     for k, v in value.get("models", {}).items()))
    profile = {"alignment": "scene", **value} if valid else None
    if station.facts.get("equipment") != profile:
        with station.edit() as facts:
            if profile:
                facts["equipment"] = profile
            else:
                facts.pop("equipment", None)
            facts["photos_since"] = datetime.now().astimezone().isoformat()
    if station.memory.get("kit") != profile:
        for key in ("nexarm", "nexarm_trial", "nexarm_sample", "awaiting_start"):
            station.memory.pop(key, None)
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
    """Keep bench keys, task text and images outside Station and the paired receiver."""
    if driver == "nexarm":
        data = local(8737, "/api/status")
        arm, detail = nexarm_status.inspect(data)
        mem = station.memory
        if detail.get("stage") == "position" and set(mem["kit"]["views"]) == set(nexarm_position.ROLES):
            # Preview is pure. An ordinary status request must never reserve an arm or dispatch motion.
            detail["approach"] = nexarm_position.preview(data["arm"]["pose"])
        if detail.get("stage") == "trial":
            # A one-run profile is consumed by Go. Never qualify another trial from an earlier run.
            trial_id = (data.get("trial") or {}).get("id")
            if (trial_id and mem.get("confirmed") and mem.get("shift_end", 0) > time.time()
                    and mem.get("nexarm", {}).get("stage") in ("enabled", "trial")
                    and mem.get("nexarm_trial", trial_id) == trial_id):
                mem["nexarm_trial"] = trial_id
                arm = "online"
        else:
            mem.pop("nexarm_trial", None)
        # A wrist view follows the arm. Discard provisional comparisons on return
        # to the starting range, even when the bench briefly lost its connection.
        if detail.get("stage") in ("position", "ready", "review"):
            mem["awaiting_start"] = True
        if detail.get("stage") in ("start", "verified", "enabled") and mem.pop("awaiting_start", False):
            mem["commissioning"] = {}
        if detail.get("stage") in ("verified", "enabled"):
            sample = (data.get("station_check") or data.get("check"))["sample"]
            if sample != mem.get("nexarm_sample"):
                mem["nexarm_sample"] = sample
                # A motion check can change the wrist view. Require fresh images afterwards.
                mem["commissioning"] = {}
        mem["nexarm"] = detail
        return arm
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
    except (ValueError, OSError, TypeError, AttributeError, OverflowError, http.client.HTTPException):
        arm = "offline"
    if p != station.memory.get("kit"):
        return
    if arm == "offline":
        station.memory.pop("nexarm", None)
    if arm != "online":
        station.memory.pop("confirmed", None)
    station.memory["arm_status"] = arm
    station.memory["arm_at"] = time.monotonic()


def positions(station):
    kit = station.memory["kit"]
    key = [kit["id"], station.views(), kit["alignment"]]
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
    key = positions(station)["key"]
    # Older references only contain checkerboard corners.
    if key[2] == "grid" and saved.get("key") == key[:2]:
        saved["key"] = key
    return saved if saved.get("key") == key else {}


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
    references = saved.get("features" if p["alignment"] == "scene" else "points", {})
    local_info = {}
    if p["driver"] == "nexarm":
        detail = station.memory.get("nexarm") if arm != "offline" else None
        local_info = {"bench": detail or {},
                      "jaws": pos.get("jaws") if pos["checked"].get("above") else None}
        # Reflect a live, completed bench check without fabricating a human attestation.
        verified = bool(detail and detail["stage"] in ("verified", "enabled", "trial") and arm == "online")
    else:
        verified = bool(station.memory.get("confirmed")) and arm == "online"
    return {**p, **local_info, "arm": arm, "lens": {k:v["rms"] for k,v in saved.get("lens", {}).items()},
            "samples": {k:len(v["found"]) for k,v in pos.get("samples", {}).items()}, "verified": verified,
            "missing": missing, "aligned": [k for k,v in pos["checked"].items() if v and k in references],
            "moved": [k for k,v in pos["checked"].items() if not v],
            "saved": list(references), "active": pos["active"]}


def report(station):
    poll(station)
    current = state(station)
    if current and current["driver"] == "nexarm" and current["verified"] and current["bench"]["stage"] == "enabled":
        station.memory["confirmed"] = True
    if current:
        values = {k: current[k] for k in ("id", "arm", "verified", "missing", "aligned", "alignment")}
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
    if p["driver"] == "nexarm":
        raise Trouble("Station reads the calibration result directly from the NexArm bench.")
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
    scene = p["alignment"] == "scene"
    if body.get("method", p["alignment"]) != p["alignment"]:
        raise Trouble("Open the assigned camera check again.")
    field = "features" if scene else "points"
    prior = reference(station).get(field, {}).get(role)
    if prior is None and body.get("save") is not True:
        raise Trouble("Confirm the approved view before saving the reference.")
    by = body.get("by")
    if scene and prior is None and (not isinstance(by, str) or not 1 <= len(by.strip()) <= 80):
        raise Trouble("Enter the name of the person who approved these views.")
    if scene and prior is not None and body.get("save") is True:
        raise Trouble("This view already has a reference. Check it again.")
    # A failed check or a camera interruption must revoke any earlier match.
    pos["checked"][role] = False
    jaw = scene and p["driver"] == "nexarm" and role == "above"
    if jaw:
        pos.pop("jaws", None)
    token = object()
    attempts = pos.setdefault("attempts", {})
    attempts[role] = token
    found = solve({"method": p["alignment"], "jpeg": body.get("jpeg"),
                   "first": body.get("first"), "prior": prior, "nexarm_above": jaw})
    with lock(station.home):
        if (installation(station, body) != p or positions(station) is not pos
                or role in state(station)["missing"] or role not in pos["checked"]
                or attempts.get(role) is not token):
            raise Trouble("The camera setup changed. Check again.")
        updated = reference(station)
        refs = updated.setdefault(field, {})
        if refs.get(role) != prior:
            raise Trouble("The reference changed. Check again.")
        if prior is None and (not scene or found["ok"]):
            refs[role] = found[field]
            if scene:
                updated.setdefault("approval", {})[role] = {"by": by.strip(), "at": now()}
            write_json(station.home / "alignment.json", {**updated, "key": pos["key"]}, private=True)
            station.note("Camera reference saved.", hardware=p["id"], camera=role)
            if not scene:
                pos["checked"].pop(role, None)
                return {"saved": True}
        pos["checked"][role] = found["ok"]
        if jaw and found["ok"] and found.get("jaws"):
            pos["jaws"] = found["jaws"]
        return {"saved": prior is None and found["ok"], "matched": found["ok"], "change": found["change"]}


@offer("hardware.lens")
def lens(station, body):
    """Optional camera intrinsics from varied grid positions. Keep only corners, never photographs."""
    p = installation(station, body)
    if p["alignment"] != "grid":
        raise Trouble("This setup uses the approved camera views.")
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
