"""The rounds the watch makes: every hour of the shift, before it, at its end, and the ones only a person can make.

Nobody who builds these robots asks for a new calibration every hour, and this does not make one. It asks a cheaper question
often: has anything moved, gone quiet or changed? The answer is passed, failed or could not check, and it is written down
each time. How often follows from one thing: when a check fails, everything made since the last good one has to be looked at
again. At 50 units an hour, an hourly round means 50 units to look at. One round a shift means 400.
"""
import json
import re
from datetime import date, timedelta
from pathlib import Path

import common
import incidents
import layouts
import setups as made_of
import work
from common import clock, moment, spoken, stamp, words

READY = 45                  # minutes before the shift that its first round begins, unless the site says otherwise
AFTER = 5                   # minutes after the shift before its sheet is written, for units that end late
PASSED, FAILED, UNCHECKED = "passed", "failed", "could not check"

# What only a person can do, how often in days (0: every shift), and what to do. A robot maker's own list comes first where it asks more.
BY_HAND = {
    "tool check": (0, "Stop the cell the usual way. Look at the pads, cups and fingers for wear, and pull at them by hand: nothing may be loose."),
    "first unit watched": (0, "Stay and watch the first unit of the shift from start to end."),
    "lenses": (7, "With the cell stopped the usual way, wipe every camera lens with a dry lens cloth."),
    "sample": (7, "Judge ten units yourself that the agent has already judged, picked at random. Write down where you differ."),
    "site review": (7, "Fifteen minutes with the site: the stops that came back, whether last week's fixes held, what to order."),
    "bolts and cables": (30, "Camera mounts, tool, base and cables, by the robot maker's own list."),
    "test call": (30, "Send everybody on the list a test alert. Whoever does not answer cannot be counted on."),
}
# Retain voluntary reports and old records without scheduling a demonstration.
REPORTABLE = (*BY_HAND, "stop button")


# ------------------------------------------------------------------------------------------------ what the site said about itself

def wrong(key, value):
    """What is wrong with one of the site's settings, in words, or None."""
    whole = lambda number: isinstance(number, int) and not isinstance(number, bool) and 0 <= number <= 1_000_000
    if value is None:
        return None
    if key in ("hours", "breaks", "visits"):
        try:
            common.hours(value)
        except ValueError as problem:
            return str(problem)
    if key in ("notice_min", "travel_min", "units_needed", "ready_min") and not whole(value):
        return f"{key} is a whole number, 0 or more."
    if key in ("escort", "help_recorded", "standing") and not isinstance(value, bool):
        return f"{key} is true or false."
    if key == "closed" and not (isinstance(value, list) and all(re.fullmatch(r"\d{4}-\d\d-\d\d", str(day)) for day in value)):
        return 'closed is a list of days such as ["2026-12-25"].'
    if key == "settled_by" and not (isinstance(value, list) and all(way in layouts.INSTEAD for way in value)):
        return f"settled_by is a list with any of: {', '.join(layouts.INSTEAD)}."
    if key == "stop_by" and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(value)):
        return "stop_by is a time such as 17:00."
    if key == "language" and value not in ("en", "es"):
        return "language is en or es."
    if key in ("robot", "line", "emergency") and not isinstance(value, (str, dict)):
        return f"{key} is written in words."
    return None


def site_of(root, memory):
    """The site's settings, with whatever cannot be used left out: (settings, [problems]). It never raises.

    A slip in one line of this file must not end the watch at 3 AM. What was right before is kept in its place, and with no
    hours at all every hour is a shift: too much watching is a smaller mistake than none.
    """
    kept, problems = memory.get("site") or {}, []
    try:
        new = common.read(Path(root) / "watch" / "site.json", {}) or {}
        if not isinstance(new, dict):
            raise ValueError("site.json is not one { } with settings")
    except (ValueError, OSError) as problem:
        return dict(kept), [f"The site's settings cannot be read, so the last good ones count: {words(problem, 160)}"]
    out = {}
    for key, value in new.items():
        says = wrong(key, value)
        if says:
            problems.append(f"site.json, {key}: {says}" + (" What was there before still counts." if key in kept else " It is left out until then."))
            value = kept.get(key)
        if value is not None:
            out[key] = value
    memory["site"] = out
    return dict(out), problems


# ------------------------------------------------------------------------------------------------ which shift is it

def shift_at(site, now):
    """{"start","end","state"}: "on" during the shift, "before" shortly before it, "off" otherwise. No hours means always on."""
    site = site or {}
    hours, ready = site.get("hours") or "always", timedelta(minutes=site.get("ready_min", READY))
    for state, at in (("on", now), ("before", common.opens(hours, now))):
        found = common.stretch(hours, at) if at else None
        if found and not closed(site, found[0]) and (state == "on" or found[0] - now <= ready):
            return {"start": found[0], "end": found[1], "state": state}
    return {"start": None, "end": None, "state": "off"}


def closed(site, start):
    return str(start.astimezone().date()) in [str(one) for one in site.get("closed") or []]


def next_shift(site, now):
    """When the next shift begins, or None when it is always on or nothing opens within eight days."""
    hours = (site or {}).get("hours") or "always"
    if common.hours(hours) == common.hours("always") and shift_at(site, now)["state"] == "on":
        return None
    at = now
    for _ in range(9):
        found = common.stretch(hours, at)
        at = common.opens(hours, found[1] if found else at)
        if not at:
            return None
        if common.stretch(hours, at)[0] == at and not closed(site or {}, at):
            return at
    return None


def shift_time(site, first, last):
    """Seconds between two moments that were inside a shift."""
    total, at = 0.0, first
    for _ in range(400):
        shift = shift_at(site, at)
        if shift["state"] != "on":
            at = next_shift(site, at)
            if at is None or at >= last:
                break
            continue
        total += (min(shift["end"], last) - at).total_seconds()
        at = shift["end"]
        if at >= last:
            break
    return total


def planned(root, site, start, end):
    """Breaks and stops that were agreed beforehand: [(from, until)]. One written down afterwards does not count as planned."""
    out, at = [], start
    breaks = (site or {}).get("breaks")
    while breaks and at and at < end:
        at = common.opens(breaks, at)
        found = common.stretch(breaks, at) if at and at < end else None
        if not found:
            break
        out.append(found)
        at = found[1]
    for one in common.lines(Path(root) / "watch" / "planned.jsonl"):
        said, first, last = (common.dated(one.get(key)) for key in ("at", "from", "until"))
        if said and first and last and said <= first + timedelta(minutes=5):
            out.append((first, last))
    return [(max(a, start), min(b, end)) for a, b in out if a < end and b > start]


def plan_stop(root, now, first, last, why, by):
    if not now - timedelta(minutes=5) <= first < last <= now + timedelta(days=14):
        raise ValueError("A planned stop starts now or later, ends after it starts, and is within two weeks.")
    if last - first > timedelta(hours=24):
        raise ValueError('One planned stop lasts a day at most. For days without work, write them in the site\'s "closed" days instead.')
    common.append(Path(root) / "watch" / "planned.jsonl", {"at": stamp(now), "from": stamp(first), "until": stamp(last), "why": words(why), "by": words(by, 60)})


# ------------------------------------------------------------------------------------------------ the rounds

def item(name, answer, says, part=None):
    return {"item": name, "part": part, "answer": answer, "says": words(says)}


def look_round(seen, now, cameras, robot_there):
    """What can be told without a person: each camera, the robot, the setup, this computer. `seen` is the watch's own memory."""
    out = []
    for one in cameras:
        looks = [look for look in seen["looks"].get(one["id"], []) if (now - moment(look["at"])).total_seconds() < 600]
        last = looks[-1] if looks else None
        if not last:
            out.append(item("picture", UNCHECKED, "No look at it in the last ten minutes.", one["id"]))
            continue
        bad = [kind for kind in last["on"] if kind != "camera_moved"]
        sure = "camera_frozen" in last["off"]                # it was new, and not an old one that is still lying there
        answer = FAILED if bad else PASSED if sure else UNCHECKED
        out.append(item("picture", answer, "Fresh and clear." if answer == PASSED else last["says"], one["id"]))
        if "camera_moved" in last["on"]:
            out.append(item("place", FAILED, last["says"], one["id"]))
        elif "camera_moved" in last["off"]:
            shift = f" ({last['shift'] * 100:.2f}% of the picture's width)" if last.get("shift") is not None else ""
            out.append(item("place", PASSED, "Where it was approved" + shift + ".", one["id"]))
        else:
            out.append(item("place", UNCHECKED, last["says"] or "It has no approved view to compare with.", one["id"]))
    robot = seen["robot"]
    if not robot_there:
        out.append(item("robot", UNCHECKED, "Nothing here reads the robot."))
    elif not robot.get("fresh"):
        out.append(item("robot", FAILED, "It has not answered for a while."))
    else:
        answer = FAILED if robot["state"] == "fault" else UNCHECKED if robot["state"] in (None, "unknown") else PASSED
        out.append(item("robot", answer, robot.get("says") or robot["state"] or "It answered, and nothing says whether it works."))
    for name, answer, says in seen.get("computer", []):
        out.append(item(name, answer, says))
    return out


def stop_failure(root, checks=None):
    """An explicit failure needs attention. No report implies no test result."""
    if checks is None:
        checks = common.lines(Path(root) / "watch" / "checks.jsonl")
    for row in reversed(checks):
        if row.get("round") != "by hand" or not isinstance(row.get("items"), list):
            continue
        for entry in row["items"]:
            if not isinstance(entry, dict) or entry.get("item") != "stop button":
                continue
            if entry.get("answer") == FAILED:
                return "Stop control failure reported. Leave the robot stopped for a technician."
            if entry.get("answer") == PASSED and common.is_person(row.get("by")) and common.dated(row.get("at")):
                return None
    return None


def before_shift(root, seen, now, cameras, robot_there, reachable):
    """The look round, and what else has to be right before work counts tonight."""
    out = look_round(seen, now, cameras, robot_there)
    left, problem = incidents.check_open(root)
    details = [incidents.line(one, now) for one in left[:5]]
    if problem:
        details.append(problem)
    out.append(item("old trouble", FAILED if details else PASSED, "; ".join(details) or "Nothing is open."))
    out.append(item("somebody to call", *reachable))
    checks = common.lines(Path(root) / "watch" / "checks.jsonl")
    problem = stop_failure(root, checks)
    if problem:
        out.append(item("stop button", FAILED, problem))
    for name in due(root, now, checks):
        if BY_HAND[name][0] == 0 or name == "test call":
            out.append(item(name, UNCHECKED, BY_HAND[name][1]))
    return out


def by_hand(root, now, name, answer, by, says=""):
    """A person reported a check. Its answer stands beside Station's own checks."""
    if name not in REPORTABLE:
        raise ValueError(f"No such check: {name}. One of: {', '.join(REPORTABLE)}.")
    if answer not in (PASSED, FAILED):
        raise ValueError("A check has passed or failed.")
    common.append(Path(root) / "watch" / "checks.jsonl", {"at": stamp(now), "round": "by hand", "by": words(by, 60),
                                                           "items": [item(name, answer, says or "Said by a person.")]})


def _answered(root):
    """Since when has everybody on the list answered a test alert? None when somebody has not."""
    try:
        listed = (common.read(Path(root) / "watch" / "people.json") or {}).get("people") or []
        when = [common.dated(one.get("drilled") or "") for one in listed]
    except (ValueError, OSError, AttributeError):            # a damaged list is told elsewhere
        return None
    return min(when) if when and all(when) else None


def due(root, now, checks=None):
    """What a person still has to do, the longest overdue first. Something done within its time is not asked for again.

    Weekly things count from the first round here: a station that began today has no sample to judge and no stops to talk about.
    The test call is due from the first minute.
    """
    checks = [one for one in (checks if checks is not None else common.lines(Path(root) / "watch" / "checks.jsonl"))
              if common.dated(one.get("at")) and isinstance(one.get("items"), list)]
    last = {name: checks[0]["at"] for name in ("lenses", "sample", "site review", "bolts and cables")} if checks else {}
    for one in checks:
        if one.get("round") == "by hand":
            for thing in one["items"]:
                if isinstance(thing, dict) and thing.get("item") in BY_HAND:
                    last[thing["item"]] = one["at"]
    answered = _answered(root)
    if answered and answered >= (common.dated(last.get("test call") or "") or answered):
        last["test call"] = stamp(answered)
    out = []
    for name, (days, _) in BY_HAND.items():
        age = common.since(last.get(name), now)
        limit = days * 86400 if days else 12 * 3600
        if age is None or age > limit:
            out.append((-(age if age is not None else 1e12) + limit, name))
    return [name for _, name in sorted(out)]


def write(root, now, name, shift, items):
    answers = [one["answer"] for one in items]
    result = FAILED if FAILED in answers else UNCHECKED if UNCHECKED in answers else PASSED
    line = {"at": stamp(now), "round": name, "shift": stamp(shift["start"]) if shift["start"] else None, "answer": result, "items": items}
    common.append(Path(root) / "watch" / "checks.jsonl", line)
    return line


def says(line):
    """One round in words: 5 passed, 1 could not check. Then every answer that is not a pass."""
    items, count = line["items"], lambda answer: sum(one["answer"] == answer for one in line["items"])
    head = ", ".join(f"{count(answer)} {answer}" for answer in (PASSED, FAILED, UNCHECKED) if count(answer))
    rest = [f"  {one['answer']}: {one['item']}" + (f", {one['part']}" if one["part"] else "") + f". {one['says']}" for one in items if one["answer"] != PASSED]
    return "\n".join([f"{line['round'].capitalize()}, {clock(line['at'])}: {head}"] + rest)


# ------------------------------------------------------------------------------------------------ the shift sheet

def sheet(root, shift, now, facts, setups, checks):
    """Everything about one shift on one page: the numbers, what is open, what changed, what to do next. Never rewritten.

    When something is settled later, the next sheet of the same shift stands beside the first one, with its own time.
    """
    start, end = shift["start"], min(shift["end"], now)
    folder = Path(root) / "shifts" / f"{start.astimezone():%Y-%m-%d-%H%M}"
    mine = [one for one in incidents.every(root, require_all=True) if moment(one["opened"]) < end and (not one["closed"] or moment(one["closed"]) > start)
            and not (one["why"] or "").startswith("part of ")]
    left = [one for one in mine if not one["closed"]]
    changed = [one for one in setups if start <= moment(one["at"]) < end]
    rounds = [one for one in checks if one.get("shift") == stamp(start)]
    data = {"shift": stamp(start), "until": stamp(end), "facts": facts,
            "trouble": [dict({key: one[key] for key in ("id", "kind", "title", "part", "level", "step", "opened", "closed", "why", "help",
                                                         "failed_fixes")}, cause=(one["cause"] or {}).get("cause")) for one in mine],
            "setups": [one["id"] for one in setups if moment(one["at"]) < start][-1:] + [one["id"] for one in changed],
            "changed": [{key: one[key] for key in ("id", "at", "changed", "by", "why")} for one in changed],
            "rounds": {answer: sum(one["answer"] == answer for one in rounds) for answer in (PASSED, FAILED, UNCHECKED)}}
    earlier = sorted(folder.glob("sheet-*.json"), key=lambda path: int(path.stem[6:])) if folder.is_dir() else []
    if earlier and {key: value for key, value in common.read(earlier[-1]).items() if key not in ("written", "text", "corrects")} == json.loads(json.dumps(data)):
        return common.read(earlier[-1]), earlier[-1]
    data.update(written=stamp(now), corrects=earlier[-1].name if earlier else None)
    data["text"] = _sheet_text(data, mine, left, changed, now)
    path = folder / f"sheet-{int(earlier[-1].stem[6:]) + 1 if earlier else 1}.json"
    common.write(path, data)
    path.with_suffix(".txt").write_text(data["text"] + "\n", encoding="utf-8")
    return data, path


def _sheet_text(data, mine, left, changed, now):
    start, end = moment(data["shift"]), moment(data["until"])
    out = [f"Shift of {date.fromisoformat(str(start.astimezone().date())):%A %d %B %Y}, {clock(start)} to {clock(end)}"
           + (f"  (corrects {data['corrects']})" if data["corrects"] else ""), ""]
    out += work.says(data["facts"])
    rounds = data["rounds"]
    out.append("Hourly checks: " + (", ".join(f"{count} {answer}" for answer, count in rounds.items() if count) or "none were made"))
    out += ["", "Trouble:"] + ([f"  {clock(one['opened'])}  {incidents.line(one, now)}"
                                + (f". Cause: {one['cause']['cause']}" if one["cause"] else ". Cause not written down") for one in reversed(mine)] or ["  none"])
    if changed:
        out += ["", "Changed:"] + [f"  {clock(one['at'])}  {made_of.says(one)}" + (f" ({one['by']}: {one['why']})" if one["why"] else "") for one in changed]
    out += ["", "For the next shift:"]
    out += [f"  {one['title']}" + (f", {one['part']}" if one["part"] else "") + ": still to be shown: " + (", ".join(one["missing"]) or "a person's word that work may count")
            for one in left] or ["  nothing is open"]
    if data["facts"]["units"]["not settled"]:
        out.append(f"  {data['facts']['units']['not settled']} units wait for an answer")
    return "\n".join(out)


def take_over(root, shift_folder, now, by, note=""):
    """The next person says they have read it. Until then a handover has been written, not given."""
    common.append(Path(root) / "shifts" / shift_folder / "handover.jsonl", {"at": stamp(now), "by": words(by, 60), "note": words(note)})
