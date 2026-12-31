"""Versioned, read-only equipment observations shared by integrators and Records.

Only the existing readers touch devices. None of these observations grant a
permit, confirm a calibration or establish that a unit was accepted.
"""

import re
import time

from . import timing, workcell, field_run
from .files import read_json


def measurements(joints=None, unit=None, gripper=None, limits=None):
    """Optional manufacturer telemetry, in the stated units. For a pair, the left arm's joints, then the right's."""
    if joints is not None and (
        unit not in ("rad", "deg", "native")
        or not isinstance(joints, (tuple, list))
        or not 1 <= len(joints) <= 16
        or not workcell.vector(joints, len(joints))
    ):
        raise ValueError("Provide finite, measured joint positions and their units.")
    if gripper is not None and (
        not isinstance(gripper, dict)
        or set(gripper) != {"value", "unit"}
        or gripper["unit"] not in ("mm", "rad", "deg", "normalized", "native")
        or not workcell.number(gripper["value"])
    ):
        raise ValueError("Provide a measured gripper reading and its units.")
    if limits is not None and (
        not joints
        or not isinstance(limits, (list, tuple))
        or len(limits) != len(joints)
        or not all(workcell.vector(pair, 2) and pair[0] < pair[1] for pair in limits)
    ):
        raise ValueError("Supply one measured range per joint in the same units.")
    return dict(
        joints=list(joints) if joints is not None else None,
        unit=unit if joints is not None else None,
        gripper=gripper,
        limits=limits,
    )


def signal(runner, asset, attempt):
    """The same private correlation ID as timing.Clock, never the external order."""
    return timing.digest(
        timing.digest(runner.job, runner.setup, runner.profile["driver"], runner.connection, asset), attempt
    )


def requirements(station, facts):
    job = station.job(facts) or {}
    return {
        key: job[key]
        for key in ("id", "rev", "title", "proof", "reject", "finished", "not_counted")
        if isinstance(job.get(key), str) or type(job.get(key)) is int
    }


def inventory(station, facts):
    kit = facts.get("equipment") or {}
    views = station.views(facts)
    return dict(
        hardware=kit.get("id"),
        name=kit.get("name"),
        driver=kit.get("driver"),
        arms=kit.get("armCount", 1) if kit else None,
        plan={
            k: v
            for k, v in (kit.get("workcell") or {}).items()
            if k in ("program", "tool", "fixture", "grams", "tcp")
        },
        cameras=[
            dict(role=role, revision=views.get(role), model=kit.get("models", {}).get(role))
            for role in kit.get("views", views)
        ],
        alignment=kit.get("alignment"),
        computerOS=kit.get("computerOS"),
        packing=kit.get("packing", []),
    )


def _fields(obj, keys):
    """Only scalars under declared names can cross from a saved configuration to a customer."""
    if not isinstance(obj, dict):
        return {}
    return {k: obj[k] for k in keys.split() if k in obj and type(obj[k]) in (int, str, float, type(None))}


def public(version):
    """Rebuild nested objects even for old records. Never copy an adapter's private configuration."""
    if (
        not isinstance(version, dict)
        or not isinstance(version.get("id"), str)
        or not re.fullmatch("[a-f0-9]{64}", version["id"])
    ):
        return None
    kit = version.get("inventory")
    if not isinstance(kit, dict):
        return None
    plan = kit.get("plan") or {}
    public_plan = _fields(plan, "program fixture tool grams")
    if isinstance(plan, dict) and workcell.vector(plan.get("tcp"), 3):
        public_plan["tcp"] = plan["tcp"]
    parts = kit.get("packing")
    cameras = kit.get("cameras")
    inventory = _fields(kit, "hardware name driver arms alignment computerOS")
    inventory.update(
        plan=public_plan,
        cameras=[_fields(v, "model role revision") for v in cameras] if isinstance(cameras, list) else [],
        packing=[_fields(v, "group name qty supply") for v in parts] if isinstance(parts, list) else [],
    )
    model = version.get("intelligence")
    intelligence = None
    if isinstance(model, dict):
        intelligence = _fields(
            model, "provider model version sdk controller input output hz horizon callLimit maxAgeSeconds arms"
        )
        views = model.get("views")
        roles = {v.get("role") for v in inventory["cameras"]}
        if isinstance(views, dict):
            intelligence["views"] = {
                k: v
                for k, v in views.items()
                if isinstance(v, str) and v in roles and re.fullmatch("[A-Za-z0-9_]{1,64}", k)
            }
        channels = 14 if inventory.get("arms") == 2 and model.get("output") == "left-right-joints6-grip.v1" else 7
        if workcell.vector(model.get("maxStep"), channels):
            intelligence["maxStep"] = model["maxStep"]
        bounds = model.get("bounds")
        if (
            isinstance(bounds, (list, tuple))
            and len(bounds) == channels
            and all(workcell.vector(p, 2) for p in bounds)
        ):
            intelligence["bounds"] = bounds
    return dict(
        _fields(version, "id controller fingerprint recipe assetId"),
        inventory=inventory,
        intelligence=intelligence,
        qualification=_fields(version.get("qualification"), "machine layout") or None,
        job=_fields(version.get("job"), "id rev title proof reject finished not_counted"),
    )


def _report(station, facts):
    from . import production

    kit = facts.get("equipment") or {}
    if kit.get("workcell") and kit == station.memory.get("kit"):
        return production.read(station)


def identity(station, facts):
    return _identity(station, facts, _report(station, facts))


def _identity(station, facts, report):
    """Capture the configuration at observation time. Never attach today's model to yesterday's work."""
    from . import production

    result = dict(
        inventory=inventory(station, facts),
        job=requirements(station, facts),
        controller=None,
        intelligence=None,
        fingerprint=None,
        recipe=None,
        qualification=None,
    )
    if report:
        profile = report["profile"]
        result.update(
            controller=profile["revision"],
            fingerprint=report["key"],
            assetId=timing.digest("local-asset-1", facts.get("id"), profile["asset"]),
            recipe=production.recipe(profile),
            qualification=profile.get("qualification"),
            intelligence=profile.get("intelligence"),
        )
    physical = {k: v for k, v in result["inventory"].items() if k not in ("packing", "computerOS", "name")}
    result["id"] = timing.digest("configuration-1", result["job"], physical, result["fingerprint"])
    return public(result)


def capabilities(driver, arms=1):
    """Describe available integrations independently of any permit for the installed unit."""
    readers = {*workcell.SUPPORTED, "fr3", "so101", "piper", "lite6"}
    simulators = {"ur5e", "i2rt", "anvil", "nexarm", "piper", "fr3", "so101", "lite6", "arx", "aloha"}
    profile = "desk" if driver == "nexarm" and arms == 1 else "tray" if driver == "i2rt" and arms == 2 else None
    return dict(recognized=driver in readers | simulators, feedback=driver in readers,
                simulation=driver in simulators, requested=profile, supervisedBench=profile=="desk")


def snapshot(station):
    facts, mem = station.facts, station.memory
    kit = facts.get("equipment") or {}
    report = _report(station, facts)
    config = _identity(station, facts, report)
    cameras = [
        dict(
            view,
            state=station.live.get(view["role"], "unknown"),
            hidden=view["role"] in (mem.get("watch") or {}).get("hidden", ()),
        )
        for view in config["inventory"]["cameras"]
    ]
    observations = measurements()
    phase, state, at, completed = None, "unknown", None, []
    tool, calibrated = None, None
    faults = []
    if kit and kit == mem.get("kit"):
        state = (
            mem.get("arm_status", "offline")
            if 0 <= time.monotonic() - mem.get("arm_at", -100) < 35
            else "offline"
        )
        if kit.get("driver") == "nexarm" and mem.get("tool_reading") and state in ("online", "check"):
            stamp, connection, assignment, pose = mem["tool_reading"]
            age = time.monotonic() - stamp
            if (
                0 <= age < 3
                and assignment == kit["id"]
                and mem.get("motion_connection", connection) == connection
            ):
                tool = dict(_fields(pose, "x y z pitch roll"), unit="native")
                observations["gripper"] = dict(value=pose["claw"], unit="native")
                at = time.time() - age
        if kit.get("workcell"):
            row = read_json(station.home / timing._status(kit))
            result = workcell.evaluate(station, kit, row)
            state = result["state"]
            if state == "trial":
                phase, state, at = row["phase"], "connected", row["at"]
                calibrated = row["calibrated"] if type(row.get("calibrated")) is bool else None
                if calibrated is False:
                    faults.append("calibration")
                try:
                    observations = measurements(**(row.get("measurements") or {}))
                except (TypeError, ValueError, OverflowError):
                    faults.append("invalid telemetry")
                clock = row.get("timing") or {}
                stream = timing.digest(facts["name"], kit["id"], kit["driver"], row["connection"], row["asset"])
                if (
                    isinstance(clock, dict)
                    and clock.get("stream") == stream
                    and isinstance(clock.get("spans"), list)
                ):
                    completed = [
                        dict(id=s["id"], ended=s["end"])
                        for s in clock["spans"][-timing.HISTORY :]
                        if isinstance(s, dict)
                        and s.get("failed") is False
                        and type(s.get("end")) is int
                        and re.fullmatch("[a-f0-9]{64}", str(s.get("id")))
                    ]
        else:
            # Programs that provide only timing can expose completion edges, never invented positions.
            sample = timing.state(station, remember=False)
            if sample:
                completed = [
                    dict(id=span["id"], ended=span["end"])
                    for span in sample["spans"]
                    if span.get("failed") is False and "end" in span
                ]
        if state in ("offline", "fault", "mismatch", "simulation", "sim"):
            faults.append(state)
    if (mem.get("watch") or {}).get("fault"):
        faults.append("camera")
    if mem.get("unreachable"):
        faults.append("office offline")
    if report and report.get("state") == "held":
        faults.append("control held")
    power = mem.get("motor_power") if kit and kit == mem.get("kit") and kit.get("driver") == "nexarm" else None
    return dict(
        schema="fullshift.equipment.v1",
        capabilities=capabilities(kit.get("driver"),kit.get("armCount",1)),
        **({"installation": field_run.diagnosis(station.home)} if (station.home / "installation.json").exists() else {}),
        configuration=config,
        cameras=cameras,
        controller=dict(
            state=state,
            observedAt=round(at * 1000) if at is not None else None,
            phase=phase,
            calibrationReported=calibrated,
            motorPower=power[1] if power and 0 <= time.monotonic() - power[0] < 3 else None,
            execution=report["state"] if report else None,
            cycles=report["cycles"] if report else None,
            cycleLimitSeconds=report["profile"]["limit"] if report else None,
        ),
        position=observations["joints"],
        positionUnit=observations["unit"],
        gripper=observations["gripper"],
        limits=observations["limits"],
        toolPose=tool,
        faults=faults,
        completedActions=completed,
    )
