"""Operator observations are independent of work decisions, commands and the shift clock."""

import re
import time
from bisect import bisect_right
from collections import defaultdict

from . import api, ledger, operations
from .files import Trouble, lock

FIELDS = ("interventions", "assistanceMinutes", "downtimeMinutes", "rework")


@api.part_of_state("recordScope")
def context(station):
    facts = station.facts
    return ledger.scope(facts) if facts.get("job") else None


@api.offer("records.event")
def record(station, body):
    """Save once even after a connection retry. Never infer downtime from a lost view or an idle arm."""
    if set(body) != {"scope", "id", "type", "at", "amount", "note"}:
        raise Trouble("Complete the activity form.")
    kind, at, identity = body["type"], body["at"], body["id"]
    if (
        kind not in ("help", "downtime", "rework", "incident", "maintenance")
        or type(at) is not int
        or not 0 < at <= int(time.time() * 1000)
        or not isinstance(identity, str)
        or not re.fullmatch("[0-9a-f]{32}", identity)
    ):
        raise Trouble("Choose an activity and the time it happened.")
    timed = kind in ("help", "downtime")
    note = operations._text(body["note"])
    amount = operations._optional(body["amount"], "quantity", 7 * 1440 if timed else 10000000, whole=not timed)
    if timed or kind == "rework":
        if not amount or timed and round(amount * 60000) < 1:
            raise Trouble("Enter a positive duration or unit count.")
    elif not note or amount is not None:
        raise Trouble("Describe the issue or maintenance in one line.")
    start = at - round(amount * 60000) if timed else at
    if start <= 0:
        raise Trouble("Check the time and duration.")
    data = dict(type=kind, start=start, end=at, amount=amount, note=note)
    with lock(station.home), ledger.database(station.home, write=True) as db:
        ledger.current(station, body)
        job = body["scope"]
        earlier = ledger.latest(db, job, "activity", identity)
        if earlier and (earlier.get("void") or any(earlier[k] != v for k, v in data.items())):
            raise Trouble("This entry changed. Check the activity log.")
        return earlier or ledger.append(db, job, "activity", identity, data)


@api.offer("records.void")
def void(station, body):
    """A correction keeps the original note and revision, but no longer contributes to totals."""
    if (
        set(body) != {"scope", "id", "revision"}
        or type(body["revision"]) is not int
        or not isinstance(body["id"], str)
    ):
        raise Trouble("Choose an entry in this job's activity log.")
    with lock(station.home), ledger.database(station.home, write=True) as db:
        ledger.current(station, body)
        earlier = ledger.latest(db, body["scope"], "activity", body["id"])
        if not earlier or earlier["revision"] != body["revision"] or earlier.get("void"):
            raise Trouble("This activity changed. Check the log.")
        ledger.append(db, body["scope"], "activity", body["id"], dict(earlier, void=True))
        return {"void": True}


def distribute(events, shifts):
    """Split elapsed time at scheduled boundaries. An intervention counts once, where it began."""
    starts = [s["start"] for s in shifts]
    index = defaultdict(list)
    for item in events:
        start, end = item["start"], item["end"]
        item["shifts"] = []
        if item.get("void"):
            continue
        i = max(0, bisect_right(starts, start) - 1)
        while i < len(shifts) and shifts[i]["start"] < max(end, start + 1):
            shift = shifts[i]
            if start < shift["end"]:
                item["shifts"].append(shift["id"])
                index[shift["id"]].append(item)
            i += 1
    return index


def apply(row, events):
    """Overlapping robot stops count once. Assistance is person-time. Explicit whole-shift totals replace logs."""
    logged, stops = {}, []
    for event in events:
        kind = event["type"]
        start, end = max(event["start"], row["start"]), min(event["end"], row["end"])
        if kind == "downtime":
            stops.append((start, end))
        elif kind == "help":
            logged["interventions"] = logged.get("interventions", 0) + int(event["start"] >= row["start"])
            logged["assistanceMinutes"] = logged.get("assistanceMinutes", 0) + (end - start) / 60000
        elif kind == "rework":
            logged["rework"] = logged.get("rework", 0) + event["amount"]
    last = 0
    for start, end in sorted(stops):
        logged["downtimeMinutes"] = logged.get("downtimeMinutes", 0) + max(0, end - max(start, last)) / 60000
        last = max(last, end)
    row["logged"] = logged
    row["reported"] = {field: row[field] for field in FIELDS if row.get(field) is not None}
    for field, amount in logged.items():
        if field not in row["reported"]:
            row[field] = amount
