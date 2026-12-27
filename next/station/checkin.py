"""Report camera health only to the paired receiver that requests shift monitoring."""
import time

from . import fullshift, runs, hardware
from .api import every, offer
from .files import Trouble


def setup_test(station, there):
    entry = station.memory.get("setup_test")
    if entry and there and entry[0] == there["id"]:
        return entry[1]


def remember_test(station, there, result):
    station.memory.pop("setup_test", None)
    if not isinstance(result, dict) or result.get("state") not in ("ready", "testing", "checking", "failed", "passed"):
        return
    if not isinstance(result.get("text"), str) or len(result["text"]) > 600:
        return
    test = {"state": result["state"], "text": result["text"]}
    key = result.get("key")
    if isinstance(key, str) and len(key) <= 64 and result["state"] in ("ready", "failed"):
        test["key"] = key
    station.memory["setup_test"] = (there["id"], test)


@offer("setup.startTest")
def start_test(station, body):
    """Request an unpaid observation window. Only the office can authorize it."""
    there = fullshift.link(station)
    test = setup_test(station, there)
    key = test and test.get("key")
    if (not key or key != body.get("key") or not there.get("shifts") or
            station.memory.get("unreachable") or station.memory.get("shift_end", 0) > time.time()):
        raise Trouble("Wait for a current setup check in Fullshift.")
    try:
        code, reply = fullshift.ask("POST", "/setup-test", there["key"], {"check": key}, timeout=8)
    except fullshift.Away:
        raise Trouble("Check the connection. Wait for the current test status before retrying.") from None
    if code != 200 or reply.get("ok") is not True or fullshift.link(station) != there:
        raise Trouble("Fullshift could not start this test. Check the current setup and try again.")
    station.memory.pop("setup_test", None)
    check_in(station)
    return {"ok": True}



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


@every(1)
def report_changes(station):
    """Keep ordinary heartbeats at ten seconds. Send a change of calibration state promptly."""
    mem = station.memory
    approval = (mem.get("kit") or {}).get("unattended")
    run = mem.get("auto_check") or {}
    marker = (approval, mem.get("cycle", 0), run.get("state"), run.get("native")) if approval else None
    now = time.monotonic()
    previous, due = mem.setdefault("heartbeat", (None, now + 9))
    if marker == previous and now < due:
        return
    mem["heartbeat"] = (marker, now + 10)
    check_in(station)


def check_in(station):
    there = fullshift.link(station)
    if not there or not there.get("shifts"):
        return
    watch = station.memory.get("watch") or {}
    watching = bool(runs.watched(station))
    # The browser's watch lease can linger after the office timer expires.
    # A completed test needs a final idle heartbeat with the drained upload count.
    test = setup_test(station, there)
    if test and test["state"] in ("testing", "checking") and station.memory.get("shift_end", 0) <= time.time():
        watching = False
    sent = fullshift.setup(station)["sent"] or {}
    number = sent.get("number") if sent.get("ready") else None
    position = station.facts.get("decisions") or {}
    status = {"state": "running" if watching else "idle", "setup": number,
              "cursor": position.get("sequence", 0) if position.get("to") == there["id"] else 0,
              "hidden": watch.get("hidden", []) if watching else [],
              "fault": bool(watch.get("fault")) if watching else False,
              "queued": len(fullshift.unsent(station)), "last": fullshift._number(station, there) - 1}
    report = hardware.report(station)
    from . import production
    if report:
        executor = production.report(station)
        if executor:
            report["executor"] = executor
        status["hardware"] = report
    try:
        code, reply = fullshift.ask("POST", "/live", there["key"], status, timeout=5)
    except fullshift.Away:
        station.memory.pop("execution", None)
        # An outage never discards a pending job or extends the authorized shift.
        station.memory["unreachable"] = station.memory.get("unreachable") or time.time()
        station.memory.pop("calibration_allowed", None)
        return
    if fullshift.link(station) != there:
        station.memory.pop("calibration_allowed", None)
        return
    station.memory.pop("unreachable", None)
    if code != 200:
        station.memory.pop("execution", None)
        station.memory.pop("calibration_allowed", None)
        if code == 401:
            station.memory.pop("shift_end", None)
            try:
                fullshift._disconnected(station)
            except fullshift.Away:
                pass
        return
    station.memory["send_timing"] = there["id"] if reply.get("jobTiming") is True else None
    remember_test(station, there, reply.get("setupTest"))
    hardware.receive(station, reply)
    production.receive(station, there, reply)
    apply_answers(station, there, reply.get("changes"))
    if number and reply.get("renew") is True and fullshift.setup(station)["sent"] == sent:
        fullshift._remember(station, {**sent, "ready": False, "because": "The setup changed. Take fresh examples for Fullshift."})
