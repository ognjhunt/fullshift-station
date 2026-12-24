"""Local, persistent camera evidence and review holds. Never talks to hardware or bills anyone."""
import base64
import copy
import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from camera_checks import inspect, instant, label, require, validate

DATABASE = ".camera-watch.sqlite"
FEED = "camera-feed"
BAD = (KeyError, TypeError, ValueError, AttributeError, IndexError, OverflowError, RecursionError)
PHYSICAL = {"collision", "alignment", "replacement", "layout", "equipment"}
EXTRA = {
    "configuration": ["configuration"],
    "connection": ["continuity"], "obstruction": ["visibility"], "alignment": ["calibration"],
    "calibration": ["calibration"], "replacement": ["calibration", "configuration"],
    "equipment": ["inspection", "configuration", "calibration"],
    "collision": ["inspection", "calibration", "configuration"],
    "policy": ["regression", "acceptance"], "layout": ["assessment", "pilot", "calibration"]
}
STEPS = ("inspection", "assessment", "configuration", "calibration", "visibility",
         "continuity", "safety", "regression", "pilot", "test", "quality", "acceptance", "authorize")
ACTIONS = {
    "remote": "Assess remotely", "visit": "Log access request", "access": "Record site access",
    "fixed": "Record repair", "inspection": "Qualified inspection", "assessment": "Site reassessment",
    "configuration": "Verify configuration", "visibility": "Check visibility", "continuity": "Check records",
    "safety": "Record safety checks", "regression": "Validate new policy", "pilot": "New pilot",
    "test": "Controlled test", "quality": "Confirm output quality", "acceptance": "Renew acceptance",
    "failed": "Record failed check",
    "authorize": "Record restart authorization", "reconcile": "Confirm order review",
    "calibration": "Await new calibration measurements"
}


def identity():
    if os.name == "nt":
        return os.getlogin()
    import pwd
    return pwd.getpwuid(os.getuid()).pw_name


def iso(sec):
    return datetime.fromtimestamp(sec, timezone.utc).isoformat()


def read_doc(path, size=256000):
    require(not path.is_symlink() and path.is_file() and path.stat().st_size <= size, "Invalid local file")
    def unique(items):
        result = dict(items)
        require(len(result) == len(items), "Ambiguous duplicate key in diagnostics")
        return result
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique,
                      parse_constant=lambda x: require(False))


def plan(incident):
    extra = {s for cause in incident["causes"] for s in EXTRA[cause]}
    return [s for s in STEPS if s in extra or s in ("safety", "test", "quality", "authorize")]


def outstanding(s):
    return next((r for r in s["holds"] if not r.get("reviewed")), None)


def target(s):
    return (s["incident"] or outstanding(s) or {}).get("id")


def next_action(s):
    i = s["incident"]
    if not i:
        return "reconcile" if outstanding(s) else None
    if not i.get("route"):
        return "visit" if PHYSICAL.intersection(i["causes"]) else "assess"
    if i["route"] == "visit" and not i.get("access"):
        return "access"
    if not i.get("fixed"):
        return "fixed"
    if s["errors"] or s["pending"]:
        return "observe"
    return next((k for k in plan(i) if k not in i["checks"]), "running")


def alert_packet(s):
    """Small local relay handoff. Never include operator names, orders or pictures."""
    i = s["incident"]
    return dict(format="camera-alert-1", active=bool(i), incident=i["id"] if i else None,
                since=iso(i["opened"]) if i else None, severity="urgent" if i else None,
                causes=i["causes"] if i else [], next=next_action(s), state=s["state"],
                as_of=iso(s["last"]) if s.get("last") else None)


def fleet_packet(s, confirmed=None):
    """Only fixed categories, times and a reconciled count, never the journal."""
    incident = s["incident"]
    recent = s["holds"][-1] if s["holds"] else {}
    opened = (incident or recent).get("opened")
    stamp = lambda sec: int(sec * 1000) if sec is not None else None
    count = confirmed[1] if confirmed and incident and confirmed[0] == incident["id"] else None
    return dict(at=stamp(s["clock"]), opened=stamp(opened), observed=stamp(s.get("last")),
                state=s["state"], step=next_action(s) or ("pending" if s["pending"] else "clear"),
                causes=incident["causes"] if incident else [], views=(incident or {}).get("views", []),
                attempt=(incident or {}).get("attempt", 0), confirmed=count)


def log(db, s, at, event, evidence, who="Station"):
    db.execute("INSERT INTO journal(at,incident,event,actor,evidence) VALUES (?,?,?,?,?)",
               (at, s["incident"]["id"] if s["incident"] else None, event, who,
                json.dumps(evidence, allow_nan=False)))


def flag(db, s, at, errors, evidence=None):
    i = s["incident"]
    if not i:
        i = s["incident"] = dict(id=len(s["holds"])+1, opened=at, causes=[], checks={})
        # Everything since the last reliable reading may need review.
        s["holds"].append(dict(id=i["id"], start=min(at, s.get("last_good", s["since"]))))
        log(db, s, at, "urgent", errors)
    added = set(errors) - set(i["causes"])
    if added or i.get("fixed") or errors != s["errors"]:
        log(db, s, at, "fault", dict(errors=errors, evidence=evidence))
    if added or i.get("fixed"):
        if i.get("fixed"):
            i["attempt"] = i.get("attempt", 0) + 1
            log(db, s, at, "recheck_failed", errors)
            i.pop("access", None)
            i.pop("route", None)
        i.update(fixed=None, checks={})
        if set(errors).intersection(PHYSICAL) and i.get("route") == "remote":
            i.pop("route")
    i["causes"] = sorted(set(i["causes"]).union(errors))
    s["errors"] = errors


def observe(db, s, b, sample, at):
    last = s.get("last")
    require(last is None or at > last, "Out-of-order diagnostics")
    if at - (last or s["since"]) > b["max_gap_s"]:
        flag(db, s, (last or s["since"]) + b["max_gap_s"], {"connection":["Monitoring gap"]})
    i = s["incident"]
    repaired = (i or {}).get("fixed")
    memory = copy.deepcopy(s["memory"])
    affected = set()
    errors, warning = inspect(b, sample, memory, repaired or -1, affected)
    s.update(memory=memory, last=at, state=sample["state"], warning=warning,
             pending=[f"{k} / {p}" for k,v in memory.items() for p in v.get("pending", [])])
    if repaired and "calibration" in i["checks"] and any(
            m["verified"] <= repaired for m in memory.values()):
        errors["calibration"] = ["Older calibration returned after verification"]
    if errors:
        flag(db, s, at, errors, sample)
        current = s["incident"]
        current["views"] = sorted(affected.union(current.get("views", [])))
        return
    if s["errors"]:
        log(db, s, at, "signal_restored", sample)
    s["errors"] = {}
    if i and repaired and not s["pending"] and "calibration" in plan(i) and "calibration" not in i["checks"]:
        # A new residual measurement per required camera, tied to this baseline after repair.
        if all(m["verified"] > repaired for m in memory.values()):
            i["checks"]["calibration"] = at
            log(db, s, at, "calibration", sample)
    if i and next_action(s) == "running" and sample["state"] == "running" and at > i["checks"]["authorize"]:
        log(db, s, at, "running_observed", sample)
        s["holds"][-1].update(end=at, opened=i["opened"])
        s["incident"] = None
    if not s["pending"] and not s["incident"]:
        s["last_good"] = at
        s.setdefault("first_good", at)


def record(db, s, b, at, action, note, who, number):
    label(note)
    require(number and number == target(s), "Re-open this incident before recording a decision")
    i = s["incident"]
    if action == "failed":
        require(i and i.get("fixed") and who in b["technicians"] + b["authorizers"],
                "Only a listed reviewer can record a failed verification after repair")
        log(db, s, at, "failed", dict(step=next_action(s), reference=note), who)
        flag(db, s, at, {"equipment": ["Recovery check failed. Review the equipment."]})
        return
    site = action in ("access", "authorize", "safety", "acceptance", "reconcile")
    require(who in b["authorizers" if site else "technicians"], "This OS account cannot record this step")
    step = next_action(s)
    require(action in ACTIONS and action != "calibration" and (
        action == step or (step == "assess" and action in ("visit", "remote"))
        or (step == "fixed" and i["route"] == "remote" and action == "visit")),
        "Waiting for " + str(step))
    if action == "reconcile":
        require(not s["errors"] and not s["pending"], "Await fresh views")
        hold = outstanding(s)
        hold["reviewed"] = at
        log(db, s, at, action, dict(hold=hold["id"], reference=note), who)
        return
    if action in ("remote", "visit"):
        i["route"] = action
    elif action == "access":
        i["access"] = at
    elif action == "fixed":
        i.update(fixed=at, checks={})
        s["pending"] = ["Fresh measurements after repair"]
    else:
        require(not s["errors"] and not s["pending"], "Await fresh views")
        require(s["state"] in ("paused", "testing"), "Need equipment evidence of pause or controlled testing")
        require(action != "authorize" or s["state"] == "paused", "Need a confirmed pause before authorization")
        i["checks"][action] = at
    log(db, s, at, action, dict(reference=note, sample=s.get("last")), who)


def open_watch(root):
    db = root / DATABASE
    if not db.is_file() and ((root / FEED).exists() or db.is_symlink()):
        raise ValueError("Restore the camera database or commission the new station")
    return db.is_file()


@contextmanager
def session(root, create=False):
    path = root / DATABASE
    require(not path.is_symlink() and (create or open_watch(root)), "Set up camera monitoring first")
    if create and not path.exists():
        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600), "wb"):
            pass
    db = sqlite3.connect(path, timeout=8)
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            if create:
                db.execute("CREATE TABLE IF NOT EXISTS watch(id PRIMARY KEY, state)")
                db.execute("CREATE TABLE IF NOT EXISTS baselines(version INTEGER PRIMARY KEY, data, photos)")
                db.execute("CREATE TABLE IF NOT EXISTS journal(at, incident, event, actor, evidence)")
                db.execute("CREATE TABLE IF NOT EXISTS consumed(file PRIMARY KEY)")
            row = db.execute("SELECT state FROM watch WHERE id=1").fetchone()
            s = json.loads(row[0]) if row else {}
            require(create or s, "Missing watch state")
            yield db, s
            payload = json.dumps(s, allow_nan=False)
            if not row or payload != row[0]:
                db.execute("INSERT OR REPLACE INTO watch VALUES (1,?)", (payload,))
    finally:
        db.close()


def enroll(root, path, now, note, replace=False):
    """Pin the approved settings and exact reference images. Never adapt them to drift."""
    label(note)
    b = read_doc(path)
    validate(b)
    actor = identity()
    photos = {}
    total = 0
    for c in b["cameras"].values():
        for v in c["views"].values():
            name = v["reference"]
            image = path.parent / name
            require(image.name == name and not image.is_symlink() and image.is_file()
                    and 0 < image.stat().st_size <= 4000000, "Use a local reference still alongside the baseline")
            total += image.stat().st_size
            require(total <= 32000000, "Reference set exceeds 32 MB")
            raw = image.read_bytes()
            require(raw.startswith((b"\xff\xd8", b"\x89PNG\r\n\x1a\n")), "Use PNG or JPEG references")
            v["sha256"] = hashlib.sha256(raw).hexdigest()
            photos[name] = base64.b64encode(raw).decode("ascii")
    require(not (root / FEED).is_symlink(), "Use a local camera feed directory")
    at = now.timestamp()
    require(actor in b["authorizers"], "An approved site account must enroll the baseline")
    require(replace or (root / DATABASE).exists() or not (root / FEED).exists(),
            "The camera feed already exists. Restore the database or use a new, dedicated folder")
    with session(root, create=not replace) as (db, s):
        require(bool(s) == replace, "Existing baseline is pinned. Use revise after site review")
        if s:
            old = s["baseline"]
            require(actor in old["authorizers"] and b["job"] == old["job"] and b["station"] == old["station"],
                    "Revision requires the original site authority and same station and job")
            require(s["incident"] and not s["incident"].get("fixed"), "Review changes before recording repair")
            require(at >= s["clock"])
            errors = {"configuration": ["Revised baseline pending fresh checks"]}
            if b["setup"]["geometry"] != old["setup"]["geometry"]:
                errors["layout"] = ["New workstation geometry"]
            if any(b["setup"][key] != old["setup"][key] for key in ("robot", "gripper")):
                errors["equipment"] = ["Replacement equipment"]
            if any(b["setup"][key] != old["setup"][key] for key in ("policy", "software")):
                errors["policy"] = ["New software or policy"]
            if b["cameras"] != old["cameras"]:
                errors["replacement"] = ["Approved camera reference revision"]
            flag(db, s, at, errors)
        else:
            s.update(holds=[], errors={}, incident=None)
        s.update(since=at, clock=at, baseline=b, memory={}, pending=["First fresh measurements"], state="unknown")
        s.pop("last", None)
        version = db.execute("INSERT INTO baselines(data, photos) VALUES (?,?)",
                             (json.dumps(b), json.dumps(photos))).lastrowid
        s["revision"] = version
        log(db, s, at, "baseline", dict(version=version, approval=note), actor)
    (root / FEED).mkdir(exist_ok=True, mode=0o700)


def scan(root, job, now, decision=None):
    """Consume every immutable provider sample, including transients between desktop polls."""
    if not open_watch(root):
        require(not decision, "Camera watch unavailable")
        return None
    at = now.timestamp()
    with session(root) as (db, s):
        b = s["baseline"]
        require(b["job"] == job, "This folder belongs to a different camera job")
        if not decision and 0 < s["clock"] - at <= 2:
            return s  # concurrent monitor already processed this interval
        require(at >= s["clock"], "Station clock went backwards. Check clock before continuing")
        s["clock"] = at
        inbox = root / FEED
        samples = []
        if not inbox.is_symlink() and inbox.is_dir():
            for path in inbox.glob("*.json"):
                if db.execute("SELECT 1 FROM consumed WHERE file=?", (path.name,)).fetchone():
                    continue
                try:
                    doc = read_doc(path)
                    stamp = instant(doc["at"])
                    if at < stamp <= datetime.now(timezone.utc).timestamp() and stamp - at < 1:
                        # An exporter may commit a frame after this poll's start.
                        continue
                    require(s["since"] <= stamp <= at)
                    samples.append((stamp, path.name, doc))
                except BAD + (OSError,):
                    # An unknown time must not allow a later approval to clear a prior hold.
                    flag(db, s, at, {"connection":["Invalid or untimeable diagnostic"]}, path.name)
                    samples.append((at, path.name, None))
        for stamp, name, sample in sorted(samples):
            try:
                require(sample is not None)
                observe(db, s, b, sample, stamp)
            except BAD:
                s["state"] = "unknown"
                flag(db, s, at, {"connection":["Invalid, late or mismatched diagnostic"]}, name)
            db.execute("INSERT INTO consumed VALUES (?)", (name,))
        if at - s.get("last", s["since"]) > b["max_gap_s"] or not inbox.is_dir() or inbox.is_symlink():
            s["state"] = "unknown"
            flag(db, s, at, {"connection":["Diagnostics unavailable or stale"]})
        result = copy.deepcopy(s)
        if decision:
            # An invalid UI action must never roll back a newly detected fault.
            try:
                record(db, s, b, at, *decision[:2], identity(), decision[2])
                result = copy.deepcopy(s)
            except ValueError as err:
                result = err
    # Re-read after commit under the same local lock to avoid an older writer overwriting a newer alert.
    from monitor import write
    with session(root) as (_, current):
        write(root / ".camera-alert.json", alert_packet(current))
    if isinstance(result, Exception):
        raise result
    return result


def blocks(s, start, end):
    if "first_good" not in s and end.timestamp() > s["since"]:
        return True
    return any(not r.get("reviewed") and r["start"] < end.timestamp()
               and r.get("end", float("inf")) > start.timestamp() for r in s["holds"])


def unavailable(s):
    return bool(s["incident"] or s["pending"] or s["errors"])


def journal(root, limit=200):
    with session(root) as (db, _):
        return [dict(at=iso(at), incident=i, event=event, actor=actor, evidence=json.loads(doc))
                for at, i, event, actor, doc in db.execute(
                    "SELECT * FROM journal ORDER BY rowid DESC LIMIT ?", (limit,))]


def summary(s, operator):
    """Two display projections. Do not give raw local state to a site view."""
    incident = s["incident"]
    pending = s["pending"]
    step = next_action(s)
    if incident:
        title = "Equipment reports a pause" if s["state"] == "paused" else "Equipment issue under review"
    elif pending:
        title = "Waiting for camera evidence"
    else:
        title = "Camera checks current"
    lines = [title]
    if not incident and s.get("state") == "unknown":
        lines.append("Equipment state unavailable.")
    if incident:
        opened = datetime.fromtimestamp(incident["opened"]).astimezone()
        lines.append(f"Incident #{incident['id']}  ·  {opened:%d %b, %H:%M %Z}")
        if next_action(s) == "running":
            lines.append("Restart authorization recorded. Waiting for the equipment to report running.")
        elif incident.get("fixed"):
            lines.append("Repair recorded. Verification in progress.")
        lines.append("Affected work held for review. Charges depend on the agreement.")
        lines.append("Waiting for the facility to arrange access." if step == "access"
                     else "On-site access recorded." if incident.get("access")
                     else "Operator response recorded." if incident.get("route")
                     else "Operator response required.")
        if operator:
            lines += [item for group in s["errors"].values() for item in group]
            lines.append("Incident involves " + ", ".join(incident["causes"]))
            if step == "access" and s["baseline"]["escort_required"]:
                lines.append("Site escort required. No entry until the facility confirms.")
            if incident.get("fixed"):
                labels = dict(ACTIONS, calibration="Calibration measurements", safety="Safety checks",
                              quality="Output quality", authorize="Restart authorization")
                lines += [("✓ " if k in incident["checks"] else "· ") + labels[k] for k in plan(incident)]
            lines.append("Next  ·  " + {**ACTIONS, "assess":"Choose remote review or request access",
                          "observe":"Await fresh, valid readings", "running":"Await equipment report of resumed work"}[step])
    elif step == "reconcile":
        lines.append(f"Review orders for incident #{target(s)} before sharing the shift.")
    if operator:
        lines.append(f"Baseline {s['revision']}  ·  Equipment reports {s['state']}")
        if s.get("last"):
            lines.append("Last diagnostic  ·  " + datetime.fromtimestamp(s["last"]).astimezone().strftime("%H:%M:%S %Z"))
        for name, m in s["memory"].items():
            if m.get("drift_px") is not None:
                lines.append(f"{name}   ·   last reference offset {m['drift_px']:g} px")
        if pending:
            lines.append("Awaiting " + ", ".join(pending))
        if s.get("warning"):
            lines.append(s["warning"])
    lines.append("Station records evidence only. Equipment controls and charges stay separate.")
    return lines


def main(root, words):
    import argparse
    from time import sleep
    parser = argparse.ArgumentParser(prog="fullshift cameras")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for key in ("enroll", "revise"):
        create = sub.add_parser(key)
        create.add_argument("file", type=Path)
        create.add_argument("approval", help="Reference to the site approval")
    sub.add_parser("events")
    sub.add_parser("account")
    for key in ("check", "watch"):
        reader = sub.add_parser(key)
        reader.add_argument("--site", action="store_true")
    action = sub.add_parser("record")
    action.add_argument("incident", type=int)
    action.add_argument("action", choices=[x for x in ACTIONS if x != "calibration"])
    action.add_argument("evidence")
    opts = parser.parse_args(words)
    if opts.cmd == "account":
        print(identity())
        return
    if opts.cmd in ("enroll", "revise"):
        enroll(root, opts.file, datetime.now(timezone.utc), opts.approval, opts.cmd == "revise")
        print("Baseline pinned. Waiting for measured camera views.")
        return
    if opts.cmd == "events":
        print(json.dumps(journal(root, -1), indent=2))
        return
    with session(root) as (_, s):
        job = s["baseline"]["job"]
    decision = (opts.action, opts.evidence, opts.incident) if opts.cmd == "record" else None
    while True:
        s = scan(root, job, datetime.now(timezone.utc), decision)
        print("\n".join(summary(s, not getattr(opts, "site", False))), flush=True)
        if opts.cmd != "watch":
            if opts.cmd == "check" and unavailable(s):
                raise SystemExit(2)
            return
        sleep(5)
