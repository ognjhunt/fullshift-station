"""Report camera health only to the paired receiver that requests shift monitoring."""
import time

from . import archive, fullshift, runs, hardware
from .api import every, offer
from .files import Trouble, lock, read_json, write_json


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


@offer("shift.local")
def local_shift(station, body):
    """A local gesture can request a window. It never supplies a motion permit."""
    from . import production
    mem = station.memory
    there = fullshift.link(station)
    current = mem.get("local_shift") or {}
    if not there or not there.get("shifts") or current.get("link") != there["id"]:
        raise Trouble("Check the Station connection.")
    if body.get("op") == "end":
        if not current.get("start") or current["start"] != body.get("start"):
            raise Trouble("Check the current shift.")
        production.cancel(station, "Run permission removed.")
        fields = {"op":"end", "start":current["start"]}
    else:
        if (body.get("op") != "start" or body.get("confirm") is not True or
            current.get("start") or not current.get("ready") or current.get("cycle") != body.get("cycle") or
            mem.get("unreachable") or mem.get("shift_end",0) > time.time()):
            raise Trouble("Check the current setup before starting.")
        fields = {"op":"start","cycle":current["cycle"],"setup":current["setup"]}
        test = setup_test(station, there)
        if current.get("guard"):
            if not test or not test.get("key") or body.get("guard") is not True:
                raise Trouble("Check the guard and show the team how to stop the robot first.")
            fields["guard"] = True
        if test and test.get("key"):
            fields["check"] = test["key"]
    try:
        code, reply = fullshift.ask("POST","/local-shift",there["key"],fields,timeout=6)
    except fullshift.Away:
        raise Trouble("Connection lost. Check the current shift before trying again.") from None
    if code != 200 or not reply.get("ok") or fullshift.link(station) != there:
        raise Trouble("Shift change not confirmed. Check Station and the office.")
    check_in(station)
    return reply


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



def _correct(station, there, entry, folder):
    """A number names a job only within one pairing. Confirm its evidence after taking the lock."""
    path = folder / "run.json"
    with lock(station.home):
        if folder.parent.is_symlink() or folder.is_symlink() or path.is_symlink() or fullshift.link(station) != there:
            return
        # A disappeared or unreadable file may be moving to the archive.
        # Leave the cursor in place and look it up again on the next heartbeat.
        one = read_json(path, require_read=True)
        if not runs.sound(one, folder.name) or one["kind"] != "work" or one["state"] != "finished":
            return
        sent = one.get("sent") or {}
        if (not one.get("kept") or one.get("refused") or sent.get("to") != there["id"]
                or sent.get("number") != entry["number"] or one.get("v2_job") and one["v2_job"] != there.get("job")):
            return
        if not fullshift.same_evidence(one, entry):
            return
        changes = fullshift.decision(one, entry)
        if any(one.get(k) != value for k, value in changes.items()):
            one.update(changes)
            write_json(path, one)
            if folder.parent.name == "runs":
                runs.news(station, folder.name)


def apply_answers(station, there, changes):
    """Apply later corrections to this station's acknowledged work only. Do not replay photo uploads."""
    if not isinstance(changes, list) or not changes or fullshift.link(station) != there:
        return
    position = station.facts.get("decisions") or {}
    last = position.get("sequence", 0) if position.get("to") == there["id"] else 0
    active, archived = None, None
    for entry in changes:
        if not isinstance(entry, dict) or type(entry.get("sequence")) is not int:
            break
        if entry["sequence"] <= last:
            continue
        number = entry.get("number")
        if (type(number) is int and entry.get("answer") in runs.ANSWERS[:4] and isinstance(entry.get("because"), str)
                and isinstance(entry.get("kept"), list) and all(isinstance(h, str) for h in entry["kept"])):
            if active is None:
                active = {one["sent"]["number"]: one["run"] for one in runs.work(station)
                          if one.get("kept") and (one.get("sent") or {}).get("to") == there["id"]}
            if number in active:
                _correct(station, there, entry, station.home / "runs" / active[number])
            else:
                if archived is None:
                    # Keep just this reply's candidate names. Recheck each file
                    # and its exact evidence under the lock, in correction order.
                    wanted = {e["number"] for e in changes if isinstance(e, dict) and type(e.get("number")) is int}
                    archived = {}
                    for name, row in archive.catalog(station).items():
                        if row.to == there["id"] and type(row.number) is int and row.number in wanted:
                            archived.setdefault(row.number, []).append(name)
                for name in archived.get(number, ()):
                    _correct(station, there, entry, station.home / "older" / name)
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
    if mem.get("inspection"):
        marker = ("inspection", mem.get("inspection", {}).get("recipe"))
    if mem.get("local_shift"):
        marker = (marker, bool(mem.get("production")), bool((mem.get("watch") or {}).get("hidden")))
    from . import production
    stop = production.stopped(station)
    if stop:
        marker = (marker, stop["at"])
    now = time.monotonic()
    previous, due = mem.setdefault("heartbeat", (None, now + 9))
    if marker == previous and now < due:
        return
    mem["heartbeat"] = (marker, now + (3 if mem.get("local_shift") or mem.get("inspection") else 10))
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
              **fullshift.progress(station, there)}
    local = station.memory.get("local_shift") or {}
    if local.get("start") and local.get("link") == there["id"]:
        s = station.memory.get("production") or {}
        status["control"] = {"start":local["start"],"running":bool(s and watching and time.monotonic()-s.get("seen",0)<1.8)}
        if station.memory.get("lost_control"):
            status["control"]["lost"] = station.memory["lost_control"]
    report = hardware.report(station)
    from . import production
    if report:
        executor = production.report(station)
        if executor:
            report["executor"] = executor
        if report.get("problem") or (executor and executor["state"] == "held"):
            production.cancel(station, "Station found a mismatch. Check the controller. Fullshift has been notified on check-in.")
            mem = station.memory
            mem.pop("execution", None)
        status["hardware"] = report
        stop = production.stopped(station)
        if stop and time.monotonic() > station.memory.get("old_office", 0):
            report["stop"] = stop
    try:
        code, reply = fullshift.ask("POST", "/live", there["key"], status, timeout=5)
        if code == 400 and report and report.pop("stop", None):
            # An Office that does not know this word yet refuses all of it. It must hear the rest, and is tried again in ten minutes.
            code, reply = fullshift.ask("POST", "/live", there["key"], status, timeout=5)
            station.memory["old_office"] = time.monotonic() + 600 if code == 200 else 0
    except fullshift.Away:
        if station.memory.get("production"):
            production.cancel(station, "Office connection lost. Check the robot locally.")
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
    mem = station.memory
    if status.get("control",{}).get("lost")==mem.get("lost_control"):
        mem.pop("lost_control",None)
    from . import qualification
    qualification.assign(station, there, reply)
    access=reply.get("localShift")
    if isinstance(access,dict) and type(access.get("cycle")) is int and type(access.get("start")) is int:
        mem["local_shift"]=dict(access,link=there["id"])
    else:
        mem.pop("local_shift",None)
    production.receive(station, there, reply)
    from . import operations
    try:
        operations.observe(station, there, reply)
        mem.pop("record_warning", None)
    except (OSError, Trouble, ValueError, TypeError, KeyError):
        # Accounting must never prevent an office correction or reset calibration.
        mem["record_warning"] = "Station could not save monitoring times. Check the record and disk."
    apply_answers(station, there, reply.get("changes"))
    if number and reply.get("renew") is True and fullshift.setup(station)["sent"] == sent:
        fullshift._remember(station, {**sent, "ready": False, "because": "The setup changed. Take fresh examples for Fullshift."})
