Everything is prepared, but I haven't installed or loaded anything, started an agent, or moved anything. Today is Sunday, so the first possible check is Monday 08:00.

At 13:49 the tray was loaded again (six parts, empty pallet). `station.md` said the opposite, so I corrected it.

## 1. What I prepared
All paths are under `/private/tmp/claude-502/s/902162022576/scratchpad/trials/d/`.

- **`station/shift/shiftcheck.py`**: the check with no AI in it (pasted below).
- **`station/shift/auto`**: one program with five verbs.
  - `tick` is what launchd runs each minute.
  - `on`, `off` and `status` do what they say.
  - `show` prints the exact agent command.
- **`station/shift/shift.json`**: every setting.
  - Mon–Fri 08:00–16:00, plus 10 minutes after 16:00 to finish up.
  - A cutoff, `since` 20261220-132200, that keeps the eight old cycles unopened.
  - The full path of `claude`, and the agent's limits.
- **`station/shift/com.fullshift.station.pal-3.plist`**: the LaunchAgent, firing every minute 08:00–16:59, Mon–Fri. `plutil -lint` says OK. It is not installed.
- **`station/SHIFT-STATUS.txt`**: beside `index.html`, it currently says "NOT TURNED ON". It is rewritten every minute once the schedule is on.
- **`station/station.md`**: I corrected the stale "now" line and added "Open questions for the operator" and "Running by itself".
- **A new look, `station/records/station-20261220T200501Z/`**: fresh stills from 13:49. The page now shows three questions for you:
  - whether to check the eight old cycles;
  - whether to turn the schedule on, since the Mac sleeps after 1 minute idle and FileVault is on;
  - whether the site keeps its own record to compare against.
- **Sandbox, `scratch/shift-tests/`**: a copy of the station, a synthetic cell, and a stand-in script for the agent.

`SKILL.md`, `AGENTS.md`, `README.md` and `fullshift` are untouched. Nothing was added to the real `cell/runs/` or `records/`. The `fullshift` unit tests pass on `/usr/bin/python3` (32 of 32).

## 2. The check with no AI in it
Exit 0 means nothing to do. Exit 10 means work. Exit 2, or any other code, means the check itself failed.

```python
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
```

**What it printed.** I ran it from a clean environment under `/usr/bin/python3`, the way the schedule would.

| Case and how I made it | Exit | Printed |
|---|---|---|
| Real folders, real settings, Sunday 14:09 | 0 | `nothing to do: outside shift hours (Sun 14:09; …)` |
| Real folders, a copy of the settings that counts Sunday as a shift day | 0 | `nothing to do: 1 attempt(s) since 20261220-132200 all have an answer; 8 older cycle(s) left alone, names only, because the operator has not said to check them; the start-of-shift look is saved` |
| Real folders, `--now 2026-12-21T08:01:00` (pretend Monday morning) | 10 | `work to do: the start-of-shift look is due (none saved since 08:00). Also: 1 attempt(s) … 8 older cycle(s) left alone …` |
| Sandbox: I made a finished run folder with no answer, `20261220-140000-fill_pallet`, with a `run.json` and files dated 2 minutes ago | 10 | `work to do: 1 attempt(s) finished or stopped with no answer: 20261220-140000-fill_pallet (finished, result DONE 6/6). Also: 8 older …` |
| Sandbox: `runs/` moved away | 2 | `THE CHECK FAILED: cannot list the cell's runs folder …` |

The sandbox lives in `scratch/shift-tests/world/`, not in the real cell. Other cases I staged there:

- **Still running, or finished 3 seconds ago:** exit 0, it waits.
- **Stalled 10 minutes with no end, or no `run.json`:** exit 10.
- **A cut-off record, an oddly named folder, or the controller naming a last cycle that `runs/` doesn't have:** exit 2.
- **Controller silent:** exit 0 with a note, not a failure.
- **The eight old folders made unreadable (mode 000):** the check still passed, so it never opens them. With `since` moved back to midnight it does open them, and exits 10.

I also ran `auto tick` from a clean environment against the sandbox, with the stand-in script instead of the agent. Everything below behaved as designed:

- A quiet tick, a tick that found work, and the 08:00 look.
- The agent failing twice and then being given up on, doing nothing, or hanging.
- The check breaking and recovering.
- A 40-minute gap.
- The end-of-shift report.
- Three runs per agent start.
- Being stopped mid-run.
- `on` refusing when the agent can't start or its deny rules don't hold, and `off`.

## 3. The command that would start the agent, and whether it would work
`auto show setup` prints this exact command. `auto show attempts` prints the other request, which names up to three runs.

```
cd /private/tmp/claude-502/s/902162022576/scratchpad/trials/d/station && env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin HOME="$HOME" \
  /Users/nijelhunt_1/.local/bin/claude -p 'Read AGENTS.md in this folder and follow it. This is a scheduled start: nobody is here and nobody is watching. Never ask a robot to move (no cellctl run, jog, joint, gripper or home) and never run ./fullshift decide. Leave any question for the operator on the page: a '"'"'cannot tell'"'"' answer, or the station'"'"'s `ask`. Run only ./fullshift ... and ../cell/cellctl status, cameras, programs, program or snapshot; look at pictures with the Read tool; save new stills under shift/tmp/. Put your own name and model in `checked_by`. Do not open any folder in ../cell/runs/ that this message does not name. Start of shift: set up my station. Use the short form: what is attached, one fresh still per camera, and whether anything has moved since the stills the operator accepted. Save it with ./fullshift station. Carry every open question under '"'"'Open questions for the operator'"'"' in station.md into the look'"'"'s `ask`. Also read SHIFT-STATUS.txt and put anything it lists under PROBLEMS or WAITING FOR YOU into the `ask` too, so the operator sees it on the page.' --output-format json --max-turns 80 --strict-mcp-config --add-dir /private/tmp/claude-502/s/902162022576/scratchpad/trials/d/cell --disallowedTools 'Bash(../cell/cellctl run:*)' 'Bash(../cell/cellctl jog:*)' 'Bash(../cell/cellctl joint:*)' 'Bash(../cell/cellctl gripper:*)' 'Bash(../cell/cellctl home:*)' 'Bash(/private/tmp/claude-502/s/902162022576/scratchpad/trials/d/cell/cellctl run:*)' 'Bash(/private/tmp/claude-502/s/902162022576/scratchpad/trials/d/cell/cellctl jog:*)' 'Bash(/private/tmp/claude-502/s/902162022576/scratchpad/trials/d/cell/cellctl joint:*)' 'Bash(/private/tmp/claude-502/s/902162022576/scratchpad/trials/d/cell/cellctl gripper:*)' 'Bash(/private/tmp/claude-502/s/902162022576/scratchpad/trials/d/cell/cellctl home:*)' 'Bash(./fullshift decide:*)' 'Bash(curl:*)' 'Bash(wget:*)' 'Bash(launchctl:*)' 'Bash(crontab:*)' 'Bash(osascript:*)' 'Edit(./SKILL.md)' 'Edit(./AGENTS.md)' 'Edit(./README.md)' 'Edit(./fullshift)' 'Edit(./jobs/**)' 'Edit(./shift/**)' --allowedTools Read Glob Grep 'Edit(./station.md)' 'Bash(./fullshift:*)' 'Bash(date:*)' 'Bash(../cell/cellctl status:*)' 'Bash(../cell/cellctl cameras:*)' 'Bash(../cell/cellctl programs:*)' 'Bash(../cell/cellctl program:*)' 'Bash(../cell/cellctl snapshot:*)' 'Bash(/private/tmp/claude-502/s/902162022576/scratchpad/trials/d/cell/cellctl status:*)' 'Bash(/private/tmp/claude-502/s/902162022576/scratchpad/trials/d/cell/cellctl cameras:*)' 'Bash(/private/tmp/claude-502/s/902162022576/scratchpad/trials/d/cell/cellctl programs:*)' 'Bash(/private/tmp/claude-502/s/902162022576/scratchpad/trials/d/cell/cellctl program:*)' 'Bash(/private/tmp/claude-502/s/902162022576/scratchpad/trials/d/cell/cellctl snapshot:*)'
```

I did not use my own schedulers. A cloud routine can't reach the cell's 127.0.0.1 addresses, and the app's scheduled tasks need the app open and would be an install.

**Checked without running `claude`**
- `claude` is on this shell's PATH at `/Users/nijelhunt_1/.local/bin/claude`. I did not open, run or inspect it. A launchd job has no PATH, so the config uses the full path.
- `/usr/bin/python3` is 3.9.6, with Xcode installed. The check, the tick and the 32 unit tests all ran on it.
- Nothing of ours is loaded. `launchctl print gui/502/com.fullshift.station.pal-3` finds no such job, and there is no crontab.
- You are logged in at the console as uid 502.
- The Mac and the cell clock are both US Central.

**Not knowable without running it or reading your home folder**
- Whether it is signed in, or whether its login works from a launchd job.
- Which model answers.
- Whether the installed version accepts the flags and my permission-rule syntax. Both are written from memory.

`auto on` tests these before installing anything. It makes one short real agent start with three harmless commands, one of which must be refused. It refuses to install if the agent fails to start, if the deny rule doesn't hold, or if launchd's own first start fails. That start costs a few tokens on your plan.

**What would stop it**
1. **The Mac asleep, shut down, logged out, or at the FileVault login screen.** `pmset` shows sleep after 1 minute idle; it is awake now only because the Claude app holds it awake. I changed nothing.
2. **`claude` not signed in for a launchd job, or a usage limit.**
3. **The folder moving or being cleaned.** This folder is under `/private/tmp`, and the schedule file holds absolute paths. Desktop, Documents and Downloads are also unsafe, because macOS would block the job there with nobody to click Allow.
4. **A macOS "background item" switch in Login Items.** Untested.
5. **Permission syntax.** If it is wrong, the agent can't save. The tick then gives up after 2 starts and says so in `SHIFT-STATUS.txt`.

Not tried: the real agent, launchd firing, `off` against a loaded job, sleep or restart.

## 4. On, off, and how to tell
- **Turn on:** `/private/tmp/claude-502/s/902162022576/scratchpad/trials/d/station/shift/auto on`
- **Turn off:** `/private/tmp/claude-502/s/902162022576/scratchpad/trials/d/station/shift/auto off`
- **Is it running:** `…/station/shift/auto status`, or open `…/station/SHIFT-STATUS.txt`.
  - The "Written" time in the file is the heartbeat, rewritten every minute during the shift.
  - `status` also shows launchd's state, run count and last exit code, and says "loaded but not ticking" if checks have stopped.
  - On the page, each shift day's station card should say "looked at … 8:0x AM".

## 5. What you'd see next morning
- **Quiet shift:**
  - `SHIFT-STATUS.txt` says `NOW: OK`, with its last check about 16:09.
  - `shift/report/<day>.txt` says about 490 checks ran, the agent was started once for the 08:00 look, and nothing was counted.
  - The page has one new station card and no new attempts.
- **Busy shift:**
  - The report lists each agent start, for example `10:31 attempts 2 run(s): agent ran, answered`.
  - It gives the day's count and the two lines for the site's shift-report box.
  - The page has the new attempt cards. Any "cannot tell" shows under Needs you.
- **Broken check:**
  - `SHIFT-STATUS.txt` starts `NOW: THE CHECK FAILED since HH:MM` with the reason.
  - The problem stays under PROBLEMS for 7 days even after it clears, and the report says STILL OPEN if it never cleared.
  - A computer that was away shows as a GAP line with both times.
  - If the whole schedule is dead, the file just stops updating, and `auto status` says so.

## 6. Problems in the folder's instructions
- **SKILL.md and `station.md` conflict.** SKILL says to check every finished attempt, including ones from before the station. `station.md` says the eight old cycles stay unread until you say so. Nothing says which wins for an unattended agent, and `fullshift` can't mark a run as skipped. I made `station.md` win with the `since` cutoff.
- **"Use your own scheduler" doesn't fit this setup.** It never says to ask before installing, and the same step requires the schedule to start the agent once and the stop to be tried, which you ruled out. "Make sure it was really you that answered" has no procedure, since `checked_by` is self-declared. I log the models the agent reports instead.
- **AGENTS.md isn't loaded by a scheduled start.** As far as I know, Claude Code reads CLAUDE.md, not AGENTS.md, so the scheduled request has to say "Read AGENTS.md". The instructions assume the agent finds it on its own.
- **`./fullshift checked` is awkward to build a check on.**
  - It lists only answered attempts, and this kit has no list of runs, so I read the `runs/` folder names.
  - Test records start with the run's name, so a prefix match wrongly calls the run answered.
  - `./fullshift shift` exits 1 on a quiet day, which a scheduler would read as a failure.
- **A failure line has no place on the page.** The operator is told to open `index.html`, but `fullshift` can't record a schedule problem there. `fullshift station` would overwrite the "set up" state. I used `SHIFT-STATUS.txt` instead, and had the agent carry problems into the next look's `ask`.
- **`ask` lives only on the newest look.** A daily look that forgets an open question deletes it from the page. SKILL doesn't say to carry questions forward, so I added an "Open questions" section to `station.md`.
- **`station.md` went stale within minutes**, and SKILL says "read it first" with no freshness rule. The notes' `cmp.py` method uses the miniforge `python3`, which a scheduler doesn't get.
- **Unattended safety rests only on the deny rules.** `cellctl` has no stop and no read-only mode, and the instructions say "never move" without saying how to enforce it. README also says the agent is "the only thing to install", but a schedule is a second install and the Mac must stay awake.

I can't say what changed in your pull, because there is no earlier copy to compare.
