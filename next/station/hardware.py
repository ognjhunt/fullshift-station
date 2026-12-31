"""Managed installation checks. Only GETs to fixed loopback addresses or a local vendor report.
Never open a serial device, import a controller, run vendor commands or transmit camera frames.
"""
from datetime import datetime
from functools import wraps
import http.client
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import workcell, api, anvil_status, robot_check, hiwonder, movement, nexarm_evidence, nexarm_position, nexarm_status, optical_feed
from . import workers, unattended, timing, qualification
from .api import offer, part_of_state
from .files import Trouble, lock, now, read_json, write_json

ROLES = {"above", "side", "robot", "opposite", "front", "wrist2", "main"}
DRIVERS = {*workcell.NETWORK, "nexarm", "anvil", "i2rt", "vendor"}
LIFETIME = 30 * 60
WRISTS = {"robot", "wrist2"}


_reader = threading.RLock()


def serial_read(function):
    # The page, fast reply reader and scheduled check-in share one installation.
    # Never change the active request while another thread is evaluating a reply.
    @wraps(function)
    def read(*args, **kwargs):
        with _reader:
            return function(*args, **kwargs)
    return read


def recovery_enabled(p):
    # Original private trial installed before the per-profile choice was available.
    legacy = p["driver"] == "nexarm" and set(p["views"]) == set(nexarm_position.ROLES)
    return p["alignment"] == "scene" and p.get("wristRecovery", legacy)


def forget_wrist(pos, role=None):
    for key in list(pos.get("offsets", {})):
        if role is None or role == key:
            del pos["offsets"][key]
            pos["checked"].pop(key, None)


def wrist_reading(station, profile):
    """Pose where available. Other adapters can attest only their own readiness."""
    try:
        driver = profile["driver"]
        if driver != "nexarm":
            return driver if reading(station, driver) == "online" else None
        data = local(8737, "/api/status")
        if profile.get("calibration") == "manufacturer":
            connection, _ = feedback(data)
            if hiwonder.idle(data) and connection and connection == station.memory.get("motion_connection"):
                return hiwonder.pose(data)
            return None
        if nexarm_status.inspect(data)[1].get("stage") in ("position", "start", "verified", "enabled"):
            return data["arm"]["pose"]
    except (OSError, TypeError, ValueError, AttributeError, http.client.HTTPException):
        pass
    return None


def valid_packing(rows):
    # An informational list only. No commands, links or pricing fields.
    return (isinstance(rows, list) and len(rows) <= 40 and all(
        isinstance(row, dict) and set(row) == {"group", "name", "qty", "supply"}
        and row["group"] in ("Computer", "Software", "Camera", "Accessory")
        and row["supply"] in ("bring", "site", "confirm")
        and type(row["qty"]) is int and 1 <= row["qty"] <= 99
        and isinstance(row["name"], str) and 0 < len(row["name"]) <= 170
        and row["name"].isprintable() for row in rows))


def configuration(profile):
    # Editing a travel checklist must not invalidate an unchanged physical installation.
    return {k: v for k, v in profile.items() if k not in ("packing", "computerOS", "unattended")} if profile else None


@serial_read
def assign(station, value):
    if not os.environ.get("FULLSHIFT_MANAGED_JOB"):
        return
    # Migrate both pre-profile and cached experimental assignments. The old
    # diagnostic can still be exercised in isolation, never as a Jobs result.
    if isinstance(value, dict) and value.get("driver") == "nexarm" and value.get("movement") in (None, "bench"):
        value = dict(value)
        value.pop("movement", None)
        value.setdefault("calibration", "manufacturer")
    valid = (isinstance(value, dict) and valid_packing(value.get("packing", []))
             and value.get("computerOS", "Other") in ("Linux", "macOS", "Windows", "Other")
             and type(value.get("armCount", 1)) is int and 1 <= value.get("armCount", 1) <= 2
             and (value.get("driver") != "nexarm" or value.get("armCount", 1) == 1)
             and ("serviceStep" not in value or (isinstance(value["serviceStep"], str)
                  and 0 < len(value["serviceStep"]) <= 240 and value["serviceStep"].isprintable()))
             and workcell.valid(value)
             and ("unattended" not in value or (unattended.approved(value["unattended"])
                  and value.get("movement") != "diagnostic"))
             and set(value) - {"workcell", "armCount", "serviceStep", "computerOS", "packing", "models", "alignment", "wristRecovery", "movement", "calibration", "unattended"} == {"id", "name", "driver", "views"}
             and re.fullmatch("HW-[A-F0-9]{12}", str(value.get("id")))
             and isinstance(value["name"], str) and 1 <= len(value["name"]) <= 80
             and value.get("alignment", "scene") in ("scene", "grid")
             and isinstance(value["driver"], str) and value["driver"] in DRIVERS
             and ("calibration" not in value or
                  (value["calibration"] == "manufacturer" and value["driver"] == "nexarm" and "movement" not in value))
             and ("movement" not in value or
                  (value["movement"] == "diagnostic" and value["driver"] == "nexarm") or
                  (value["movement"] == "instrument" and value["driver"] != "nexarm"))
             and isinstance(value["views"], list) and 1 <= len(value["views"]) <= 4
             and all(isinstance(k, str) and k in ROLES for k in value["views"])
             and len(set(value["views"])) == len(value["views"])
             and ("main" not in value["views"] or len(value["views"]) == 1)
             and set(value["views"]) - {"robot", "wrist2"}
             and type(value.get("wristRecovery", False)) is bool
             and (not value.get("wristRecovery") or (value.get("alignment", "scene") == "scene"
                  and set(value["views"]) & WRISTS))
             and isinstance(value.get("models", {}), dict)
             and all(k in value["views"] and isinstance(v, str) and 0 < len(v) <= 80
                     for k, v in value.get("models", {}).items()))
    profile = {"alignment": "scene", **value} if valid else None
    if station.facts.get("equipment") != profile:
        with station.edit() as facts:
            previous = dict(facts.get("equipment") or {})
            # Upgrading the status reader alone leaves the approved installation intact.
            if previous.get("driver") == "nexarm" and previous.get("movement") in (None, "bench"):
                previous.pop("movement", None)
                previous.setdefault("calibration", "manufacturer")
            if profile:
                facts["equipment"] = profile
            else:
                facts.pop("equipment", None)
            if configuration(previous) != configuration(profile):
                facts["photos_since"] = datetime.now().astimezone().isoformat()
    current = station.memory.get("kit") or {}
    if (profile and configuration(current) == configuration(profile)
            and current.get("unattended") == profile.get("unattended")):
        station.memory["kit"] = profile
        return
    if station.memory.get("kit") != profile:
        if (station.memory.get("auto_check") or {}).get("state") == "checking":
            unattended.hold(station, "interrupted")
        robot_check.reset(station.memory)
        clear_motion(station.memory)
        hiwonder.forget(station.memory)
        station.memory.pop("maker_adapter", None)
        station.memory.pop("maker_after", None)
        for key in ("nexarm", "nexarm_trial", "nexarm_sample", "awaiting_start",
                    "bench_clock", "bench_sample", "phase_clock", "phase_stream", "phase_attempt", "program_clock", "timing_receipt"):
            station.memory.pop(key, None)
        for name in ("inspection", "one_test", "reference_cache", "local_shift", "execution"):
            station.memory.pop(name, None)
        station.memory.update(kit=profile, arm_status="offline", commissioning={})
        unattended.restore(station)
        station.memory.pop("confirmed", None)
        station.memory.pop("shift_end", None)


@serial_read
def receive(station, reply):
    """Only a current paired check-in can authorize a cycle. Cached job files cannot."""
    assign(station, reply.get("hardware"))
    mem = station.memory
    cycle = reply.get("cycle", 0)
    if type(cycle) is int and cycle >= 0 and cycle != mem.get("cycle", 0):
        phase = (mem.get("auto_check") or {}).get("state")
        if phase == "checking":
            unattended.hold(station, "interrupted")
        elif phase == "passed":
            # The live camera window may still be finishing the old shift.
            # Retire its pass while waiting for off-shift permission.
            mem.pop("auto_check", None)
            mem.pop("robot_result", None)
        mem.update(cycle=cycle, commissioning={})
        mem.pop("confirmed", None)
    until = reply.get("until")
    mem["shift_end"] = until / 1000 if type(until) in (float, int) and reply.get("monitoring") is True else 0
    mem.pop("calibration_allowed", None)
    if ((mem.get("kit") or {}).get("unattended") and reply.get("calibrationAllowed") is True
            and reply.get("monitoring") is False and not until and type(reply.get("cycle")) is int and cycle >= 0):
        mem["calibration_allowed"] = (time.monotonic(), time.time())


def local(port, path):
    if os.environ.get("FULLSHIFT_LOCAL_STATUS_DISABLED") == "1":
        raise OSError("Local controller reporting is off.")
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=1.5)
    try:
        client.request("GET", path)
        response = client.getresponse()
        if response.status != 200:
            return {}
        return json.loads(response.read(2_000_000))
    finally:
        client.close()


def clear_motion(mem):
    for name in ("motion", "probe", "probe_start", "motion_connection", "motion_cache", "measured_at", "feedback_clock",
                 "confirmed", "nexarm_trial", "nexarm_sample"):
        mem.pop(name, None)


def feedback(data):
    # Only the bench generates these identifiers. Never use an owner gesture key.
    source = data.get("feedback") or {}
    stamp, measured = data.get("stamp"), source.get("measured")
    connection = source.get("connection")
    age = (data.get("arm") or {}).get("feedback_age_s")
    # macOS Python 3.9 can use a process-relative monotonic clock. Subtract
    # only timestamps supplied by the same process, never two clock origins.
    if (isinstance(connection, str) and re.fullmatch("[0-9a-f]{32}", connection)
            and movement.valid(measured) and movement.valid(stamp) and 0 <= stamp-measured < 3
            and movement.valid(age) and 0 <= age < 3 and abs(age-(stamp-measured)) < .005):
        return connection, measured
    return None, None


def observe_bench(station, data, detail, arm):
    mem = station.memory
    connection, measured = feedback(data)
    stage = detail.get("stage")
    if connection != mem.get("motion_connection"):
        clear_motion(mem)
        mem.update(commissioning={}, motion_connection=connection, view_revision=mem.get("view_revision", 0)+1)
    clock = mem.get("feedback_clock")
    elapsed = time.monotonic()
    if (not connection or arm in ("offline", "fault") or measured < mem.get("measured_at", -1)
            or (clock and (data["stamp"] <= clock[0]
                           or abs((data["stamp"]-clock[0]) - (elapsed-clock[1])) > 2))):
        clear_motion(mem)
        return arm if arm in ("offline", "fault") else "check"
    mem["feedback_clock"] = (data["stamp"], elapsed)
    mem["measured_at"] = measured
    probe = mem.get("probe")
    if probe and (stage != probe["stage"] or not nexarm_position.same(probe["pose"], data["arm"]["pose"])):
        mem.pop("probe", None)
    if stage == "stopped" or detail.get("lift"):
        # Never treat a stopped review as a driver fault or a verified calibration.
        clear_motion(mem)
        mem.update(motion_connection=connection, measured_at=measured,
                   feedback_clock=(data["stamp"], elapsed), commissioning={},
                   motion=dict(state="held", checked=0, total=nexarm_status.STEPS,
                               reason="lift" if detail.get("lift") else "stopped"))
        return "check"
    if stage == "trial":
        # An enabled calibration belongs to exactly one run on the same connection.
        trial = data.get("trial") or {}
        if (arm == "online" and mem.get("nexarm_sample") and
                trial.get("calibration_sample") == mem["nexarm_sample"] and
                (mem.get("motion") or {}).get("state") == "reviewed"):
            return arm
        mem.pop("motion", None)
        return "check"
    if set(mem["kit"]["views"]) != set(nexarm_evidence.ROLES):
        mem["motion"] = dict(state="held", checked=0, total=nexarm_status.STEPS, reason="views")
        return "check"
    mem.pop("motion", None)
    # This can require a full local replay the first time Station sees an enabled check.
    # Bind the result to the same live controller AFTER reading the files and analysing images.
    stamp = data["stamp"]
    kit = mem["kit"]
    proof = nexarm_evidence.progress(data, detail, mem.setdefault("motion_cache", {}))
    if proof["state"] in ("reviewed", "checking"):
        live = local(8737, "/api/status")
        link, last = feedback(live)
        _, latest = nexarm_status.inspect(live)
        if (link != connection or mem.get("motion_connection") != connection or kit != mem.get("kit")
                or last < measured or live["stamp"] <= stamp or latest.get("stage") != stage
                or live.get("station_check") != data.get("station_check")
                or not nexarm_position.same(live["arm"]["pose"], data["arm"]["pose"])
                or not nexarm_status.current_check(live["station_check"])):
            clear_motion(mem)
            mem["commissioning"] = {}
            return "check"
        mem["feedback_clock"] = (live["stamp"], time.monotonic())
        mem["measured_at"] = last
    mem["motion"] = proof
    # Verified and applied are separate on this bench. Never imply approval to apply it.
    if stage == "verified" or (arm == "online" and proof["state"] != "reviewed"):
        return "check"
    return arm


def observe_instrument(station, profile, data):
    mem = station.memory
    mem.pop("motion", None)
    try:
        plan = read_json(station.home / "motion-plan.json")
        record = data["movement"]
        if not data.get("connection") or data["connection"] != record.get("connection"):
            return "check"
        proof = movement.verify_series(plan, record, setup=profile["id"], driver=profile["driver"], now=time.time())
        mem["motion"] = proof
        return "online" if proof["state"] == "measured" else "check"
    except (ValueError, OSError, KeyError, TypeError, AttributeError, OverflowError, IndexError):
        return "check"


def observe_timing(station, data):
    try:
        timing.bench(station, data, *feedback(data))
    except (TypeError, ValueError, KeyError, AttributeError, OverflowError):
        station.memory.pop("bench_clock", None)


def reading(station, driver, sample=None):
    """Keep bench keys, task text and images outside Station and the paired receiver."""
    if driver == "nexarm":
        data = local(8737, "/api/status")
        observe_timing(station, data)
        mem = station.memory
        mem.pop("tool_reading", None)
        power = data.get("arm") or {}
        mem.pop("motor_power", None)
        if "powered" in power:
            age = power.get("power_age_s")
            if (type(power["powered"]) is bool and hiwonder.number(age) and 0 <= age < 3):
                mem["motor_power"] = (time.monotonic()-age, power["powered"])
            if (mem.get("motor_power") or (None,None))[1] is not True and not power.get("motion_fault"):
                hiwonder.forget(mem)
                clear_motion(mem)
                mem["nexarm"] = dict(stage="power")
                return "check"
        connection, measured = feedback(data)
        pose = hiwonder.pose(data) if connection and measured is not None else None
        if pose:
            # Reuse this status packet only. Do not retain any other part of the bench response.
            mem["tool_reading"] = (time.monotonic() - data["arm"]["feedback_age_s"], connection, mem["kit"]["id"],
                                   {k: pose[k] for k in ("x", "y", "z", "pitch", "roll", "claw")})
        if mem["kit"].get("calibration") == "manufacturer":
            connection, measured = feedback(data)
            arm, detail = hiwonder.observe(station, data, connection, measured, sample)
            if connection != mem.get("motion_connection"):
                forget_wrist(mem.get("commissioning") or {})
            mem["motion_connection"] = connection
            pos = mem.get("commissioning") or {}
            if pos.get("offsets") and not pos.get("active") and (
                    detail.get("stage") != "manufacturer" or any(
                        not nexarm_position.same(v["pose"], data["arm"]["pose"]) for v in pos["offsets"].values())):
                forget_wrist(pos)
                mem["view_revision"] = mem.get("view_revision", 0) + 1
            mem["nexarm"] = detail
            return arm
        arm, detail = nexarm_status.inspect(data)
        pos = mem.get("commissioning") or {}
        if pos.get("offsets") and not pos.get("active") and (
                detail.get("stage") not in ("position", "start", "verified", "enabled")
                or any(not nexarm_position.same(v["pose"], data["arm"]["pose"])
                       for v in pos["offsets"].values())):
            forget_wrist(pos)
            mem["view_revision"] = mem.get("view_revision", 0) + 1
        if detail.get("stage") == "position" and set(mem["kit"]["views"]) == set(nexarm_position.ROLES):
            # Preview is pure. An ordinary status request must never reserve an arm or dispatch motion.
            detail["approach"] = nexarm_position.preview(data["arm"]["pose"])
            if mem["kit"].get("movement") == "diagnostic" and detail["approach"]["state"] == "planned":
                native = Path(os.environ.get("FULLSHIFT_BENCH_CHECKS", Path.home()/".local/share/nexarm/checks"))
                try:
                    optical_feed.read_profile(native.parent / "optical-profile.json", mem["kit"]["id"])
                    detail["measurement"] = "configured"
                except nexarm_position.Hold:
                    detail["measurement"] = "missing"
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
        if mem["kit"].get("movement") == "diagnostic":
            arm = observe_bench(station, data, detail, arm)
        if detail.get("stage") in ("verified", "enabled") and (
                mem["kit"].get("movement") != "diagnostic" or (mem.get("motion") or {}).get("state") == "reviewed"):
            sample = (data.get("station_check") or data.get("check"))["sample"]
            if sample != mem.get("nexarm_sample"):
                mem["nexarm_sample"] = sample
                # A motion check can change the wrist view. Require fresh images afterwards.
                mem["commissioning"] = {}
        mem["nexarm"] = detail
        return arm
    profile = station.memory["kit"]
    measured = profile.get("movement") == "instrument"
    if driver == "anvil":
        result = anvil_status.read(station.memory, profile, local)
        if result != "online":
            return result
        # "Homed" by itself is not a factory calibration result.
        if not measured and not (station.home / "robot-status.json").exists() and not station.memory.get("anvil_report"):
            if robot_check.count(profile) > 1:
                station.memory["robot_detail"] = "manufacturer"
                return "check"
            return "online"
        station.memory["anvil_report"] = True
    data = read_json(station.home / "robot-status.json")
    if sample is not None and isinstance(data, dict):
        sample.update(data)
    station.memory["robot_file"] = True
    if driver in workcell.NETWORK:
        outcome = workcell.evaluate(station, profile, data)["state"]
        if outcome in ("offline", "simulation", "fault"):
            return {"simulation": "sim"}.get(outcome, outcome)
    result = robot_check.inspect_report(station.memory, profile, data)
    if driver == "anvil" and result == "online":
        if not anvil_status.after_start(station.memory, data):
            station.memory["robot_detail"] = "expired"
            return "check"
        station.memory["robot_link"] = (station.memory["anvil_clock"][0], station.memory.get("robot_link"))
    if result != "online":
        return result
    return observe_instrument(station, profile, data) if measured else "online"


@serial_read
def poll(station, retry=False):
    p = station.memory.get("kit")
    if not p:
        return
    if p.get("movement") == "instrument":
        station.memory.pop("motion", None)
    for key in ("robot_file","robot_units","robot_detail","robot_link","maker_health"):
        station.memory.pop(key, None)
    qualification.refresh(station, p)
    sample = {}
    try:
        arm = reading(station, p["driver"], sample)
    except (ValueError, OSError, TypeError, KeyError, AttributeError, OverflowError, http.client.HTTPException):
        arm = "offline"
    if p != station.memory.get("kit"):
        return
    if arm in ("offline", "fault") and p.get("movement"):
        clear_motion(station.memory)
        station.memory["commissioning"] = {}
    if p.get("calibration") == "manufacturer" and arm in ("offline", "fault", "sim"):
        hiwonder.forget(station.memory)
        station.memory.pop("motion_connection", None)
    if arm == "offline":
        station.memory.pop("nexarm", None)
    if arm in ("offline","sim","fault") or (p["driver"] != "nexarm" and arm != "online"):
        forget_wrist(station.memory.get("commissioning") or {})
    if arm != "online":
        station.memory.pop("confirmed", None)
    if station.memory.get("robot_file"):
        station.memory.pop("confirmed", None)
    robot_check.finish(station.memory, p, arm)
    # A new read is not a new observation. Remember the timestamp that
    # inspect_report checked so even a delayed background task cannot renew it.
    station.memory["arm_sample_at"] = sample.get("at") if arm == "online" and station.memory.get("robot_file") else None
    station.memory["arm_status"] = arm
    station.memory["arm_at"] = time.monotonic()
    if p.get("unattended") or "protection" in sample:
        unattended.observe(station, sample, arm, positions(station), reference(station), retry)
    else:
        station.memory.pop("candidate", None)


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
        forget_wrist(old)
        old.update(checked={}, at=now, times={}, expired=True)
        station.memory.pop("confirmed", None)
    old["active"] = active
    return old


def reference(station):
    if qualification.managed(station):
        return qualification.reference(station, station.memory["kit"])
    saved = read_json(station.home / "alignment.json") or {}
    if (not isinstance(saved, dict)
            or any(not isinstance(saved.get(field, {}), dict) for field in ("features", "points", "lens"))
            or any(not isinstance(lens, dict) or "rms" not in lens for lens in saved.get("lens", {}).values())):
        return {}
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
    observed = station.memory.get("arm_sample_at")
    if observed is not None and not 0 <= time.time() - observed <= robot_check.TTL:
        arm = "offline"
    absent = ((api.running and api.running.station is station and not api.running.watched())
              or (station.memory.get("auto_check") or {}).get("native"))
    views = station.views()
    missing = [r for r in p["views"] if absent or station.live.get(r) != "on" or r not in views]
    for role in missing:
        pos["checked"].pop(role, None)
    if missing or not all(pos["checked"].get(k) for k in set(p["views"]) - WRISTS):
        forget_wrist(pos)
    saved = reference(station)
    references = saved.get("features" if p["alignment"] == "scene" else "points", {})
    local_info = {"managedSetup": qualification.managed(station)}
    if p["driver"] == "nexarm":
        detail = station.memory.get("nexarm") if arm != "offline" else None
        local_info = {**local_info, "bench": detail or {},
                      "jaws": pos.get("jaws") if pos["checked"].get("above") else None}
        if p.get("calibration") == "manufacturer":
            source = station.memory.get("maker_source") if arm == "online" else None
            local_info["source"] = source
            verified = source in ("controller", "installer")
        else:
            verified = bool(detail and detail["stage"] in ("verified", "enabled", "trial") and arm == "online")
    else:
        automatic = bool(robot_check.current(station.memory) and station.memory.get("robot_result"))
        verified = arm == "online" and (automatic or bool(station.memory.get("confirmed")))
        if verified:
            local_info["source"] = "controller" if automatic else "installer"
    if p.get("movement"):
        proof = station.memory.get("motion") if arm not in ("offline", "fault") else None
        local_info["motion"] = proof
        if p["movement"] == "instrument":
            verified = arm == "online" and (proof or {}).get("state") == "measured"
        else:
            verified = verified and (proof or {}).get("state") == "reviewed"
            probe = station.memory.get("probe")
            if probe and not missing and all(pos["checked"].get(k) for k in p["views"]) and time.monotonic()-probe["at"] < 90:
                local_info["probe"] = probe["state"]
    if p.get("movement") == "instrument" and verified:
        local_info["source"] = "controller"
    if p.get("workcell"):
        local_info["cell"] = workcell.status(station, p)
    if station.memory.get("reviewer_hint") and not references:
        local_info["reviewerHint"] = station.memory["reviewer_hint"]
    complete = (not missing and all(pos["checked"].get(role) and role in references for role in p["views"])
                and (not p.get("workcell") or local_info["cell"]["state"] in ("matched","commissioning")))
    auto = unattended.summary(station.memory, verified, complete)
    if auto:
        local_info["autoCalibration"] = auto
    if p.get("unattended"):
        verified = bool(auto and auto["state"] == "passed")
        run = station.memory.get("auto_check") or {}
        if auto and auto["state"] == "checking" and run.get("ticket") and not run["native"]:
            local_info["cameraCheck"] = run["ticket"]
    check = robot_check.summary(station.memory, p, arm, verified)
    if check:
        local_info["robotCheck"] = check
    if station.memory.get("maker_health") and time.monotonic()-station.memory.get("arm_at", -100) < 30:
        local_info["makerHealth"] = station.memory["maker_health"]
    if p.get("computerOS") in ("Linux", "macOS", "Windows"):
        local_info["localOS"] = {"linux": "Linux", "darwin": "macOS", "win32": "Windows"}.get(sys.platform, "Other")
    return {**p, **local_info, "cycle": station.memory.get("cycle", 0), "arm": arm, "lens": {k:v["rms"] for k,v in saved.get("lens", {}).items()},
            "wristRecovery": recovery_enabled(p), "viewRevision": station.memory.get("view_revision", 0),
            "corrections": {k:v["correction"] for k,v in pos.get("offsets", {}).items() if pos["checked"].get(k)},
            "samples": {k:len(v["found"]) for k,v in pos.get("samples", {}).items()}, "verified": verified,
            "missing": missing, "aligned": [k for k,v in pos["checked"].items() if v and k in references],
            "moved": [k for k,v in pos["checked"].items() if not v],
            "saved": list(references), "active": pos["active"]}


@serial_read
def report(station):
    poll(station)
    current = state(station)
    if current and current["driver"] == "nexarm" and current["verified"] and current["bench"]["stage"] == "enabled":
        station.memory["confirmed"] = True
    if current:
        values = {k: current[k] for k in ("id", "arm", "verified", "missing", "aligned", "alignment")}
        problem = qualification.mismatch(station, current)
        if problem:
            values["problem"] = problem
        if current.get("cell"):
            values["cell"] = current["cell"]["state"]
        if current.get("autoCalibration"):
            values["unattended"] = current["autoCalibration"]
        if current.get("source") and current["verified"]:
            values["calibration"] = current["source"]
        if current.get("armCount") == 2 and current.get("source") == "controller" and current["verified"]:
            values["armsVerified"] = 2
        if current.get("motion"):
            values["motion"] = {key:current["motion"][key] for key in ("state","checked","total")}
        if station.memory.get("cycle"):
            values["cycle"] = station.memory["cycle"]
        return values


@api.every(1)
@serial_read
def check_reply(station):
    """Pick up local replies promptly between normal check-ins, without opening hardware."""
    mem = station.memory
    profile = mem.get("kit")
    if not profile:
        return
    if profile.get("unattended"):
        # The controller can answer without an open browser. It never owns the
        # office decision or the approved camera references.
        poll(station)
        return
    # One read-only request per installation and off-shift cycle. A fault, a
    # rejected result or a timeout stays visible until a person chooses Retry.
    # Do this even when the browser is still choosing the work cameras.
    if (not robot_check.current(mem) and profile.get("movement") != "diagnostic"
            and api.running and api.running.station is station and api.running.watched()
            and not positions(station)["active"]):
        check_robot(station, {"id": profile["id"]})
        return
    if (profile["driver"] == "nexarm" and not profile.get("workcell") and api.running
            and api.running.station is station and api.running.watched()
            and (mem.get("shift_end", 0) > time.time() or (profile.get("movement") != "diagnostic"
                 and mem.get("arm_status") == "online" and station.cameras()))):
        # The ordinary ten-second health check can miss short jobs. Reuse the
        # fixed read-only status endpoint without starting a new controller.
        try:
            observe_timing(station, local(8737, "/api/status"))
        except (OSError, ValueError, http.client.HTTPException):
            mem.pop("bench_clock", None)
        return
    run = mem.get("robot_check")
    if (not run or not robot_check.current(mem) or run["driver"] not in ("i2rt", "vendor", *workcell.NETWORK)
            or mem["kit"].get("movement")
            or run.get("interrupted") or time.monotonic()-run["started"] > robot_check.TTL):
        return
    # These drivers only read a local status file. During the bounded reply
    # window, check its contents once per tick. Even a same-size fault report
    # can share the preceding timestamp. An unreadable report must fail closed.
    poll(station)


def installation(station, body):
    p = station.memory.get("kit")
    if not p or p["id"] != body.get("id"):
        raise Trouble("Reopen the assigned hardware setup.")
    if positions(station)["active"]:
        raise Trouble("End monitoring before checking the installation.")
    return p


@offer("hardware.check")
@serial_read
def check_robot(station, body):
    """Select the assigned local status source. This handler cannot initiate robot motion."""
    profile = installation(station, body)
    if set(body) != {"id"} or profile.get("movement") == "diagnostic":
        raise Trouble("Open the assigned manufacturer's setup.")
    if profile.get("unattended"):
        if (station.memory.get("auto_check") or {}).get("state") != "held":
            raise Trouble("This installation checks itself automatically.")
        poll(station, retry=True)
    else:
        robot_check.begin(station, profile)
        poll(station)
    if installation(station, body) != profile:
        raise Trouble("The hardware setup changed. Check again.")
    checked = state(station)
    result = checked["robotCheck"]
    station.note("Checked robot.", hardware=profile["id"], driver=profile["driver"],
                 arms=result["arms"], outcome=result["reason"])
    return result


@offer("hardware.reviewTrial")
@serial_read
def review_trial(station, body):
    p = installation(station, body)
    if qualification.managed(station):
        raise Trouble("This setup is checked by Station during the unpaid test.")
    poll(station)
    checked = state(station)
    if (p != installation(station, body) or not p.get("workcell") or not checked["verified"]
            or checked["missing"] or set(checked["aligned"]) != set(p["views"])):
        raise Trouble("Check the arm and match every camera before reviewing this trial.")
    workcell.save_review(station, p, body)


@offer("hardware.verify")
def verify(station, body):
    p = installation(station, body)
    if p.get("unattended") or qualification.managed(station):
        raise Trouble("This installation needs a current controller result.")
    if p["driver"] == "nexarm":
        raise Trouble("Record the result from Hiwonder’s software in Hardware.")
    if p.get("movement"):
        raise Trouble("This setup needs a measured result from the installed controller and instrument.")
    poll(station)
    if p != station.memory.get("kit") or state(station)["arm"] != "online":
        raise Trouble("Check the robot in its own software first.")
    if p["driver"] != "anvil" or robot_check.count(p) != 1 or station.memory.get("robot_file"):
        raise Trouble("Use Check robot to read the manufacturer's result.")
    if body.get("confirmed") is not True:
        raise Trouble("Confirm the manufacturer's checks first.")
    station.memory["confirmed"] = True
    station.note("Operator confirmed the manufacturer checks.", hardware=p["id"])


@offer("hardware.hiwonder")
def record_hiwonder(station, body):
    """Record a technician's result for a monitoring bench only. No calibration command."""
    if qualification.managed(station):
        raise Trouble("Station needs the actual controller result for this setup.")
    p = installation(station, body)
    if p.get("unattended") or p.get("calibration") != "manufacturer" or p["driver"] != "nexarm":
        raise Trouble("Open the assigned Hiwonder setup.")
    note = body.get("result")
    if not isinstance(note, str) or not 1 <= len(note.strip()) <= 240 or body.get("passed") is not True:
        raise Trouble("Record the actual Hiwonder check and its result.")
    poll(station)
    mem = station.memory
    details = mem.get("nexarm") or {}
    if (installation(station, body) != p or mem.get("arm_status") != "check" or
            details.get("stage") != "manufacturer" or not details.get("prompt") or
            details["prompt"] != body.get("prompt") or details["prompt"] != mem.get("maker_prompt") or
            mem.get("maker_adapter") or (details.get("stopped") and body.get("resolved") is not True)):
        raise Trouble("The controller or check changed. Review the current Hiwonder result first.")
    station.note("Installer recorded a Hiwonder check.", hardware=p["id"], result=note.strip(),
                 reviewed_prior_stop=bool(details.get("stopped")))
    mem["maker_record"] = details["prompt"]
    poll(station)
    if mem.get("maker_source") != "installer":
        raise Trouble("The arm status changed. Check the controller before continuing.")


@offer("hardware.probe")
def probe(station, body):
    """Two fresh observations bracketed by live readbacks. Never credited as a movement."""
    p = installation(station, body)
    mem = station.memory
    views = set(p["views"])
    pos = positions(station)
    if (p.get("movement") != "diagnostic" or views != set(nexarm_evidence.ROLES)
            or set(state(station)["aligned"]) != views):
        raise Trouble("Check the assigned cameras first.")
    wait = "Waiting for two fresh readings from the same stationary arm."
    try:
        report = local(8737, "/api/status")
        stage = nexarm_status.inspect(report)[1].get("stage")
        connection, measured = feedback(report)
        if (not connection or connection != mem.get("motion_connection")
                or stage not in ("start", "position", "verified", "enabled")):
            raise Trouble(wait)
        sample = report["arm"]["pose"]
        if set(body) == {"id"}:
            mem.pop("probe", None)
            token = os.urandom(12).hex()
            mem["probe_start"] = (token, connection, measured, sample, stage, pos, time.time())
            return {"token": token}
        first = mem.pop("probe_start", None)
        if (not first or first[0] != body.get("token") or first[1] != connection
                or measured <= first[2] or not nexarm_position.same(first[3], sample)
                or first[4] != stage or first[5] is not pos or not 0 < time.time()-first[6] < 10):
            raise Trouble(wait)
        photos = []
        last = first[6]*1000-5
        sets = body["sets"]
        if not isinstance(sets, list) or len(sets) != 2:
            raise Trouble(wait)
        for frames in sets:
            if set(frames) != views:
                raise Trouble(wait)
            times = [v for f in frames.values() for v in f["at"]]
            if (len(times) != 2*len(views) or not all(map(movement.valid, times)) or
                    not last < min(times) <= max(times) <= time.time()*1000+5 or
                    max(times)-min(times) > 500 or any(len(f["at"]) != 2 or f["at"][0] > f["at"][1]
                                                       for f in frames.values())):
                raise Trouble(wait)
            last = max(times)
            photos.append({k: v["jpeg"] for k, v in frames.items()})
        value = nexarm_evidence.vision(photos)
        check = local(8737, "/api/status")
        if (feedback(check)[0] != connection or connection != mem.get("motion_connection")
                or nexarm_status.inspect(check)[1].get("stage") != stage
                or not nexarm_position.same(check["arm"]["pose"], sample)
                or installation(station, body) != p or positions(station) is not pos
                or set(state(station)["aligned"]) != views or mem.get("probe_start")):
            raise Trouble(wait)
        result = "steady" if nexarm_evidence.still(value) else "uncertain"
        mem["probe"] = dict(state=result, at=time.monotonic(), pose=sample, stage=stage)
        return {"state":result}
    except Trouble:
        raise
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError, OSError,
            http.client.HTTPException, subprocess.SubprocessError):
        raise Trouble("Could not confirm a steady gripper in both camera samples.") from None


def solve(data):
    try:
        proc = subprocess.run(workers.command("alignment"),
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
    if not p.get("unattended"):
        if "round" in body:
            raise Trouble("This calibration check has ended.")
        return _align(station, body)
    with _reader:
        run = _camera_round(station, body)
        role = body.get("role")
        if (role not in p["views"] or role in run["views"] or run.get("reading")
                or body.get("save") is not False):
            raise Trouble("Use the active calibration check.")
        run["reading"] = role
    try:
        stamps = body.get("times")
        device = station.facts["parts"]["camera:" + role]["source"].get("device")
        if (not device or body.get("device") != device
                or not isinstance(stamps, list) or len(stamps) != 4 or not all(map(movement.valid, stamps))
                or not run["at"] * 1000 - 5 <= stamps[0] <= stamps[1] < stamps[2] <= stamps[3] <= time.time()*1000 + 5
                or not body.get("first") or body["first"] == body.get("jpeg")):
            raise Trouble("Station needs two fresh pictures from the work camera.")
        result = _align(station, body)
        with _reader:
            _camera_round(station, body)
            if result.get("matched"):
                run["views"].add(role)
                run.pop("reading", None)
            else:
                unattended.hold(station, "camera")
        return result
    except Exception:
        with _reader:
            if station.memory.get("auto_check") is run:
                unattended.hold(station, "camera")
        raise


@serial_read
def camera_lost(station, role, reason="camera"):
    station.memory.get("commissioning", {}).get("checked", {}).pop(role, None)
    run = station.memory.get("auto_check") or {}
    if not run.get("native") and run.get("state") in ("checking", "passed"):
        unattended.hold(station, reason)


def _camera_round(station, body):
    run = station.memory.get("auto_check") or {}
    if (not installation(station, body).get("unattended") or run.get("state") != "checking"
            or run["native"] or run["ticket"] != body.get("round") or not unattended.allowed(station.memory)
            or not run.get("tab") or run["tab"] != body.get("tab")
            or not api.running or run["tab"] not in api.running.pages):
        raise Trouble("This calibration check has ended.")
    return run


@offer("hardware.calibrationViews")
@serial_read
def calibration_views(station, body):
    """Only one window can supply a round of images. It cannot report a pass."""
    p = installation(station, body)
    run = station.memory.get("auto_check") or {}
    tab = body.get("tab")
    if (not p.get("unattended") or run.get("state") != "checking" or run["native"]
            or run["ticket"] != body.get("round")
            or not unattended.allowed(station.memory) or not isinstance(tab, str)
            or not api.running or tab not in api.running.pages):
        return {"mine": False}
    if body.get("failed") is True:
        _camera_round(station, body)
        unattended.hold(station, "camera")
        return {"mine": False}
    if run.get("tab") or state(station)["missing"]:
        return {"mine": False}
    run["tab"] = tab
    return {"mine": True}


def _align(station, body):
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
    if qualification.managed(station) and (prior is None or body.get("save") is True):
        raise Trouble("This installation must use the program's approved camera references.")
    if prior is None and body.get("save") is not True:
        raise Trouble("Confirm the approved view before saving the reference.")
    by = body.get("by")
    if scene and prior is None and by is not None and not (isinstance(by, str) and 1 <= len(by.strip()) <= 80):
        raise Trouble("Leave the optional reference note blank or use a short name.")
    if scene and prior is not None and body.get("save") is True:
        raise Trouble("This view already has a reference. Check it again.")
    # A failed check or a camera interruption must revoke any earlier match.
    forget_wrist(pos, role if role in WRISTS else None)
    pos["checked"][role] = False
    times = pos.setdefault("times", {})
    times.pop(role, None)
    jaw = scene and p["driver"] == "nexarm" and role == "above"
    if jaw:
        pos.pop("jaws", None)
    token = object()
    attempts = pos.setdefault("attempts", {})
    attempts[role] = token
    recover = recovery_enabled(p) and role in WRISTS and prior is not None and bool(body.get("first"))
    fixed = set(p["views"]) - WRISTS
    anchor_tokens = {k: attempts.get(k) for k in fixed}

    def anchors():
        return all(pos["checked"].get(k) and time.monotonic()-times.get(k, -60) < 30
                   and attempts.get(k) is anchor_tokens[k] for k in fixed)

    before = wrist_reading(station, p) if recover and anchors() else None
    found = solve({"method": p["alignment"], "jpeg": body.get("jpeg"), "pair": bool(p.get("unattended")),
                   "first": body.get("first"), "prior": prior, "nexarm_above": jaw,
                   "wrist_recheck": before is not None})
    correction = found.get("correction")
    if correction:
        after = wrist_reading(station, p)
        if before is None or not (nexarm_position.same(before, after) if p["driver"] == "nexarm" else before == after):
            raise Trouble("The arm reading changed during the camera check. Wait for a steady view.")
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
                # A successful paired comparison is the evidence. A lab operator's
                # optional name is independent of whether the readings matched.
                evidence = {"at": now(), "matched": True}
                if by:
                    evidence["by"] = by.strip()
                updated.setdefault("approval", {})[role] = evidence
            write_json(station.home / "alignment.json", {**updated, "key": pos["key"]}, private=True)
            station.note("Camera reference saved.", hardware=p["id"], camera=role)
            if not scene:
                pos["checked"].pop(role, None)
                return {"saved": True}
        if correction:
            if not recover or not anchors():
                raise Trouble("The fixed views changed. Check the cameras together.")
            pos.setdefault("offsets", {})[role] = {"pose": before, "correction": correction}
        pos["checked"][role] = found["ok"]
        if found["ok"]:
            times[role] = time.monotonic()
        if jaw and found["ok"] and found.get("jaws"):
            pos["jaws"] = found["jaws"]
        return {"saved": prior is None and found["ok"], "matched": found["ok"], "change": found["change"]}


@offer("hardware.lens")
def lens(station, body):
    """Optional camera intrinsics from varied grid positions. Keep only corners, never photographs."""
    p = installation(station, body)
    if p.get("unattended"):
        raise Trouble("Turn off unattended calibration in Jobs before changing the lens setup.")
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
