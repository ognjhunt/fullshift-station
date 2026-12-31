"""Per-station work time and minimal receipts for human reconciliation in Office.

The charge decision belongs to Office after acceptance. A clocked attempt can
span one or two arms. It must never be multiplied by the number of actuators.
"""

import re
from collections import defaultdict

from . import runs, field
from .files import Trouble

VERSION = "fullshift.station-shift.v1"


def union(intervals):
    merged = []
    for start, end in sorted(intervals):
        if start >= end:
            raise Trouble("Check the start and end times.")
        if merged and merged[-1][1] >= start:
            merged[-1][1] = max(end, merged[-1][1])
        else:
            merged.append([start, end])
    return merged


def elapsed(work, stops):
    """Union overlapping attempts, remove all simultaneous downtime once."""
    stopped = union(stops)
    active, i = 0, 0
    for start, end in union(work):
        active += end - start
        while i < len(stopped) and stopped[i][1] <= start:
            i += 1
        k = i
        while k < len(stopped) and stopped[k][0] < end:
            a, b = stopped[k]
            active -= min(b, end) - max(a, start)
            k += 1
    return active


def measure(shift, attempts, events):
    start, end = shift["start"], shift["end"]
    stops = union(
        (max(start, e["start"]), min(end, e["end"])) for e in events
        if e["type"] == "downtime" and e["start"] < end and e["end"] > start
    )
    if shift["downtimeMinutes"] is None or abs(
        shift["downtimeMinutes"] * 60000 - sum(b-a for a, b in stops)
    ) >= 1:
        raise Trouble("Confirm downtime, including zero, and reconcile the exact stop times.")
    signals, units, work, data = set(), set(), [], []
    for a in attempts:
        began = round(runs.moment(a["started"]) * 1000)
        finished = round(runs.moment(a.get("ended")) * 1000)
        signal = a.get("signal")
        result = a["outcome"]
        if not start <= began < finished <= end:
            raise Trouble("Reconcile attempts outside the shift deadline.")
        if a["run"] in units or a["observationGap"] or result == "unresolved":
            raise Trouble("Resolve missing or conflicting evidence before exporting this shift.")
        units.add(a["run"])
        if result not in ("excluded", "interrupted"):
            if (
                result not in ("accepted", "assisted", "failed")
                or a["timing"] != "robot"
                or not isinstance(signal, str)
                or not re.fullmatch("[0-9a-f]{64}", signal)
                or signal in signals
            ):
                raise Trouble("Each attempt needs unique robot start and finish evidence.")
            signals.add(signal)
            work.append((began, finished))
        data.append(dict(id=a["run"], start=began, end=finished, result=result, signal=signal, gap=False))
    active = elapsed(work, stops)
    if work and not active:
        raise Trouble("All measured work overlaps downtime. Reconcile stops.")
    return active, stops, sorted(data, key=lambda a: (a["start"], a["id"]))


def checked(shift, attempts, events, calls):
    if shift["kind"] != "production" or not shift["complete"]:
        raise Trouble("Choose a completed production shift.")
    if shift["mixed"] or not shift.get("configuration"):
        raise Trouble("Confirm one measured configuration throughout the shift.")
    if any(a.get("configuration") != shift["configuration"] for a in attempts):
        raise Trouble("Check the attempt configuration.")
    if any(c["status"] != "withheld" and (c["status"] == "pending" or not c.get("run")) for c in calls):
        raise Trouble("Reconcile pending or unassigned requests.")
    if shift["assistanceMinutes"] is None or (shift["assisted"] and shift["assistanceMinutes"] <= 0):
        raise Trouble("Confirm staff minutes for this shift, including zero.")
    return measure(shift, attempts, events)


def summarize(shift, attempts, events, calls):
    shift["activeMs"] = None
    if shift["complete"]:
        try:
            shift["activeMs"] = checked(shift, attempts, events, calls)[0]
        except Trouble as issue:
            shift["meterIssue"] = str(issue)


def receipts(report, selected=None):
    """Only timing, identifiers and independent dispositions. No photos or private notes."""
    if report["example"] or report.get("warning") or report["warnings"].get("unreadable"):
        if selected is not None:
            raise Trouble("Only reconciled, non-example records can be exported to Office.")
        return
    attempts, events, calls = defaultdict(list), defaultdict(list), defaultdict(list)
    for a in report["attempts"]:
        attempts[a["shift"]].append(a)
    for e in report["activity"]:
        for shift in e.get("shifts", []):
            events[shift].append(e)
    for c in report["usage"]:
        calls[c["shift"]].append(c)
    for s in report["shifts"]:
        key = s["id"]
        if selected is not None and key != selected:
            continue
        try:
            _, stops, rows = checked(s, attempts[key], events[key], calls[key])
        except Trouble:
            if selected is not None:
                raise
            continue
        yield dict(
            version=VERSION, installationVersion=field.VERSION, id=key, job=report["stationJob"], configuration=s["configuration"],
            kind="production", complete=True, start=s["start"], end=s["end"],
            assistanceMinutes=s["assistanceMinutes"], observedDowntimeMinutes=s["downtimeMinutes"],
            downtime=stops, attempts=rows, unresolvedCalls=0,
        )
