"""What the shift was made of: every second in one place, every unit with one outcome, every bit of help written down.

Companies that run robots for a living share a handful of numbers and define them differently. "Uptime" can mean online, not
failed, or working. "Autonomy" is a share of time for one, of units for another, of alarms for a third. So this keeps the
plain facts and works the numbers out from them, each with one definition that stands beside it (MEASURES). It is the same
for every robot, every camera layout and every kind of work: those only change how a fact becomes known, never which.

Two rules decide most cases. What was not seen is "not known", never zero and never good. And a person helping from a chair,
a person with their hands on the robot, and a person finishing the unit are three different things.
"""
import math
from datetime import timedelta
from pathlib import Path

import common
from common import moment, stamp
from incidents import spells
from kinds import KINDS

# "idle" stays "idle" until something shows why: a robot that stands still beside waiting goods is not waiting for the site.
STATES = ("working", "waiting for the site", "idle", "stopped", "by hand", "planned stop", "not known")
OUTCOMES = ("good alone", "good with remote help", "good with hands on", "finished by a person", "not good", "not settled")
STALE = 90                                                   # seconds: the same limit controller.py uses

WAITS = ("out_of_supplies", "output_full", "wrong_items", "label_missing", "records_stale")
# Whose side a stop is on. Anything not listed is "not known", and stays so until a person says otherwise.
SITE = ("out_of_supplies", "output_full", "power_cut", "wrong_items", "job_changed", "label_missing", "person_in_area", "records_stale",
        "spill", "theft_or_tampering")
ROBOT = ("robot_stopped", "robot_silent", "robot_by_hand", "collision", "jam", "tool_worn", "attempt_stuck", "camera_missing", "camera_frozen",
         "camera_moved", "camera_blurred", "camera_swapped", "slow_answer", "failing_run", "wrong_program", "changed", "waiting_for_person",
         "noise_or_smell", "same_stop_again", "ai_spending")

MEASURES = {
    "good units": "units that came out right by the job's own rule and were not finished by a person, beside how many the site needed.",
    "an hour": "the same units for each hour the shift was planned to last, less breaks agreed beforehand. Not only the hours it ran: "
               "a number per running hour hides every stop.",
    "good alone": "of the units that are settled, the share that came out right with no person helping in any try. It exists only when "
                  "somebody or something records help. The robot trying again by itself is allowed.",
    "stepped in": "times a person had to do something so that work could go on: at the robot, or from afar. One stop is one time. "
                  "Loading goods, planned stops and starting up are not counted.",
    "where the time went": "every second of the shift in one state. Nothing is left out, and what nobody saw is not known.",
    "back to work": "from the first sign of a stop until work could count again, proof included. The middle one, the longest, and those still open.",
    "in its place": "each camera, the arm and the tool: passed, failed or could not check, and how long ago.",
    "waiting for an answer": "units nobody has settled, or that are held because something was wrong at the time.",
    "its own normal": "misses and time a unit against the first steady units on this setup, never against last week: a comparison that "
                      "moves along learns the wear as normal.",
}


# ------------------------------------------------------------------------------------------------ the log of the day

def log(root, events, now):
    """Keep what the sources said, one file per UTC day. Everything below is worked out from this, and it stays on this computer.

    Some software repeats itself every second. Of the same word again and again within one look only the first is kept, and of a number
    only the newest and what was over its limit: a year of the rest would fill the disk."""
    said, newest = {}, {(one.get("by"), one.get("name"), one.get("camera")): one for one in events if one.get("event") == "measure"}
    for one in events:
        if one.get("event") == "state":
            word = [one.get(key) for key in ("state", "reason", "code")]
            if said.get(one.get("by")) == word:
                continue
            said[one.get("by")] = word
        elif one.get("event") == "measure" and one is not newest[one.get("by"), one.get("name"), one.get("camera")] and (
                one.get("limit") is None or one["value"] <= one["limit"]):
            continue
        at = one.get("at") or stamp(now)
        common.append(Path(root) / "watch" / "log" / f"{moment(at):%Y-%m-%d}.jsonl", dict(one, at=stamp(moment(at)), read=stamp(now)))


def logged(root, start, end):
    """Everything the sources said between two moments, in order of when it happened."""
    out, day = [], start.date()
    while day <= end.date():
        out += common.lines(Path(root) / "watch" / "log" / f"{day}.jsonl")
        day += timedelta(days=1)
    return sorted((one for one in out if one.get("at") and start <= moment(one["at"]) < end), key=lambda one: one["at"])


# ------------------------------------------------------------------------------------------------ time

def merged(stretches):
    """Overlapping stretches as separate ones, so that no second is ever counted twice."""
    out = []
    for start, end in sorted(one for one in stretches if one[1] > one[0]):
        if out and start <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out


def overlap(stretches, start, end):
    return sum(max(0.0, (min(end, last) - max(start, first)).total_seconds()) for first, last in merged(stretches))


def spans(samples, start, end):
    """Samples [(when, state)] as stretches that fill the whole time: [(from, until, state)]. A gap is "not known"."""
    out, cursor = [], start
    samples = sorted(one for one in samples if one[0] < end)
    for number, (at, state) in enumerate(samples):
        until = min(end, samples[number + 1][0] if number + 1 < len(samples) else end, at + timedelta(seconds=STALE))
        if until <= start:
            continue
        begin = max(at, start)
        if begin > cursor:
            out.append((cursor, begin, "not known"))
        if until > begin:
            out.append((begin, until, state))
        cursor = max(cursor, until)
    if cursor < end:
        out.append((cursor, end, "not known"))
    return out


WORDS = {"running": "working", "idle": "idle", "fault": "stopped", "by hand": "by hand", "calibration": "by hand", "unknown": "not known"}


def time_of(samples, start, end, planned=()):
    """Seconds in each state between two moments. They always add up to the whole time, to the second."""
    total = {state: 0.0 for state in STATES}
    planned = merged(planned)
    for first, last, state in spans([(at, WORDS.get(state, "not known")) for at, state in samples], start, end):
        inside = overlap(planned, first, last)
        total["planned stop"] += inside
        total[state] += (last - first).total_seconds() - inside
    whole = int((end - start).total_seconds())
    seconds = {state: int(total[state]) for state in STATES}
    seconds["not known"] += whole - sum(seconds.values())     # parts of a second lost to rounding are not known either
    return seconds


def sides(incidents, start, end, planned=()):
    """Seconds a stop kept the station from its work, by whose side it was on. A second is counted once, on the first side below."""
    left, out = [(start, end)], {}
    for name, kinds in (("planned", None), ("site", SITE), ("robot", ROBOT), ("not known", None)):
        if name == "planned":
            mine = list(planned)
        else:
            mine = [spell for one in incidents for spell in spells(one, end)
                    if one["level"] in ("danger", "now") and one["why"] != "false alarm" and stops_work(one["kind"])
                    and ((one["kind"] in kinds) if kinds else one["kind"] not in SITE + ROBOT)]
        mine = merged([(max(a, first), min(b, last)) for a, b in mine for first, last in left])
        out[name] = int(sum((b - a).total_seconds() for a, b in mine))
        left = without(left, mine)
    return out


def without(stretches, taken):
    for first, last in taken:
        stretches = [piece for a, b in stretches for piece in ((a, min(b, first)), (max(a, last), b)) if piece[1] > piece[0]]
    return stretches


def stops_work(kind):
    """Kinds that keep the station from doing or proving work, as against things only worth knowing."""
    return KINDS[kind]["level"] in ("danger", "now") and kind not in ("records_disagree", "wont_finish")


# ------------------------------------------------------------------------------------------------ units and help

def helped(events, start, end):
    """Stretches of help that touch this time: [(from, until, "remote" or "at the robot")]. Help that never ended lasts to the end.

    Each writer is followed apart: a hand at the robot is still there when somebody far away lets go.
    """
    out, going = [], {}
    for one in events:
        if one.get("event") != "help":
            continue
        at, by = moment(one["at"]), one.get("by")
        if one.get("on") and by not in going:
            going[by] = (at, "at the robot" if one.get("where") == "at the robot" else "remote" if one.get("where") == "remote" else "not said")
        elif not one.get("on") and by in going:
            began, where = going.pop(by)
            out.append((began, at, where))
    out += [(began, end, where) for began, where in going.values()]
    return sorted(one for one in out if one[0] < end and one[1] > start)


def still_helped(root, start):
    """The help that robot software began in the day before this moment and has not ended: the shift begins with somebody helping."""
    last = {one.get("by"): one for one in logged(root, start - timedelta(days=1), start) if one.get("event") == "help"}
    return [one for one in last.values() if one.get("on")]


def outcome(result, started, ended, help_, by_person=False, held=False):
    """One unit, one outcome. Help counts when it touched the time the unit was being made.

    Where nothing says when a unit began, `started` is when the one before it ended: a hand on the robot since then counts.
    """
    if held or result not in ("delivered", "not delivered"):
        return "not settled"
    if by_person:
        return "finished by a person"
    if result == "not delivered":
        return "not good"
    touched = [where for first, last, where in help_ if ended and first < ended and last > (started or ended)]
    return ("good with hands on" if "at the robot" in touched or "not said" in touched else
            "good with remote help" if touched else "good alone")


def share(part, whole):
    """A share with the range it could honestly be (95%), or None when there is nothing to divide. Few units give a wide range."""
    if not whole:
        return None
    z, p = 1.96, part / whole
    middle = (p + z * z / (2 * whole)) / (1 + z * z / whole)
    reach = z * math.sqrt(p * (1 - p) / whole + z * z / (4 * whole * whole)) / (1 + z * z / whole)
    return {"part": part, "of": whole, "share": round(p, 4), "low": round(max(0.0, middle - reach), 4), "high": round(min(1.0, middle + reach), 4)}


def middle(values):
    values = sorted(values)
    if not values:
        return None
    half = len(values) // 2
    return values[half] if len(values) % 2 else (values[half - 1] + values[half]) / 2


def shift(start, end, now, samples, units, events, incidents, planned=(), help_known=False, needed=None):
    """The facts of one shift. `units` is [{"result","started","ended","by_person","held","disputed"}], `samples` is [(when, state)].

    `help_known` is true only when something that records help was running, or a person confirmed it for this shift. A robot
    that reports "running" says nothing about who was helping it. `needed` is how many units the site wanted.
    A shift that is still going is measured up to now. Anything the station could not know is None, with the reason in "unsure".
    """
    until = min(end, now)
    if until <= start:
        raise ValueError("This shift has not begun.")
    seconds = time_of(samples, start, until, planned)
    help_ = helped(events, start, until)
    counts = {name: 0 for name in OUTCOMES}
    held = 0
    ends = sorted(one["ended"] for one in units if one.get("ended"))
    for one in units:
        began = one.get("started") or one.get("ended") and max((at for at in ends if at < one["ended"]), default=start)
        counts[outcome(one["result"], began, one.get("ended"), help_, one.get("by_person"), one.get("held") or one.get("disputed"))] += 1
        held += bool(one.get("held"))
    touching = [one for one in incidents if one["why"] != "false alarm" and moment(one["opened"]) < until
                and (not one["closed"] or moment(one["closed"]) > start)]
    hands = [one for one in touching if one["help"] == "at the robot" and moment(one["opened"]) >= start]
    afar = [one for one in touching if one["help"] == "remote" and moment(one["opened"]) >= start]
    # Help the sources saw that belongs to no incident is one time each as well.
    covered = [spell for one in hands + afar for spell in spells(one, until)]
    loose = [one for one in help_ if one[0] >= start and not any(first <= one[1] and one[0] <= last for first, last in covered)]
    # The robot's software and the person themselves may both have written down the same help. It was given once.
    loose = [(first, last, place) for place in dict.fromkeys(one[2] for one in loose)
             for first, last in merged([(a, b) for a, b, where in loose if where == place])]
    took = lambda where: int(overlap([(a, b) for a, b, place in help_ if place == where], start, until))
    stepped = {"at the robot": len(hands) + sum(where == "at the robot" for _, _, where in loose),
               "from afar": len(afar) + sum(where == "remote" for _, _, where in loose),
               "not said where": sum(where == "not said" for _, _, where in loose),
               "seconds": {"at the robot": took("at the robot"), "from afar": took("remote"), "not said where": took("not said")}}
    site_waits = [spell for one in touching if one["kind"] in WAITS for spell in spells(one, until)]
    waited = min(seconds["idle"], int(sum(overlap(site_waits, a, b) for a, b, state in
                                          spans([(at, WORDS.get(state, "not known")) for at, state in samples], start, until) if state == "idle")))
    seconds.update({"idle": seconds["idle"] - waited, "waiting for the site": seconds["waiting for the site"] + waited})
    settled = sum(counts.values()) - counts["not settled"]
    good = counts["good alone"] + counts["good with remote help"] + counts["good with hands on"]
    whole, planned_s = sum(seconds.values()), seconds["planned stop"]
    unsure = []
    seen = bool(samples)
    if not seen:
        unsure.append("the robot gives no reading, so its time is not known")
    elif seconds["not known"] > (whole - planned_s) / 10:
        unsure.append(f"no reading for {common.spoken(seconds['not known'])}, so the share of time working is not given")
    if not units and seconds["working"] > 600:
        unsure.append(f"the robot worked for {common.spoken(seconds['working'])} and no unit was written down, so what it made is not known")
    if not help_known:
        unsure.append("nothing here records help, so units done alone cannot be told from units with help")
    # "part of" another one was not over: it went on under another name.
    back = [(last - first).total_seconds() for one in touching if stops_work(one["kind"]) and not (one["why"] or "").startswith("part of ")
            for first, last in spells(one, until)[:None if one["closed"] else -1] if last > start]
    hours = (whole - planned_s) / 3600
    return {
        "from": stamp(start), "until": stamp(until), "seconds": seconds, "units": counts, "held": held, "needed": needed,
        "stopped by": sides(touching, start, until, planned),
        "good": good, "an hour": round(good / hours, 1) if hours > 0 and units else None,
        "came out right": share(good, settled),
        "good alone": share(counts["good alone"], settled) if help_known else None,
        "stepped in": stepped if help_known or stepped["at the robot"] + stepped["from afar"] + stepped["not said where"] else None,
        "help known": help_known,
        "time working": (round(seconds["working"] / (whole - planned_s), 4)
                         if seen and whole > planned_s and seconds["not known"] <= (whole - planned_s) / 10 else None),
        "back to work": {"middle": int(middle(back)), "longest": int(max(back)), "times": len(back)} if back else None,
        "still open": sum(1 for one in touching if not one["closed"]),
        "unsure": unsure}


# ------------------------------------------------------------------------------------------------ is it getting worse?

def worse(before, after):
    """Is the second share of good units really lower, or only a few unlucky ones? before and after are (good, all).

    A plain two-share test at 1 in 2000, because it is asked again every hour. Tried on 200 made-up runs of 20 days: a laxer
    test against last week cried wolf in 149 of them with nothing wrong; this one, against the first steady units, in 10,
    and it still caught slow wear every time.
    """
    (good_a, all_a), (good_b, all_b) = before, after
    if all_a < 200 or all_b < 50:
        return False
    together = (good_a + good_b) / (all_a + all_b)
    spread = math.sqrt(together * (1 - together) * (1 / all_a + 1 / all_b))
    return spread > 0 and (good_a / all_a - good_b / all_b) / spread > 3.29


def compare(before, after):
    """Two setups on the same job, in words. Most changes cannot be judged in one shift, and saying so is the honest answer."""
    a, b = share(*before), share(*after)
    if not a or not b:
        return "too few to tell: one side has no settled units"
    said = f"{a['part']} of {a['of']} before, {b['part']} of {b['of']} after"
    if worse(before, after):
        return f"worse: {said}"
    if worse((before[1] - before[0], before[1]), (after[1] - after[0], after[1])):
        return f"better: {said}"
    return (f"too few to tell: {said}. Before it could be anywhere from {a['low']:.0%} to {a['high']:.0%}, "
            f"after from {b['low']:.0%} to {b['high']:.0%}")


def normal(units):
    """How this setup did at first: its first 400 settled units, or None until there are 200. Give units of one setup, oldest first."""
    first = [one for one in units if one["result"] in ("delivered", "not delivered") and not one.get("held")][:400]
    if len(first) < 200:
        return None
    took = [(one["ended"] - one["started"]).total_seconds() for one in first if one.get("started") and one.get("ended") and one["ended"] > one["started"]]
    return {"good": sum(one["result"] == "delivered" for one in first), "of": len(first), "seconds": middle(took) if len(took) >= 100 else None,
            "until": stamp(first[-1]["ended"])}


def signals(units, now, usual=None):
    """What the units themselves say is going wrong: contract signals. `units` oldest first, `usual` from normal()."""
    settled = [one for one in units if one["result"] in ("delivered", "not delivered") and one.get("ended") and not one.get("held")]
    out = []

    def sign(kind, on, seen, last_good=None):
        out.append({"kind": kind, "part": None, "on": on, "at": stamp(now), "seen": seen, "last_good": last_good, "evidence": [], "numbers": {}})
    last = settled[-3:]
    if last:
        good = [one for one in settled if one["result"] == "delivered"]
        sign("failing_run", len(last) == 3 and all(one["result"] == "not delivered" for one in last),
             "Three units in a row did not come out right.", stamp(good[-1]["ended"]) if good else None)
    recent = [one for one in settled if usual and one["ended"] > moment(usual["until"])][-100:]
    if len(recent) >= 50:
        good = sum(one["result"] == "delivered" for one in recent)
        sign("success_falling", worse((usual["good"], usual["of"]), (good, len(recent))),
             f"Of the last {len(recent)} units {good} came out right. At first it was {usual['good']} of {usual['of']}.")
        took = [(one["ended"] - one["started"]).total_seconds() for one in recent if one.get("started") and one["ended"] > one["started"]]
        if usual["seconds"] and len(took) >= 50:
            lately = middle(took)
            above = sum(one > usual["seconds"] for one in took) / len(took)
            sign("slower_than_usual", lately > 1.1 * usual["seconds"] and (above - 0.5) / math.sqrt(0.25 / len(took)) > 3.29,
                 f"A unit now takes {common.spoken(lately)}. At first it took {common.spoken(usual['seconds'])}.")
    return out


# ------------------------------------------------------------------------------------------------ in words

def says(facts):
    """The numbers an operator looks at, in plain words. A share never stands without its count, and "not known" is a word."""
    def percent(one):
        return "not known" if one is None else (f"{one['part']} of {one['of']} settled ({one['share']:.0%}"
                                                + (f", honestly {one['low']:.0%} to {one['high']:.0%})" if one["of"] < 300 else ")"))
    back, units, seconds, step = facts["back to work"], facts["units"], facts["seconds"], facts["stepped in"]
    times = [f"{common.spoken(seconds[state])} {state}" for state in STATES if seconds[state]]
    lines = [f"Good units: {facts['good']}" + (f" of {facts['needed']} needed" if facts["needed"] else "")
             + (f", {facts['an hour']} an hour" if facts["an hour"] is not None else ""),
             f"Good alone: {percent(facts['good alone'])}"]
    if step is None:
        lines.append("Stepped in: not known")
    else:
        parts = [f"{step[where]} {where}" + (f" ({common.spoken(step['seconds'][where])})" if step["seconds"][where] else "")
                 for where in ("at the robot", "from afar", "not said where") if step[where] or where == "at the robot"]
        lines.append("Stepped in: " + ", ".join(parts) + ("" if facts["help known"] else ", at least"))
    lines.append("The time: " + ", ".join(times))
    lines.append("Back to work: " + (f"{common.spoken(back['middle'])} in the middle, {common.spoken(back['longest'])} at most" if back else
                                     "no stop has ended yet" if facts["still open"] else "no stops seen"))
    if facts["still open"]:
        lines.append(f"Still open: {facts['still open']}")
    if units["finished by a person"]:
        lines.append(f"Finished by a person: {units['finished by a person']}")
    lines.append(f"Waiting for an answer: {units['not settled']}" + (f", {facts['held']} of them held because of trouble at the time" if facts["held"] else ""))
    return lines + [f"Not known: {one}" for one in facts["unsure"]]
