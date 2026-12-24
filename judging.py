"""Check each finished unit from pictures, by itself, while the shift goes on.

The robot's software says when an attempt began and ended (sources.py). At both moments this takes a picture from every camera,
and then asks the agent on call whether the unit is delivered (oncall.judge). The answer is saved like any other, with its
pictures beside it, so a person can look at the same thing and decide otherwise.

It is off until the operator sets "checks_units" for the agent, because the pictures go to that agent's maker and each answer
costs a little. What cannot be answered honestly is left open: no picture of the end, no answer. An open unit is counted as
waiting for a person and never as delivered.
"""
import hashlib
import re
from datetime import timedelta
from pathlib import Path

import cameras
import common
from common import moment, since, spoken, stamp, words

SOON = 25                    # seconds: a picture taken later than this after the moment shows something else
CLEAR = 2                    # seconds the arm gets to back away before the picture of the end
WAITING = 30                 # units at most that wait for their answer. The oldest is let go, and stays open for a person
TRIES = 2


def turn(root, now, io, memory, attempts, listed, chosen, on, answered=()):
    """One look at what has begun, what has ended and what can be asked. Slow things run beside the watch.

    `answered` are the attempts that already have an answer, whoever gave it. Nothing is checked before the station has shown
    that a rehearsal is delivered and that a bad case is caught: until then nobody knows what these pictures are worth.
    Returns a sentence when units follow one another too closely to be checked like this.
    """
    kept = memory.setdefault("judging", {"open": {}, "done": []})
    open_, done, job = kept["open"], [*kept["done"], *answered], None
    if (on or open_) and listed and chosen and chosen["checks_units"]:       # what waits when the shift ends still gets its answer
        # Beside the turns: it goes through every answer there is, and after a year that takes a few seconds.
        if on and (since(kept.get("asked for the job"), now) or 1e9) >= 60 and io.later("job", io.ready, root):
            kept["asked for the job"] = stamp(now)
        job = kept.get("job")
    if not job:
        open_.clear()
        return None
    if kept.get("day") != str(now.date()):
        kept.update(day=str(now.date()), runs=0, unseen=0)
        tidy(root, now)
    for name in [name for name in open_ if name in done]:    # somebody answered it in the meantime
        let_go(kept, name)
    began = sorted((moment(one["started"]), str(one.get("from"))) for one in attempts.values() if one.get("started"))
    for name, one in sorted(attempts.items(), key=lambda each: each[1].get("ended") or each[1].get("started") or ""):
        if name in done:
            continue
        for when in ("started", "ended"):
            age = since(one.get(when), now) if one.get(when) else None
            if age is None or not on and not (name in open_ and when == "ended"):
                continue
            if (CLEAR if when == "ended" else 0) <= age <= SOON and not open_.get(name, {}).get(when):
                if io.later(f"still {when} {name}", io.stills, root, listed, name, when):
                    open_.setdefault(name, {})[when] = {"at": one[when], "pictures": None}
        if name in open_ and one.get("ended"):
            open_[name].update(claim=one.get("claim"), order=one.get("order"), began=one.get("started"), over=one["ended"])
    for name, one in list(open_.items()):                    # the watch was started again while the agent was reading this one
        if one.get("asked") and not 0 <= since(one["asked"], now) <= 60 * (chosen["minutes"] + 1):
            again(kept, name)
    for name, one in list(open_.items()):                    # once the next unit has begun, a picture shows that one, and not how this one ended
        writer = str((attempts.get(name) or {}).get("from"))           # another robot beside this one begins and ends in its own time
        after = next((at for at, by in began if one.get("over") and by == writer and at >= moment(one["over"])), None)
        shown = (one.get("ended") or {}).get("pictures")
        if after and shown:
            good = [each for each in shown if moment(each["taken"]) < after]
            if not good or good != shown and one.get("asked"):
                kept["unseen"] = kept.get("unseen", 0) + 1
                let_go(kept, name)
            one["ended"]["pictures"] = good
    ready = [name for name, one in open_.items() if (one.get("ended") or {}).get("pictures") and not one.get("asked")]
    for name in [name for name, one in open_.items() if not one.get("over") and since((one.get("started") or {}).get("at"), now) > 12 * 3600]:
        let_go(kept, name)                                   # its recorder lost the end
    # An attempt that ended without a picture of its end can never be answered here. It stays open for a person.
    for name in [name for name, one in open_.items() if one.get("over") and since(one["over"], now) > 3 * SOON and not (one.get("ended") or {}).get("pictures")] + ready[:-WAITING]:
        let_go(kept, name)
    ready = [name for name in ready if name in open_]
    enough = kept["runs"] >= chosen["units_a_day"]
    if ready and not any(one.get("asked") for one in open_.values()) and not enough:
        name = min(ready, key=lambda each: open_[each]["over"])
        one = open_[name]
        if io.later(f"unit {name}", io.judge, job, pictures_of(one), chosen):
            one["asked"], one["tries"] = stamp(now), one.get("tries", 0) + 1
            kept["runs"] += 1
    if enough and ready:
        return (f"checking units: the agent has checked {kept['runs']} units, as many as it may in one day. Until tomorrow a person has to look at "
                "each unit and say. The limit is \"units_a_day\" in watch/agent.json.")
    return (f"checking units: {kept['unseen']} without an answer today. The next unit had begun before there was a picture of the end, so a person "
            "has to say. The arm has to stay away for about 15 seconds after each unit.") if kept.get("unseen") else None


def again(kept, name):
    """This unit got no answer. It is asked about once more, and then left for a person: one unit never holds up the others."""
    kept["open"][name].pop("asked", None)
    if kept["open"][name].get("tries", 0) >= TRIES:
        let_go(kept, name)


def let_go(kept, name):
    kept["open"].pop(name, None)
    kept["done"] = (kept["done"] + [name])[-500:]


def pictures_of(one):
    """[(when, view, path)] with how long after the moment each was taken, because a second can matter."""
    return [(f"{'start' if when == 'started' else 'end'}, {spoken(max(0, each['late']))} after it {when}", f"{each['camera']} ({each['view']})", each["path"])
            for when in ("started", "ended") for each in (one.get(when) or {}).get("pictures") or []]


def stills(root, listed, name, when, now=common.utcnow):
    """A picture from every camera now. One that gives none is left out; the answer then rests on the others."""
    place = Path(root) / "watch" / "units" / folder_for(name)
    place.mkdir(parents=True, exist_ok=True)
    out = []
    for camera in listed:
        try:
            at = now()
            got = cameras.take(camera, root, at)
        except (cameras.Unseen, OSError, ValueError):
            continue
        taken = got["taken"] or stamp(at)
        path = place / f"{when}-{camera['id']}{cameras.suffix(got['data'])}"
        path.write_bytes(got["data"])
        out.append({"camera": camera["id"], "view": camera.get("view"), "path": str(path), "taken": taken})
    return out


def folder_for(name):
    """One folder for one attempt: two names that look alike must never share their pictures."""
    return f"{re.sub(r'[^A-Za-z0-9._-]+', '-', name).strip('-.')[:60] or 'attempt'}-{hashlib.sha256(name.encode('utf-8', 'replace')).hexdigest()[:8]}"


def take_in(root, memory, what, name, answer, problem, save, by, answered=()):
    """What came back from the side: the job, pictures, or an answer. Returns a sentence when something went wrong.

    `answered` are the attempts that have an answer by now. Whoever gave it while the agent was still reading has looked later."""
    kept = memory.setdefault("judging", {"open": {}, "done": []})
    if what == "job":
        kept["job"] = kept.get("job") if problem else answer
        return problem
    if what == "still":
        when, _, name = name.partition(" ")
        one = kept["open"].get(name, {}).get(when)
        if one:
            # An old picture shows the moment before. One from before the end cannot show how it ended.
            good = [dict(each, late=since(one["at"], moment(each["taken"]))) for each in answer or []]
            one["pictures"] = [each for each in good if (0 if when == "ended" else -SOON) <= each["late"] <= 2 * SOON] or None
        return problem
    one = kept["open"].get(name)
    if not one:
        return problem
    if name in answered:
        let_go(kept, name)
        return None
    if problem or not answer:
        again(kept, name)
        return problem or "no answer"
    began, over = one.get("began"), one["over"]
    found = {"job": kept["job"]["id"], "attempt": name, "kind": "work", "source": "live, by the watch", "ended": over, "verdict": answer["verdict"], "because": answer["because"],
          "pictures": [{"when": "start" if when == "started" else "end", "view": each["view"] or each["camera"], "path": each["path"]}
                       for when in ("started", "ended") for each in (one.get(when) or {}).get("pictures") or []],
          "facts": dict(answer["facts"], **({"order": one["order"]} if one.get("order") else {}), **({"started": began} if began else {})),
          "claimed": one.get("claim"), "ask": answer["ask"], "checked_by": f"{by}, by itself"}
    try:
        save(root, found)
    except (OSError, ValueError) as refusal:
        again(kept, name)
        return f"the answer for {name} could not be saved: {words(refusal, 200)}"
    for each in [each for when in ("started", "ended") for each in (one.get(when) or {}).get("pictures") or []]:
        Path(each["path"]).unlink(missing_ok=True)           # the record holds its own copy
    let_go(kept, name)
    return None


def tidy(root, now):
    """Pictures of units that nobody ever answered go after a week."""
    place = Path(root) / "watch" / "units"
    for folder_ in place.iterdir() if place.is_dir() else ():
        old = [path for path in folder_.iterdir() if now.timestamp() - path.stat().st_mtime > timedelta(days=7).total_seconds()]
        for path in old:
            path.unlink(missing_ok=True)
        if not any(folder_.iterdir()):
            folder_.rmdir()
