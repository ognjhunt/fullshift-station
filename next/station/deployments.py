"""Supervised changes between qualified configurations on one installation.

Only trusted controller-side code registers a measured profile and its external
approvals. The authenticated page may select an existing version while idle.
Selection never installs code, changes the office's permit or starts a shift.
"""

import re
import time

from . import api, ledger, production, qualification as setup, timing, workcell
from .files import Trouble, inside, lock, read_json, write_json

FILE = "approved-policies.json"


def _index(folder):
    path = folder / FILE
    if path.is_symlink():
        raise Trouble("Check the approved configuration file.")
    try:
        data = read_json(path, require_read=True)
    except FileNotFoundError:
        return dict(format=1, versions={}, selected=None, generation=0, history=[])
    if (
        not isinstance(data, dict)
        or data.get("format") != 1
        or not isinstance(data.get("versions"), dict)
        or not isinstance(data.get("history"), list)
        or type(data.get("generation")) is not int
        or data["generation"] < 0
        or "selected" not in data
        or data["selected"] is not None
        and (not isinstance(data["selected"], str) or data["selected"] not in data["versions"])
        or not all(
            isinstance(event, dict)
            and isinstance(event.get("key"), str)
            and event.get("action") in ("approved", "selected", "rollback", "revoked")
            and type(event.get("at")) is int
            for event in data["history"]
        )
        or not all(_well_formed(key, entry) for key, entry in data["versions"].items())
    ):
        raise Trouble("The approved configurations cannot be read. Have the installer check them.")
    return data


def _well_formed(key, entry):
    if not isinstance(entry, dict) or not re.fullmatch("[0-9a-f]{64}", key):
        return False
    qualification = entry.get("qualification")
    return (
        all(
            isinstance(entry.get(k), str) and re.fullmatch("[0-9a-f]{64}", entry[k])
            for k in ("binding", "scope", "recipe")
        )
        and isinstance(qualification, dict)
        and all(
            isinstance(qualification.get(k), str) and re.fullmatch("[0-9a-f]{64}", qualification[k])
            for k in ("machine", "layout")
        )
        and all(
            workcell.label(entry.get(k))
            for k in ("asset", "hardware", "provider", "controller", "sdk", "physical", "commercial", "sharing")
        )
        and all(
            isinstance(entry.get(k), str) and re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,159}", entry[k])
            for k in ("model", "version")
        )
        and type(entry.get("until")) is int
        and type(entry.get("revoked", False)) is bool
    )


def _change(folder, data, action, key, by):
    if not isinstance(by, str) or not 1 <= len(by.strip()) <= 80 or not by.isprintable():
        raise Trouble("Enter the name of the person making the change.")
    data["history"].append(dict(action=action, key=key, by=by.strip(), at=int(time.time() * 1000)))
    write_json(folder / FILE, data, private=True)


def binding(facts, folder):
    """A different job, replaced camera, new view reference or changed equipment needs fresh approval."""
    kit = facts.get("equipment") or {}
    cameras = {
        k: v.get("rev", 1) for k, v in facts["parts"].items() if k.startswith("camera:") and not v.get("gone")
    }
    try:
        layout = setup.view_pack(kit, read_json(folder / setup.VIEWS) or {})
    except (ValueError, TypeError, AttributeError):
        return None
    job = facts.get("job") or {}
    if not isinstance(job.get("id"), str):
        return None
    path = inside(folder / "jobs", job["id"] + ".json")
    definition = read_json(path)
    if (
        not isinstance(definition, dict)
        or definition.get("id") != job["id"]
        or definition.get("rev") != job.get("rev")
    ):
        return None
    return timing.digest(
        ledger.scope(facts),
        facts["name"],
        job,
        definition,
        cameras,
        layout,
        {k: v for k, v in kit.items() if k not in ("packing", "computerOS", "unattended")},
    )


def register(station, profile, *, physical, commercial, sharing, until, by):
    """Register one already-qualified installation, never a claim from a provider or the page.

    The three references belong to the exact configuration fingerprint. They
    identify off-device records of a physical trial, commercial permission and
    the site's permission to send the listed observations for inference.
    """
    with lock(station.home):
        facts = station.facts
        kit = facts.get("equipment") or {}
        policy = profile.get("intelligence") or {}
        qualification = profile.get("qualification") or {}
        key = production.fingerprint(profile)
        if (
            not (facts.get("job") or {}).get("id")
            or not kit.get("workcell")
            or not policy
            or not profile.get("installation")
            or profile["installation"] != binding(facts, station.home)
            or not set(kit["views"]) <= set(station.views(facts))
            or set(qualification) != {"layout", "machine"}
            or qualification["layout"]
            != timing.digest("views-1", setup.view_pack(kit, read_json(station.home / setup.VIEWS) or {}))
            or profile.get("job") != facts["name"]
            or profile.get("hardware") != kit["id"]
            or profile.get("driver") != kit["driver"]
            or profile.get("plan") != kit["workcell"]
            or not workcell.label(profile.get("asset"))
            or not all(re.fullmatch("[a-f0-9]{64}", str(qualification.get(k))) for k in ("layout", "machine"))
            or not all(workcell.label(ref) for ref in (physical, commercial, sharing))
            or type(until) is not int
            or until <= time.time()
        ):
            raise Trouble("Use this job's measured setup and current physical, commercial and data approvals.")
        data = _index(station.home)
        if key in data["versions"] and _valid(data["versions"][key], facts, station.home):
            raise Trouble("This version already has a current approval.")
        if data["selected"] == key:
            data.update(selected=None, generation=data["generation"] + 1)
        data["versions"][key] = dict(
            scope=ledger.scope(facts),
            binding=profile["installation"],
            asset=profile["asset"],
            hardware=profile["hardware"],
            recipe=production.recipe(profile),
            qualification=qualification,
            provider=policy["provider"],
            model=policy["model"],
            version=policy["version"],
            controller=policy["controller"],
            sdk=policy["sdk"],
            physical=physical,
            commercial=commercial,
            sharing=sharing,
            until=until,
        )
        if not _well_formed(key, data["versions"][key]):
            raise Trouble("Check the model identity and approval references.")
        _change(station.home, data, "approved", key, by)
        return key


def revoke(station, key, *, by):
    """Withdrawing any required approval disables this selection until deliberately reauthorized."""
    with lock(station.home):
        data = _index(station.home)
        entry = data["versions"].get(key)
        if not entry or entry.get("scope") != ledger.scope(station.facts):
            raise Trouble("That version belongs to another job.")
        entry["revoked"] = True
        if data["selected"] == key:
            data["selected"] = None
            data["generation"] += 1
        _change(station.home, data, "revoked", key, by)


def _valid(entry, facts, folder):
    return bool(
        entry
        and not entry.get("revoked")
        and entry.get("binding")
        and entry["binding"] == binding(facts, folder)
        and entry.get("scope") == ledger.scope(facts)
        and type(entry.get("until")) is int
        and time.time() < entry["until"]
        and all(workcell.label(entry.get(k)) for k in ("physical", "commercial", "sharing"))
    )


def selected(folder):
    """Trusted bootstrap uses this key to select from its own in-code list of installed programs."""
    data = _index(folder)
    entry = data["versions"].get(data["selected"])
    if not _valid(entry, read_json(folder / "station.json", require_read=True), folder):
        raise Trouble("No current approved model is selected for this installation.")
    return data["selected"], data["generation"]


def _compatible(entry, current):
    return not current or all(entry[k] == current[k] for k in ("asset", "hardware", "qualification"))


def summary(station):
    data = _index(station.home)
    facts = station.facts
    current = data["versions"].get(data["selected"])
    if current and current.get("binding") != binding(facts, station.home):
        current = None
    versions = {}
    for key, value in data["versions"].items():
        if value["scope"] != ledger.scope(facts):
            continue
        versions[key] = {
            k: value[k]
            for k in ("provider", "model", "version", "controller", "sdk", "hardware", "recipe", "until")
        }
        approved = _valid(value, facts, station.home)
        versions[key].update(
            eligible=approved and _compatible(value, current),
            approved=approved,
            revoked=bool(value.get("revoked")),
        )
    history = [
        {k: event[k] for k in ("key", "action", "at")} for event in data["history"] if event["key"] in versions
    ]
    previous = next(
        (
            event["key"]
            for event in reversed(history)
            if event["action"] in ("selected", "rollback")
            and event["key"] != data["selected"]
            and versions[event["key"]]["eligible"]
        ),
        None,
    )
    return dict(
        versions=versions,
        history=history,
        generation=data["generation"],
        previous=previous,
        selected=data["selected"] if data["selected"] in versions else None,
    )


@api.offer("records.select")
def select(station, body):
    """Choose from installed, approved versions. No custom endpoints, commands, keys or approval flags."""
    if set(body) != {"scope", "op", "key", "generation", "by"} or body.get("op") not in ("select", "rollback"):
        raise Trouble("Choose an approved configuration.")
    with production.LOCK, lock(station.home):
        facts = ledger.current(station, body)
        data = _index(station.home)
        info = summary(station)
        key = body["key"]
        if (
            type(body["generation"]) is not int
            or body["generation"] != data["generation"]
            or not isinstance(key, str)
            or key == data["selected"]
            or not info["versions"].get(key, {}).get("eligible")
            or body["op"] == "rollback"
            and key != info["previous"]
        ):
            raise Trouble("The selection or its approvals changed. Refresh Records.")
        mem = station.memory
        report = read_json(station.home / production.REPORT) or {}
        if (
            mem.get("production")
            or mem.get("shift_end", 0) > time.time()
            or (mem.get("local_shift") or {}).get("start")
            or mem.get("unreachable")
            or report.get("attempt")
            or report.get("state") == "running"
            or not _valid(data["versions"][key], facts, station.home)
        ):
            raise Trouble("Wait for the shift to end and check that the controller is idle.")
        data.update(selected=key, generation=data["generation"] + 1)
        _change(station.home, data, "rollback" if body["op"] == "rollback" else "selected", key, body["by"])
        mem.pop("execution", None)
    return {"key": key}
