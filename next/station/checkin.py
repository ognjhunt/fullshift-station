"""Report camera health only to the paired receiver that requests shift monitoring."""
import time

from . import fullshift, runs, hardware
from .api import every


def apply_answers(station, there, changes):
    """Apply later corrections to this station's acknowledged work only. Do not replay photo uploads."""
    if not isinstance(changes, list) or not changes:
        return
    position = station.facts.get("decisions") or {}
    last = position.get("sequence", 0) if position.get("to") == there["id"] else 0
    by_number = {one["sent"]["number"]: one for one in runs.work(station)
                 if one.get("kept") and (one.get("sent") or {}).get("to") == there["id"]}
    for entry in changes:
        if not isinstance(entry, dict) or not isinstance(entry.get("sequence"), int):
            break
        if entry["sequence"] <= last:
            continue
        one = by_number.get(entry.get("number"))
        if one and entry.get("answer") in runs.ANSWERS[:4] and isinstance(entry.get("because"), str):
            hashes = {p.get("sha256") for p in one["photos"]}
            if hashes and hashes == set(entry.get("kept") or []):
                runs.edit(station, one["run"], lambda saved: saved.update(answer=entry["answer"], because=entry["because"]))
        last = entry["sequence"]
    if last and fullshift.link(station) == there:
        with station.edit() as facts:
            facts["decisions"] = {"to": there["id"], "sequence": last}


@every(10)
def check_in(station):
    there = fullshift.link(station)
    if not there or not there.get("shifts"):
        return
    watch = station.memory.get("watch") or {}
    watching = bool(runs.watched(station))
    sent = fullshift.setup(station)["sent"] or {}
    number = sent.get("number") if sent.get("ready") else None
    position = station.facts.get("decisions") or {}
    status = {"state": "running" if watching else "idle", "setup": number,
              "cursor": position.get("sequence", 0) if position.get("to") == there["id"] else 0,
              "hidden": watch.get("hidden", []) if watching else [],
              "fault": bool(watch.get("fault")) if watching else False,
              "queued": len(fullshift.unsent(station)), "last": fullshift._number(station, there) - 1}
    report = hardware.report(station)
    if report:
        status["hardware"] = report
    try:
        code, reply = fullshift.ask("POST", "/live", there["key"], status, timeout=5)
    except fullshift.Away:
        # An outage never discards a pending job or extends the authorized shift.
        station.memory["unreachable"] = station.memory.get("unreachable") or time.time()
        return
    if fullshift.link(station) != there:
        return
    station.memory.pop("unreachable", None)
    if code == 401:
        station.memory.pop("shift_end", None)
        try:
            fullshift._disconnected(station)
        except fullshift.Away:
            return
    if code != 200:
        return
    hardware.assign(station, reply.get("hardware"))
    cycle = reply.get("cycle", 0)
    if type(cycle) is int and cycle != station.memory.get("cycle", 0):
        station.memory.update(cycle=cycle, commissioning={})
        station.memory.pop("confirmed", None)
    until = reply.get("until")
    station.memory["shift_end"] = until / 1000 if isinstance(until, (int, float)) and reply.get("monitoring") is True else 0
    apply_answers(station, there, reply.get("changes"))
    if number and reply.get("renew") is True and fullshift.setup(station)["sent"] == sent:
        fullshift._remember(station, {**sent, "ready": False, "because": "The setup changed. Take fresh examples for Fullshift."})
