#!/usr/bin/env python3
"""The shift check for this station. No AI in it.

Is there anything for the agent to do right now?  The exit code says:

    0    nothing to do
    10   something to do        (the one line printed says what; --json says it for programs)
    2    THE CHECK ITSELF FAILED. It could not tell whether there is anything to do.
         This is never "quiet". Anything other than 0 or 10 means the same.

    python3 shiftcheck.py [--config shift.json] [--now 2026-12-21T08:01:00] [--json]

What it reads: the folder names in the cell's runs/ folder; run.json and the newest file time of each run
that started at or after "since" and has no answer; `./fullshift checked`; the times of the saved
station looks; `cellctl program` (a read).  It writes nothing, starts nothing and moves nothing.
Runs that started before "since" are only counted by name. Nothing inside them is opened.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATION = HERE.parent
NOTHING, WORK, FAILED = 0, 10, 2
RUNNING = {"running", "starting", "started", "busy", "in progress", "in_progress"}


class Failed(Exception):
    pass


def days_text(days):
    names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    days = sorted(days)
    return f"{names[days[0]]} to {names[days[-1]]}" if days == list(range(days[0], days[-1] + 1)) and len(days) > 1 else ", ".join(names[d] for d in days)


def minutes(hhmm):
    hour, minute = hhmm.split(":")
    return int(hour) * 60 + int(minute)


def path_of(cfg, key):
    path = Path(cfg[key]).expanduser()
    return path if path.is_absolute() else (STATION / path).resolve()


def norm(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")


def last_line(text):
    lines = [l.strip() for l in str(text).strip().splitlines() if l.strip()]
    return lines[-1][:200] if lines else "no output"


def tool(args, what, timeout=60):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout, cwd=str(STATION))
    except (OSError, subprocess.TimeoutExpired) as problem:
        raise Failed(f"{what} could not be run ({problem})")


def answers():
    """Run names that already have an answer as work or rehearsal, and how many work answers wait for a person."""
    done = tool([sys.executable, str(STATION / "fullshift"), "checked"], "./fullshift checked")
    if done.returncode != 0:
        raise Failed(f"./fullshift checked failed (exit {done.returncode}): {last_line(done.stderr or done.stdout)}")
    answered, waiting = [], 0
    for line in done.stdout.splitlines():
        if not line.strip() or line.strip() == "Nothing checked yet.":
            continue
        part = [p.strip() for p in line.split("  |  ")]
        if len(part) != 5:
            raise Failed(f"./fullshift checked printed a line this check cannot read: {line[:100]!r}")
        if part[1] in ("work", "rehearsal"):        # a "test" is a bad case cut from a run, not the run's answer
            answered.append(norm(part[0]))
            waiting += part[1] == "work" and part[3].startswith("cannot tell")
    return answered, waiting


def has_answer(run, answered):
    key = norm(run)
    return any(one == key or one.startswith(key + "-") for one in answered)


def run_folders(cfg):
    folder = path_of(cfg, "runs")
    try:
        with os.scandir(folder) as entries:
            names = sorted(e.name for e in entries if e.is_dir() and not e.name.startswith("."))
    except OSError as problem:
        raise Failed(f"cannot list the cell's runs folder {folder} ({problem})")
    odd = [n for n in names if not re.match(r"\d{8}-\d{6}-", n)]
    if odd:
        raise Failed(f"the runs folder has a folder not named by a start time: {odd[0]!r}. The kit may name runs differently now")
    return folder, names


def newest(folder):
    latest = os.path.getmtime(folder)
    for root, _, files in os.walk(folder):
        for name in files:
            try:
                latest = max(latest, os.path.getmtime(os.path.join(root, name)))
            except OSError:
                pass
    return latest


def judge(folder, name, cfg, clock):
    """("work" | "wait", why) for a run that has no answer."""
    run = folder / name
    quiet = clock - newest(run)
    stall, settle = cfg.get("stall_seconds", 300), cfg.get("settle_seconds", 15)
    try:
        info = json.loads((run / "run.json").read_text(encoding="utf-8"))
        if not isinstance(info, dict):
            raise ValueError("not an object")
    except FileNotFoundError:
        info = None
    except (OSError, ValueError):
        info = {"unreadable": True}
    if info is None or (not info.get("ended") and str(info.get("state", "")).lower() in RUNNING):
        if quiet < stall:
            return "wait", "still running"
        return "work", f"stopped part-way: nothing new written for {int(quiet // 60)} minutes and it never finished"
    if info.get("unreadable"):
        return ("wait", "run.json is being written") if quiet < settle else ("work", "finished, but run.json cannot be read")
    if quiet < settle:
        return "wait", "just finished, its last pictures are still being saved"
    return "work", f"finished, result {info.get('result') or info.get('state') or 'not given'}"


def cross_check(cfg, names, folder):
    """The controller's own last cycle must be a folder in runs/, or this check is looking in the wrong place."""
    done = tool([sys.executable, str(path_of(cfg, "cellctl")), "program"], "cellctl program", timeout=30)
    if done.returncode != 0:
        said = (done.stderr or done.stdout).strip()
        if "no answer from the cell controller" in said:
            return "the cell controller did not answer, so its last cycle was not cross-checked"
        raise Failed(f"cellctl program failed (exit {done.returncode}): {last_line(said)}")
    try:
        last = json.loads(done.stdout).get("run")
    except (ValueError, AttributeError):
        raise Failed("cellctl program printed something that is not JSON")
    for _ in range(3):                      # the kit may name the folder a moment after the controller names the run
        if not last or last in names:
            return None
        time.sleep(2)
        names = run_folders(cfg)[1]
    raise Failed(f"the controller says its last cycle was {last}, but the runs folder has no such folder. The check may be looking in the wrong place")


def look_saved_since(start, now):
    """Has a station look been saved between the start of the shift and now?"""
    for path in (STATION / "records").glob("station-*/station.json"):
        try:
            when = datetime.fromisoformat(json.loads(path.read_text(encoding="utf-8"))["recorded_utc"]).astimezone().replace(tzinfo=None)
        except (OSError, ValueError, KeyError) as problem:
            raise Failed(f"cannot read the time of the saved look {path.parent.name} ({problem})")
        if start <= when <= now:
            return True
    return False


def decide(cfg, now, clock):
    shift = cfg["shift"]
    minute = now.hour * 60 + now.minute
    first, last = minutes(shift["start"]), minutes(shift["end"])
    if now.weekday() not in shift["days"] or not first <= minute < last + int(shift.get("grace_minutes", 0)):
        return {"result": "nothing", "line": f"nothing to do: outside shift hours ({now:%a %H:%M}; the shift is {shift['start']} to "
                f"{shift['end']}, {days_text(shift['days'])}, with {shift.get('grace_minutes', 0)} minutes' grace for a cycle still running at the end)"}
    answered, waiting_for_person = answers()
    folder, names = run_folders(cfg)
    older = [n for n in names if n[:15] < cfg["since"]]
    mine = [n for n in names if n[:15] >= cfg["since"]]
    note = cross_check(cfg, names, folder)
    work, wait, done = [], [], 0
    for name in mine:
        if has_answer(name, answered):
            done += 1
            continue
        verdict, why = judge(folder, name, cfg, clock)
        (work if verdict == "work" else wait).append({"run": name, "why": why})
    setup_due = minute < last and not look_saved_since(now.replace(hour=first // 60, minute=first % 60, second=0, microsecond=0), now)
    facts = [f"{done} attempt(s) since {cfg['since']} all have an answer"] if not work else []
    if wait:
        facts.append(f"{len(wait)} still running or settling ({', '.join(w['run'] for w in wait)})")
    if older:
        facts.append(f"{len(older)} older cycle(s) left alone, names only, because the operator has not said to check them")
    if waiting_for_person:
        facts.append(f"{waiting_for_person} answer(s) waiting for a person")
    if note:
        facts.append(note)
    out = {"result": "work" if (work or setup_due) else "nothing", "setup_due": setup_due, "attempts": work, "waiting": wait,
           "answered": done, "older_left_alone": len(older), "answers_waiting_for_a_person": waiting_for_person, "note": note}
    if out["result"] == "work":
        parts = []
        if setup_due:
            parts.append(f"the start-of-shift look is due (none saved since {shift['start']})")
        if work:
            parts.append(f"{len(work)} attempt(s) finished or stopped with no answer: " + "; ".join(f"{w['run']} ({w['why']})" for w in work))
        out["line"] = "work to do: " + "; ".join(parts) + (f". Also: {'; '.join(facts)}" if facts else "")
    else:
        out["line"] = ("nothing to do: " + "; ".join(facts or ["no finished attempt without an answer"]) + "; "
                       + ("the start-of-shift look is saved" if minute < last else "the shift is over, only finishing up"))
    return out


def main():
    ask = argparse.ArgumentParser()
    ask.add_argument("--config", default=str(HERE / "shift.json"))
    ask.add_argument("--now", help="pretend it is this local time (for trying the check, not for the schedule)")
    ask.add_argument("--json", action="store_true")
    args = ask.parse_args()
    try:
        try:
            cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
        except (OSError, ValueError) as problem:
            raise Failed(f"cannot read the settings {args.config} ({problem})")
        now = datetime.fromisoformat(args.now) if args.now else datetime.now()
        out = decide(cfg, now, now.timestamp() if args.now else time.time())
        code = WORK if out["result"] == "work" else NOTHING
    except Failed as problem:
        out, code = {"result": "failed", "line": f"THE CHECK FAILED: {problem}"}, FAILED
    except Exception as problem:            # anything unexpected is a failure too, never a quiet answer
        out, code = {"result": "failed", "line": f"THE CHECK FAILED: unexpected {type(problem).__name__}: {problem}"}, FAILED
    print(json.dumps(out) if args.json else out["line"])
    return code


if __name__ == "__main__":
    sys.exit(main())
