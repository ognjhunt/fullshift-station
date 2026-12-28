"""Read-only calibration checks for a single commissioned hardware configuration.

The local controller, not the office or a web form, supplies the actual failure-test
results and live safeguard status. The office can approve exactly that installation.
Nothing here commands the controller, changes its settings or approves a reference.
"""
import hashlib
import json
import os
import re
import sys
import time

from . import api, calibration_feed, movement, robot_check, workcell
from .files import Trouble, read_json, write_json

# Failure modes that the installed protection must have caught AND contained.
BASE = {"controller", "guard", "feedback", "timeout", "camera", "disagreement"}
REASONS = {"controller", "protection", "changed", "program", "measurement", "blocked",
           "camera", "interrupted", "timeout", "tests", "busy"}
LATCH = "calibration-check.json"


def required(profile):
    cases = set(BASE)
    if robot_check.count(profile) == 2:
        cases.add("wrongArm")
    if profile.get("movement") == "instrument":
        cases.add("instrument")
    if profile.get("workcell"):
        cases.add("program")
    return cases


def approved(value):
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value) is not None


def _protection(p, data, active=False):
    """Validate the controller's part even while a technician is still approving the views."""
    safety = data.get("protection")
    if (not isinstance(safety, dict) or set(safety) - {"cameras"} != {
            "setup", "asset", "revision", "tests", "at", "monitoring", "holdReady", "clear", "idle"}
            or safety["setup"] != p["id"] or not workcell.label(safety["asset"])
            or not workcell.label(safety["revision"]) or safety["monitoring"] is not True
            or safety["holdReady"] is not True or type(safety["clear"]) is not bool
            or type(safety["idle"]) is not bool
            or not workcell.number(safety["at"]) or not workcell.number(data.get("at"))
            or not safety["at"] <= data["at"] <= time.time()
            or not 0 <= time.time() - safety["at"] <= workcell.TTL):
        return None, "protection"
    if not safety["clear"]:
        return None, "blocked"
    tests = safety["tests"]
    if (not isinstance(tests, dict) or not required(p).issubset(tests)
            or not all(workcell.label(name) for name in tests)
            or any(not isinstance(v, dict) or set(v) != {"detected", "held"}
                   or v["detected"] is not True or v["held"] is not True for v in tests.values())):
        return None, "tests"
    if (data.get("driver") != p["driver"] or data.get("id") != p["id"]
            or data.get("connected") is not True or data.get("fault") is not False
            or data.get("sim") is not False or not workcell.label(data.get("connection"))
            or data.get("calibrated") is not True or p.get("movement") == "diagnostic"):
        return None, "controller"
    if not active and not safety["idle"]:
        return None, "busy"
    if "cameras" in safety and not calibration_feed.valid(safety["cameras"], p["views"]):
        return None, "camera"
    return [safety["asset"], safety["revision"], sorted(tests), safety.get("cameras")], None


def _scope(station, p, data, saved, active):
    """Produce an opaque identifier. No device IDs, results or test notes leave the site."""
    reader, reason = _protection(p, data, active)
    if reason:
        return None, reason
    safety = data["protection"]
    if p.get("workcell"):
        cell = data if p["driver"] in workcell.NETWORK else read_json(station.home / "work-status.json")
        if (not isinstance(cell, dict) or cell.get("asset") != safety["asset"]
                or (not active and cell.get("phase") == "running")
                or workcell.status(station, p, cell)["state"] != "matched"):
            return None, "program"
    plan = None
    if p.get("movement") == "instrument":
        plan = read_json(station.home / "motion-plan.json")
        if not plan or (station.memory.get("motion") or {}).get("state") != "measured":
            return None, "measurement"
    if p["driver"] == "nexarm":
        detail = station.memory.get("nexarm") or {}
        if (p.get("calibration") != "manufacturer" or detail.get("stopped")
                or station.memory.get("maker_source") != "controller"
                or data["connection"] != station.memory.get("motion_connection")):
            return None, "controller"
    field = "features" if p["alignment"] == "scene" else "points"
    def compared(role):
        proof = saved.get("approval", {}).get(role, {})
        # Keep the exact prior digest of existing approved installations.
        return proof.get("by") or (proof.get("matched") is True and proof.get("at"))
    if (not isinstance(saved.get(field), dict) or set(saved[field]) != set(p["views"])
            or (field == "features" and not all(compared(k) for k in p["views"]))
            or set(station.views()) != set(p["views"])):
        return None, "camera"
    facts = station.facts
    layout = {k: facts["parts"]["camera:" + k] for k in p["views"]}
    equipment = {k: v for k, v in p.items() if k not in ("packing", "unattended")}
    scope = ["unattended-v1", facts["name"], facts["id"], sys.platform, equipment, layout, saved, plan, *reader]
    encoded = json.dumps(scope, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest(), None


def _answer(station, p, data, saved, key):
    """Observe a real request/response before offering this capability or crediting a run."""
    mem = station.memory
    if not robot_check.current(mem):
        return False, None
    req = mem["robot_check"]
    # Check a fast reader's saved reply just as strictly as the latest sample.
    # A good heartbeat following a rejected one-shot cannot erase that rejection.
    try:
        reader, reason = _protection(p, data)
        if reason:
            return False, reason
        if req.get("answered_link"):
            if req["answered_link"] != data["connection"] or req["answered_reader"] != reader:
                return False, "changed"
            if data["protection"]["at"] < req["answered_at"]:
                return False, "protection"
            return True, None
        reply = robot_check.response(station, data)
        if not reply:
            return False, None
        if (not req["at"] <= reply["at"] <= req["at"] + robot_check.TTL
                or reply.get("connection") != data.get("connection")
                or robot_check.inspect_report(dict(mem), p, reply) != "online"):
            return False, "controller"
        checked, reason = _protection(p, reply)
        if reason or checked != reader:
            return False, reason or "changed"
        observed = reply["protection"]["at"]
        if not req["at"] <= observed <= data["protection"]["at"]:
            return False, "protection"
        if key and reply is not data:
            scope, reason = _scope(station, p, reply, saved, False)
            if reason or scope != key:
                return False, reason or "changed"
            if p.get("movement") == "instrument":
                plan = read_json(station.home / "motion-plan.json")
                record = reply.get("movement")
                if (not isinstance(record, dict) or record.get("connection") != reply["connection"]
                        or movement.verify_series(plan, record, setup=p["id"], driver=p["driver"],
                                                  now=time.time())["state"] != "measured"):
                    return False, "measurement"
            if (p["driver"] == "nexarm" and (not workcell.number(reply.get("checked_at"))
                    or not mem.get("maker_after", 0) < reply["checked_at"] <= reply["at"])):
                return False, "controller"
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError, IndexError, OSError):
        return False, "controller"
    req.update(answered_link=reply["connection"], answered_reader=reader, answered_at=observed)
    return True, None


def _record(station, state, reason=None, *, ticket=None, token=None, manual=False):
    mem = station.memory
    p = mem["kit"]
    row = dict(id=p["id"], key=p["unattended"], state=state, cycle=mem.get("cycle", 0))
    if reason:
        row["reason"] = reason
    if ticket:
        row.update(ticket=ticket, token=token)
    write_json(station.home / LATCH, row, private=True)
    station.note("Unattended calibration " + state + ".", hardware=p["id"],
                 cycle=row["cycle"], reason=reason, approval=p["unattended"][:12],
                 trigger=("recheck" if manual else "automatic") if ticket else None)


def _withdraw(station, run):
    """Cancel only unclaimed requests for this exact round. Late replies carry an unusable nonce."""
    if run.get("state") != "checking":
        return
    for name, field in ((robot_check.REQUEST, "token"), (calibration_feed.REQUEST, "ticket")):
        path = station.home / name
        row = read_json(path)
        if isinstance(row, dict) and run.get(field) and row.get(field) == run[field]:
            path.unlink(missing_ok=True)


def restore(station):
    """A reboot never restores a pass, retries an interrupted check or forgets a failure."""
    mem = station.memory
    for k in ("auto_check", "candidate", "calibration_allowed", "protected_at"):
        mem.pop(k, None)
    p = mem.get("kit")
    if not p or not p.get("unattended"):
        return
    path = station.home / LATCH
    if not path.exists():
        return
    record = read_json(path)
    if isinstance(record, dict):
        if record.get("id") != p["id"] and record.get("id"):
            return
        _withdraw(station, record)
        # A newly commissioned procedure gets its own first round. Nothing
        # about the previous installation can grant verification to this one.
        if (record.get("state") in ("held", "passed") and approved(record.get("key"))
                and (record["key"] != p["unattended"] or record["state"] == "passed")):
            return
    reason = record.get("reason") if isinstance(record, dict) else None
    if (isinstance(reason, str) and reason in REASONS and record.get("state") == "held"
            and record.get("key") == p["unattended"]):
        mem["auto_check"] = dict(state="held", reason=reason)
    else:
        hold(station, "interrupted")


def hold(station, reason):
    mem = station.memory
    run = mem.get("auto_check") or {}
    if not (mem.get("kit") or {}).get("unattended") or run.get("state") == "held":
        return
    mem["auto_check"] = dict(state="held", reason=reason)
    mem.pop("robot_result", None)
    mem["commissioning"] = {}
    _record(station, "held", reason)
    _withdraw(station, run)


def allowed(mem):
    lease = mem.get("calibration_allowed")
    return bool(lease and 0 <= time.monotonic() - lease[0] < 30
                and 0 <= time.time() - lease[1] < 30 and not mem.get("unreachable"))


def _watched(station):
    return bool(api.running and api.running.station is station and api.running.watched())


def background(station):
    """Only a paired, approved, currently protected camera reader can keep Station open."""
    mem = station.memory
    run = mem.get("auto_check") or {}
    return bool(run.get("native") and run.get("state") in ("checking", "passed") and allowed(mem))


def _begin(station, data, manual):
    mem = station.memory
    p = mem["kit"]
    # Write the pending state BEFORE issuing the one-shot observation request.
    mem["commissioning"] = {}
    mem["auto_check"] = dict(state="held", reason="interrupted")
    ticket, token = os.urandom(16).hex(), os.urandom(16).hex()
    native = "cameras" in data["protection"] and not _watched(station)
    _record(station, "checking", ticket=ticket, token=token, manual=manual)
    robot_check.begin(station, p, token=token)
    request = mem["robot_check"]
    run = dict(state="checking", link=data["connection"], token=request["token"], ticket=ticket,
               at=request["at"], started=request["started"], cycle=request["cycle"],
               native=native, observed=data["protection"]["at"], answered=False, views=set())
    if p["driver"] == "anvil":
        run["anvil"] = mem["anvil_clock"][0]
    mem["auto_check"] = run
    if native:
        calibration_feed.request(station, run, data["protection"]["cameras"])


def observe(station, data, arm, pos, saved, manual=False):
    """Advance one bounded check under hardware's reader lock. A hold needs an explicit recheck."""
    mem = station.memory
    p = mem["kit"]
    mem.pop("candidate", None)
    key = p.get("unattended")
    if not key and "protection" not in data:
        return
    run = mem.get("auto_check") or {}
    active = pos["active"]
    if key and run.get("state") == "held" and not manual:
        return
    if key and not active and not allowed(mem):
        if run.get("in_shift") and run["cycle"] == mem.get("cycle", 0):
            return  # The previous shift expired. Wait for the office's next cycle.
        if run.get("state") in ("checking", "passed"):
            hold(station, "interrupted")
        if manual:
            raise Trouble("Reconnect to Jobs and end monitoring before checking again.")
        return
    if key and active and run.get("state") != "passed":
        hold(station, "interrupted")
        return
    try:
        candidate, reason = _scope(station, p, data, saved, active)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError, OSError):
        candidate, reason = None, "protection"
    if arm != "online":
        reason = "controller" if arm in ("fault", "sim", "offline") else reason or "controller"
    if not reason and data["protection"]["at"] < run.get("observed", 0):
        reason = "protection"
    if not reason:
        mem["protected_at"] = data["protection"]["at"]
    if not key:
        answered, rejection = _answer(station, p, data, saved, None)
        if not answered and not reason:
            reason = rejection or "controller"
        mem["candidate"] = (dict(state="unqualified", reason=reason) if reason else
                            dict(state="available", key=candidate))
        if not reason and "cameras" in data["protection"]:
            mem["candidate"]["background"] = True
        return
    if not run and reason == "busy" and arm == "online":
        # No attempt has begun. A just-ended shift can still be winding down.
        return
    if reason or candidate != key:
        hold(station, reason or "changed")
        if manual:
            raise Trouble("Resolve the reported problem before repeating the calibration check.")
        return
    if (not active and not _watched(station) and "cameras" not in data["protection"]
            and run.get("state") != "checking"):
        # Closing a window after a completed browser check withdraws readiness.
        # Wait for the camera source to return before issuing a new challenge.
        if run.get("state") == "passed":
            mem.pop("auto_check", None)
            mem.pop("robot_result", None)
            mem["commissioning"] = {}
        if manual:
            raise Trouble("Open Station to check the work cameras.")
        return
    if manual or not run or run.get("cycle") != mem.get("cycle", 0):
        if not active:
            _begin(station, data, manual)
        return
    if (run["link"] != data["connection"] or not robot_check.current(mem)
            or mem["robot_check"].get("interrupted")
            or (p["driver"] == "anvil" and run["anvil"] != mem["anvil_clock"][0])
            or run["token"] != mem["robot_check"]["token"]):
        hold(station, "changed")
        return
    run["observed"] = data["protection"]["at"]
    if run["state"] == "passed":
        run["in_shift"] = active
        # A native match is never a substitute for the live monitoring feed.
        # Hand off only a completed check. A lost view during a check is a hold.
        native = "cameras" in data["protection"] and not _watched(station)
        if not active and (pos.get("expired") or native != run["native"]):
            _begin(station, data, False)
        elif (not run["native"] or active) and not all(pos["checked"].get(k) for k in p["views"]):
            hold(station, "camera")
        return
    if (not 0 <= time.monotonic() - run["started"] <= robot_check.TTL
            or not 0 <= time.time() - run["at"] <= robot_check.TTL):
        hold(station, "timeout")
        return
    if run.get("tab") and (not _watched(station) or run["tab"] not in api.running.pages):
        hold(station, "interrupted")
        return
    if not run["answered"] and arm == "online":
        run["answered"], rejection = _answer(station, p, data, saved, key)
        if rejection:
            hold(station, rejection)
            return
    if run["native"]:
        matched = calibration_feed.result(station, run)
        if matched is False:
            hold(station, "camera")
            return
        if matched:
            run["views"] = set(p["views"])
    if run["answered"] and run["views"] == set(p["views"]):
        if not run["native"] and not all(pos["checked"].get(k) for k in p["views"]):
            hold(station, "camera")
            return
        _record(station, "passed")
        run.update(state="passed")


def summary(mem, verified, complete):
    """Local UI and allowlisted heartbeat. Raw readings and request tokens stay local."""
    p = mem["kit"]
    fresh = 0 <= time.time() - mem.get("protected_at", 0) <= workcell.TTL
    if not p.get("unattended"):
        candidate = mem.get("candidate")
        if candidate and (candidate["state"] != "available" or fresh and verified and complete):
            return candidate
        return None
    run = mem.get("auto_check") or {}
    if run.get("state") == "held":
        return dict(state="held", reason=run["reason"])
    if not run or run["cycle"] != mem.get("cycle", 0):
        return dict(state="waiting")
    if run["state"] == "passed":
        active = mem.get("shift_end", 0) > time.time()
        if fresh and (active or allowed(mem)) and verified and (complete or run["native"]):
            result = dict(state="passed", key=p["unattended"])
            if run["native"]:
                result["background"] = True
            return result
        return dict(state="waiting")
    return dict(state="checking")
