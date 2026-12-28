"""Verification of an already proven workcell. No images or robot instructions from the office."""

import copy
import math
import time

from .files import changed_bytes, load, read_json, write_json
from .timing import digest

VIEWS = "station-view-reference.json"


def view_pack(hardware, approved):
    """Extract only the measured reference for the assigned roles. No pairing IDs or reviewer details."""
    method = hardware.get("alignment", "scene")
    field = "features" if method == "scene" else "points"
    values = approved.get(field) or {}
    if not hardware.get("views") or set(values) != set(hardware["views"]) or not all(values.values()):
        raise ValueError("Supply measured camera references for every role.")
    return {"method": method, field: values}


def export_reference(folder):
    """For the commissioning lab. Package the camera reference once with the approved controller."""
    current = read_json(folder / "station.json")["equipment"]
    measured = read_json(folder / "alignment.json") or {}
    key = measured.get("key") or []
    if len(key) != 3 or key[0] != current["id"] or key[2] != current.get("alignment", "scene"):
        raise ValueError("Use measurements from this exact setup.")
    pack = view_pack(current, measured)
    write_json(folder / VIEWS, pack, private=True)
    return digest("views-1", pack)


def binding(folder, read_setup):
    """The trusted adapter reads actual parts, settings and effective controller limits, never form fields."""
    p = read_json(folder / "station.json")["equipment"]
    pack = view_pack(p, read_json(folder / VIEWS) or {})
    return {"layout": digest("views-1", pack), "machine": measured(read_setup)}


def measured(read_setup):
    actual = read_setup()
    if not isinstance(actual, dict) or set(actual) != {"limits", "parts", "settings"}:
        raise ValueError("Read parts, settings and motion limits from the equipment.")
    for values in actual.values():
        if not isinstance(values, dict) or not 1 <= len(values) <= 128:
            raise ValueError("Incomplete configuration readback.")
        for k, v in values.items():
            if not (
                isinstance(k, str)
                and k.strip()
                and len(k) <= 100
                and (
                    (isinstance(v, str) and v.strip() and len(v) <= 200)
                    or (type(v) in (float, int) and math.isfinite(v))
                )
            ):
                raise ValueError("Use named equipment readings.")
    return digest("effective-controller-1", actual)


def grant(station):
    return station.memory.get("inspection") or station.memory.get("one_test") or {}


def managed(station):
    g = grant(station)
    p = station.memory.get("kit") or {}
    return g.get("qualified") is True and g.get("hardware") == p.get("id")


def assign(station, there, reply):
    """An inspection can report readings only. Never create a setup, permit or passing camera result."""
    mem = station.memory
    kit = mem.get("kit") or {}
    prior = grant(station)
    plan = reply.get("oneTest")
    inspecting = reply.get("inspectSetup")
    value = plan or inspecting
    mem.pop("one_test", None)
    mem.pop("inspection", None)
    if (
        isinstance(value, dict)
        and value.get("hardware") == kit.get("id")
        and kit.get("workcell")
        and isinstance(value.get("recipe"), str)
        and len(value["recipe"]) == 64
        and bool(plan) != bool(inspecting)
    ):
        if plan and plan.get("asset") and type(plan.get("setup")) is int and plan["setup"] > 0:
            mem["one_test"] = dict(plan, link=there["id"])
        elif inspecting:
            mem["inspection"] = dict(inspecting, qualified=True, link=there["id"])
    if prior.get("recipe") != grant(station).get("recipe") or prior.get("link") != grant(station).get("link"):
        mem.pop("commissioning", None)
        mem.pop("reference_cache", None)
        mem.pop("robot_result", None)
        mem.pop("robot_check", None)


def reference(station, p):
    """The reference is bound to the controller recipe, never learned from this site's first frame."""
    from . import production

    g = grant(station)
    report = read_json(station.home / production.REPORT) or {}
    profile = report.get("profile") or {}
    if (
        not profile.get("qualification")
        or profile.get("job") != station.facts.get("name")
        or profile.get("hardware") != p["id"]
        or production.recipe(profile) != g.get("recipe")
    ):
        return {}
    try:
        path = station.home / VIEWS
        cached = station.memory.get("reference_cache")
        if cached and cached[0] != g["recipe"]:
            cached = None
        revision, data = changed_bytes(path, cached and cached[1])
        if data is None:
            pack = cached[2]
        else:
            pack = view_pack(p, load(data.decode("utf-8-sig")) or {})
            if digest("views-1", pack) != profile["qualification"]["layout"]:
                return {}
        station.memory["reference_cache"] = (g["recipe"], revision, pack)
        return copy.deepcopy(pack)
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        return {}


def refresh(station, p):
    """Ask for a fresh controller observation once per cycle. Never send motion or reset commands."""
    from . import robot_check

    mem = station.memory
    if not managed(station) or p.get("unattended") or mem.get("shift_end", 0) > time.time():
        return
    check = mem.get("robot_check") or {}
    if not robot_check.current(mem) or (
        not mem.get("robot_result") and time.monotonic() - check.get("started", 0) > robot_check.TTL
    ):
        robot_check.begin(station, p)


def mismatch(station, current):
    if not managed(station):
        return None
    cell = current.get("cell") or {}
    if current.get("arm") in ("fault", "sim") or cell.get("state") in ("fault", "simulation"):
        return "calibration"
    if cell.get("state") == "mismatch":
        return "program" if "program" in cell.get("fields", []) else "parts"
    if current.get("moved"):
        return "views"
    if cell.get("state") == "commissioning":
        # Report a latched stop even after the live executor heartbeat ages out.
        # A stopped controller cannot be the source of its own recovery.
        from . import production

        report = read_json(station.home / production.REPORT) or {}
        if report.get("state") == "held" or not production.fresh(report.get("at"), 1.5):
            return "calibration"
        if not current.get("saved") or (current.get("active") and current.get("missing")):
            return "views"
    return None
