"""Reconcile office answers, operator entries and metered calls on demand, outside live page polling."""

import os
import re
import time
from bisect import bisect_right
from collections import Counter, defaultdict

from . import activity, api, benchmarks, deployments, equipment, ledger, operations, runs, usage as work_time
from .files import Trouble, read_json

RUN = re.compile(r"[0-9]{8}-[0-9]{6}(-[0-9]+)?").fullmatch
HASH = re.compile("[0-9a-f]{64}").fullmatch
COUNTS = (
    "accepted",
    "assisted",
    "failed",
    "unresolved",
    "interrupted",
    "excluded",
    "calls",
    "errors",
    "pendingCalls",
)
QUANTITIES = (
    "assistanceMinutes",
    "interventions",
    "downtimeMinutes",
    "rework",
    "inferenceMicroUsd",
    "otherMicroUsd",
)


def _evidence(one):
    return {
        (shot["when"], shot["camera"])
        for shot in one["photos"]
        if isinstance(shot.get("sha256"), str) and HASH(shot["sha256"])
    }


def observation_gap(one):
    """The next run carries prior outages too. Only a gap across this attempt invalidates its proof."""
    intervals = one.get("unwatched")
    if not intervals:
        return False
    if not isinstance(intervals, list):
        return True
    start, end = runs.when(one["started"]), runs.when(one.get("ended"))
    for gap in intervals:
        if not isinstance(gap, dict):
            return True
        began, resumed = runs.when(gap.get("from")), runs.when(gap.get("to"))
        if (
            not began
            or not resumed
            or not start
            or not end
            or resumed < began
            or (began < end and resumed > start)
        ):
            return True
    return False


def result(one):
    """Only an acknowledged work receipt can accept a unit. Never take a controller or model's word."""
    sent = one.get("sent") or {}
    if one["state"] == "stopped" or (one.get("timing") or {}).get("source") == "stopped":
        return "interrupted"
    if (
        one["state"] != "finished"
        or not one.get("kept")
        or one.get("refused")
        or not sent.get("to")
        or sent.get("to") != one["setup"].get("to")
        or type(sent.get("number")) is not int
        or sent["number"] < 1
        or sent.get("setup") != one["setup"].get("number")
        or one.get("receipt") != runs.evidence_id(one)
    ):
        return "unresolved"
    answer = runs.answer(one)
    if answer == "not a job":
        return "excluded"
    if answer == "not finished":
        return "failed"
    evidence = _evidence(one)
    if (
        answer == "finished"
        and one["views"]
        and not one.get("unseen")
        and not observation_gap(one)
        and all((when, role) in evidence for when in ("before", "after") for role in one["views"])
    ):
        # The receiver flags assistance but does not transmit the commercial terms for assisted units.
        return "assisted" if one.get("office_helped") is True else "accepted"
    return "unresolved"


def _records(station, facts, job, warnings):
    """Read both sides of archival moves. Skip links, external jobs and practice. Reconcile duplicate receipts."""
    known = {}
    for directory in ("runs", "older"):
        parent = station.home / directory
        if parent.is_symlink():
            raise Trouble("Check the run history folder before exporting.")
        try:
            names = os.listdir(parent)
        except FileNotFoundError:
            continue
        for name in names:
            if not RUN(name):
                continue
            folder = parent / name
            path = folder / "run.json"
            if folder.is_symlink() or path.is_symlink():
                warnings["unreadable"] += 1
                continue
            try:
                one = read_json(path, require_read=True)
            except FileNotFoundError:
                if directory == "runs" and (station.home / "older" / name).is_dir():
                    continue
                warnings["unreadable"] += 1
                continue
            except OSError:
                warnings["unreadable"] += 1
                continue
            if not runs.sound(one, name):
                warnings["unreadable"] += 1
                continue
            if one["kind"] != "work" or one["state"] == "running":
                continue
            context = one.get("production") or {}
            if not isinstance(context, dict) or (context and context.get("scope") != job):
                continue
            if one.get("v2_job") and one["v2_job"] != facts["name"]:
                continue
            if one["job"]["id"] != (facts.get("job") or {}).get("id"):
                continue
            if facts["name"].startswith("FS-") and not one.get("v2_job") and not context:
                continue
            sent = one.get("sent") or {}
            signal = (one.get("timing") or {}).get("id")
            ids = [("run", name)]
            if not isinstance(sent, dict) or not isinstance(one.get("photos"), list):
                warnings["unreadable"] += 1
                continue
            if sent and isinstance(sent.get("to"), str) and sent["to"]:
                ids.append(("receipt", sent["to"], sent["number"]))
            if isinstance(signal, str) and HASH(signal):
                ids.append(("signal", signal))
            duplicates = [known[i] for i in ids if i in known]
            if duplicates:
                # A conflict can join two previously separate identities. Neither gets credit.
                for duplicate in duplicates:
                    if duplicate[1] != one:
                        duplicate[2] = True
                for key in ids[1:]:
                    known.setdefault(key, duplicates[0])
                warnings["duplicates"] += 1
                continue
            row = [folder, one, False]
            for key in ids:
                known[key] = row
    return [row for key, row in known.items() if key[0] == "run"]


def _sum(rows, key):
    if not rows or any(row.get(key) is None for row in rows):
        return None
    return sum(row[key] for row in rows)


def _basis(rows, field):
    if rows and all(r.get(field) in ("actual", "estimated") for r in rows):
        return "actual" if all(r[field] == "actual" for r in rows) else "estimated"


def _rate(value, hours):
    return round(value / hours, 4) if value is not None and hours else None


def metrics(row):
    hours = row.get("scheduledHours")
    row["acceptedPerHour"] = _rate(row["accepted"], hours)
    row["interventionsPerHour"] = _rate(row.get("interventions"), hours)
    row["inferencePerHourUsd"] = (
        _rate(row["inferenceMicroUsd"] / 1e6, hours) if row.get("inferenceMicroUsd") is not None else None
    )
    total = _sum([{"amount": row.get(k)} for k in ("inferenceMicroUsd", "otherMicroUsd")], "amount")
    row["totalMicroUsd"] = total
    row["costBasis"] = _basis([{"basis": row.get(k)} for k in ("inferenceBasis", "otherBasis")], "basis")
    row["costPerAcceptedUsd"] = (
        round(total / 1e6 / row["accepted"], 6) if total is not None and row["accepted"] else None
    )
    return row


def combine(shifts):
    """Weight by full scheduled time, including downtime and zero-output shifts."""
    hours = sum(s["scheduledHours"] for s in shifts)
    row = dict(
        shifts=len(shifts),
        scheduledHours=hours or None,
        activeMs=_sum(shifts, "activeMs") if shifts and all("activeMs" in s for s in shifts) else None,
        inferenceBasis=_basis(shifts, "inferenceBasis"),
        otherBasis=_basis(shifts, "otherBasis"),
    )
    row.update({key: sum(s[key] for s in shifts) for key in COUNTS})
    row.update({key: _sum(shifts, key) for key in QUANTITIES})
    return metrics(row)


def _shift(window, attempts, calls, events):
    configs = {a["configuration"] for a in attempts}
    configs.update(window.get("observed", []))
    counts = Counter(a["outcome"] for a in attempts)
    counts.update(
        calls=len(calls),
        errors=sum(c["status"] == "error" for c in calls),
        pendingCalls=sum(c["status"] == "pending" for c in calls),
    )
    row = {key: None for key in (*QUANTITIES, "inferenceBasis", "otherBasis")}
    row.update({k: v for k, v in window.items() if k != "observed"})
    activity.apply(row, events)
    row.update({key: counts[key] for key in COUNTS})
    row.update(
        configuration=next(iter(configs)) if len(configs) == 1 else None,
        mixed=len(configs) > 1,
        scheduledHours=(row["end"] - row["start"]) / 3600000,
        meteredMicroUsd=_sum(calls, "microUsd"),
        meteredBasis=_basis(calls, "basis"),
    )
    row["inferenceSource"] = "operator" if row.get("inferenceMicroUsd") is not None else "meter"
    if row["inferenceSource"] == "meter":
        row.update(inferenceMicroUsd=row["meteredMicroUsd"], inferenceBasis=row["meteredBasis"])
    return metrics(row)


def collect(station):
    facts = station.facts
    if not facts.get("job"):
        raise Trouble("Choose a job first.")
    job, warnings = ledger.scope(facts), Counter()
    with ledger.database(station.home) as db:
        sessions = sorted(ledger.versions(db, job, "monitor").values(), key=lambda s: s["start"], reverse=True)
        changes = ledger.entries(db, job, "shift")
        active = {s["id"]: s for s in changes}
        windows = sorted((dict(s) for s in active.values() if not s.get("void")), key=lambda s: s["start"])
        calls = list(ledger.versions(db, job, "inference").values())
        rights = operations.rights(db, facts)
        targets = ledger.entries(db, job, "targets")
        goals = {r["id"]: r for r in targets}
        history = ledger.entries(db, job, "activity")
        events = sorted({e["id"]: e for e in history}.values(), key=lambda e: e["end"], reverse=True)
    activity_index = activity.distribute(events, windows)
    starts = [s["start"] for s in windows]

    def window(at):
        i = bisect_right(starts, at) - 1
        if i >= 0 and at < windows[i]["end"]:
            return windows[i]

    rows, usage, configs = defaultdict(list), defaultdict(list), {}
    by_signal = {}
    # A session is evidence of which controller was observed at its start, not of hours worked.
    for session in sessions:
        version = equipment.public(session.get("configuration"))
        session["configuration"] = version and version["id"]
        if version:
            configs[version["id"]] = version
        period = window(session["start"])
        if period and period["kind"] == session["kind"]:
            session["shift"] = period["id"]
            if version:
                period.setdefault("observed", []).append(version["id"])
        else:
            session["shift"] = None
    evidence, attempts = {}, []
    for folder, one, duplicate in _records(station, facts, job, warnings):
        context = one.get("production") or {}
        config = equipment.public(context.get("configuration"))
        if context.get("incomplete") or context.get("configuration") and not config:
            warnings["incomplete"] += 1
        if config:
            configs[config["id"]] = config
        # The office's stationCount also assigns an attempt to the shift in which it began.
        at = round(runs.moment(one["started"]) * 1000)
        period = window(at)
        kind = context.get("kind")
        if kind not in ("test", "production"):
            kind = "unknown"
        if period and kind == "test" and period["kind"] != "test":
            period = None
        if period:
            kind = period["kind"]
        timing = one.get("timing") or {}
        signal = timing.get("id")
        source = timing.get("source")
        setup = one["setup"].get("number")
        intervals = one.get("unwatched")
        gaps = (
            [
                dict(to=g["to"], **{"from": g["from"]})
                for g in intervals
                if isinstance(g, dict)
                and all(isinstance(g.get(k), str) and runs.when(g[k]) for k in ("from", "to"))
            ]
            if isinstance(intervals, list)
            else []
        )
        item = dict(
            run=one["run"],
            started=one["started"],
            ended=one.get("ended"),
            kind=kind,
            outcome="unresolved" if duplicate else result(one),
            answer=runs.answer(one),
            officeHelped=one.get("office_helped") if type(one.get("office_helped")) is bool else None,
            setup=setup if type(setup) is int else None,
            configuration=config and config["id"],
            shift=period and period["id"],
            timing=source if source in ("camera", "robot", "stopped") else None,
            signal=signal if isinstance(signal, str) and HASH(signal) else None,
            photos=len(one["photos"]),
            expires=one.get("v2_until") if type(one.get("v2_until")) is int else None,
            gaps=gaps,
            observationGap=observation_gap(one),
            calls=0,
            errors=0,
            pendingCalls=0,
            meteredMicroUsd=None,
            meteredBasis=None,
        )
        if one.get("kept") and not one.get("receipt"):
            warnings["noReceipt"] += 1
        if not duplicate and item["signal"] and config and config.get("fingerprint"):
            by_signal[(item["signal"], config["fingerprint"])] = item
        attempts.append(item)
        rows[item["shift"]].append(item)
        if not duplicate:
            evidence[item["run"]] = (folder, one)
    linked = defaultdict(list)
    for call in calls:
        period = window(call["started"])
        match = by_signal.get((call["signal"], call["configuration"]))
        if match and match["kind"] == "test" and period and period["kind"] == "production":
            period = None
        call["shift"] = period and period["id"]
        call["run"] = match["run"] if match else None
        if call["status"] == "withheld":
            continue
        usage[call["shift"]].append(call)
        if match:
            linked[match["run"]].append(call)
    for item in attempts:
        samples = linked[item["run"]]
        item.update(
            calls=len(samples),
            errors=sum(c["status"] == "error" for c in samples),
            pendingCalls=sum(c["status"] == "pending" for c in samples),
            meteredMicroUsd=_sum(samples, "microUsd"),
            meteredBasis=_basis(samples, "basis"),
        )
    now = int(time.time() * 1000)
    grouped, shifts = defaultdict(list), []
    for s in windows:
        row = _shift(s, rows[s["id"]], usage[s["id"]], activity_index[s["id"]])
        if any(
            c["configuration"] != configs.get(row["configuration"], {}).get("fingerprint")
            for c in usage[s["id"]]
        ):
            row.update(mixed=True, configuration=None)
        row["complete"] = s["end"] <= now
        row["upcoming"] = s["start"] > now
        work_time.summarize(row, rows[s["id"]], activity_index[s["id"]], usage[s["id"]])
        if row["upcoming"]:
            row.update(acceptedPerHour=None, interventionsPerHour=None, inferencePerHourUsd=None)
        if row["configuration"] and row["complete"]:
            grouped[(row["configuration"], row["kind"])].append(row)
        shifts.append(row)
    groups = []
    for (key, kind), data in grouped.items():
        config = configs[key]
        requirement = benchmarks.revision(config["job"])
        group = dict(
            configuration=key,
            kind=kind,
            conditions=benchmarks.conditions(config),
            requirements=requirement,
            **combine(data),
        )
        group["targets"] = benchmarks.evaluate(group, goals.get(requirement, {}))
        groups.append(group)
    totals = {
        kind: combine([s for s in shifts if s["complete"] and s["kind"] == kind])
        for kind in ("production", "test")
    }
    if station.facts.get("job") != facts["job"] or ledger.scope(station.facts) != job:
        raise Trouble("The job changed while reading Records. Refresh and try again.")
    current = equipment.snapshot(station)
    requirement = benchmarks.revision(current["configuration"]["job"])
    try:
        registry = deployments.summary(station)
    except (OSError, Trouble, ValueError):
        # A damaged approval file blocks model use, not access to the customer's history.
        registry = dict(versions={}, history=[], selected=None, generation=None, previous=None)
        warnings["approvals"] += 1
    report = dict(
        schema="fullshift.production.v1",
        stationJob=facts["name"] if re.fullmatch("FS-[A-F0-9]{12}", facts["name"]) else job,
        generated=now,
        scope=job,
        current=current,
        example=facts.get("example") is True,
        targetRevisions=targets,
        targets=goals.get(requirement, dict(id=requirement, revision=0)),
        deployments=registry,
        rights=rights,
        totals=totals,
        configurations=configs,
        shifts=shifts[::-1],
        monitoring=sessions,
        comparison=groups,
        unassigned=len(rows[None]),
        unassignedCalls=len(usage[None]),
        warnings=dict(warnings),
        warning=station.memory.get("record_warning"),
        attempts=sorted(attempts, key=lambda a: runs.moment(a["started"]), reverse=True),
        usage=calls,
        activity=events,
        activityRevisions=history,
        revisions=changes,
    )
    return report, evidence


@api.offer("records.read")
def read(station, body):
    """Only the requested history page, never pictures or the local authorization documents."""
    offset = body.get("offset", 0)
    if type(offset) is not int or offset < 0:
        raise Trouble("Choose a valid records page.")
    report, _ = collect(station)
    if "scope" in body and body["scope"] != report["scope"]:
        raise Trouble("This job changed. Reopen Records.")
    report.pop("revisions")
    report.pop("usage")
    report.pop("activityRevisions")
    report.pop("targetRevisions")
    view = body.get("shift")
    kind = body.get("kind")
    if kind not in (None, "test", "production", "unassigned") or kind and view:
        raise Trouble("Choose one shift or a group.")
    if view and (not isinstance(view, str) or view not in {s["id"] for s in report["shifts"]}):
        raise Trouble("Choose a shift from this job.")
    attempts = [
        a
        for a in report["attempts"]
        if (not view or a["shift"] == view)
        and (not kind or kind == "unassigned" and not a["shift"] or a["kind"] == kind and a["shift"])
    ]
    report.update(attempts=attempts[offset : offset + 40], attemptCount=len(attempts), offset=offset)
    return report


@api.offer("records.shiftReceipt")
def shift_receipt(station, body):
    ledger.current(station, body)
    key = body.get("shift")
    if not isinstance(key, str) or not key:
        raise Trouble("Select one shift.")
    report, _ = collect(station)
    if body["scope"] != report["scope"]:
        raise Trouble("The job changed. Refresh Records.")
    receipt = next(work_time.receipts(report, key, home=station.home), None)
    if receipt is None:
        raise Trouble("Choose a shift in this job.")
    return {"receipt": receipt}
