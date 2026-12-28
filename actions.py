"""Everything a person or an agent can do with the station, written once.

    do(root, name, fields, now)    run one action. Returns text, or {"text", "pictures": [{"path", "label"}]}. ValueError says what to do instead
    tools(root)                    the same actions as agent_link.serve() wants them, for any agent program that speaks MCP
    main(root, words)              the same actions as typed commands: ./fullshift report camera_moved "it hangs lower" part=side

The page, the desktop app, a typed command and an agent all go through here, so none of them can do something that the others
would refuse. Nothing here can move, stop, start or reset a robot. decides=True marks what only a person may decide: an agent
program is told to ask before each call, and an agent that types commands is told the same in SKILL.md.
"""
import contextlib
import io
import json
import os
import re
import sys
import threading
from datetime import timedelta, timezone
from pathlib import Path

import cameras
import channels
import common
import incidents
import kinds
import layouts
import oncall
import outbox
import people
import picture
import proof
import robots
import rounds
import setups
import sources
import work
from common import clock, moment, since, spoken, stamp, words

HERE = Path(__file__).resolve().parent
ACTIONS = {}


def text(what, required=False, one_of=None):
    return dict({"type": "string", "description": what, "required": required}, **({"enum": list(one_of)} if one_of else {}))


def yes(what):
    return {"type": "boolean", "description": what}


def number(what, required=False):
    return {"type": "number", "description": what, "required": required}


def action(title, description, reads=False, decides=False, **fields):
    def keep(run):
        name = run.__name__.rstrip("_")
        ACTIONS[name] = {"name": name, "title": title, "description": description, "input": fields, "reads_only": reads, "person": decides, "run": run}
        return run
    return keep


def station(root):
    """The older half of Station: jobs, setups, answers and the count."""
    return common.reader(root)


BY = text("The name of the person who says or does this. Never your own name when you are an agent.", True)
INCIDENT = text("The incident's id, as `trouble` shows it. It may be left out when only one is open.")


# ------------------------------------------------------------------------------------------------ how things stand

@action("What to do next", "The one next thing to do at this station, who does it, and what you can do beside it. Start here, and come back after every step.", reads=True)
def next_(root, now):
    import oneday
    plan = oneday.plan(root, now)
    if plan["stage"] != "running" or plan["danger"]:
        return oneday.says(plan)
    again = [f"- {one['title']}. {one['how']}" + (f" Then: {oneday._hint(oneday.BY_ID[one['id']])}" if one["by_hand"] else "")
             for one in plan["steps"] if one["id"] in oneday.NEEDS["work"] and one["id"] != "watch" and not one["done"]]
    return "\n".join(["This station is set up."] + (["Something changed since it was shown to work. Before the next unit counts:", *again, ""] if again else [])
                     + ["What the day needs:", *_due(root, now), "", now_(root, now), "", *oneday.ANOTHER])


@action("The day at the site begins", "Starts the clock of the setup day, once somebody stands at the robot. What was shown at home or at another site does not count for this day. "
        "Where the robot already stands (the site's setting standing), what was shown at it in the 24 hours before counts, but nothing from before the first start after a handover.",
        decides=True, by=BY, goes_on=yes("Only when an earlier day was not finished. True: it is the same place, and that person says nobody touched the robot since. False: a new day."))
def start_day(root, now, by, goes_on=None):
    import oneday
    return oneday.says(oneday.start(root, now, by, goes_on))


@action("A setup step is done", "A person says that a step of the setup is done, or that it is not right. Only for what no file can show: the rest Station sees by itself.",
        decides=True, step=text("The step's id, as `next` shows it.", True), by=BY, note=text("What they found, or the numbers the step asks for."),
        passed=yes("True when it is right, false when it is not. A step that keeps people safe always needs one of the two."))
def tick(root, now, step, by, note="", passed=None):
    import oneday
    return oneday.says(oneday.tick_off(root, now, step, by, note, **({} if passed is None else {"passed": passed})))


def _due(root, now):
    out = [f"- {rounds.BY_HAND[name][1]} Then: done \"{name}\" by=\"FIRST LAST\""
           for name in rounds.due(root, now)[:4]]
    return out or ["- Nothing is due by hand."]


@action("How things stand", "The robot, the cameras, open trouble, the shift so far and what is due, as the watch last saw them.", reads=True)
def now_(root, now):
    seen = common.read(root / "watch" / "now.json")
    return current_text(now, seen, incidents.every(root, still_open=True, require_all=True))


def current_text(now, seen, open_):
    """Describe one watch reading, including the same open incidents as the list beside it."""
    if not seen:
        return "The watch has never run here. Start it with: ./fullshift watch" + ("\n" + "\n".join(incidents.line(one, now) for one in open_) if open_ else "")
    age = since(seen["at"], now)
    out = []
    if age is None or age > 180:
        out.append(f"THE WATCH IS NOT RUNNING. What follows is from {spoken(age or 0)} ago. Start it with: ./fullshift watch")
    shift, robot = seen["shift"], seen["robot"]
    out.append({"on": f"A shift is on until {clock(shift['end'])}." if shift.get("end") else "A shift is on.", "off": "No shift is on.",
                "before": f"The next shift begins at {clock(shift['start'])}." if shift.get("start") else ""}[shift["state"]])
    out.append("Robot: " + (robot.get("says") or robot.get("state") or "nothing here reads it") + ("" if robot.get("fresh") or not robot.get("state") else " (not fresh)"))
    for one in seen["cameras"]:
        out.append(f"Camera {one['id']}: " + (one["says"] or ("fine" if one.get("at") else "not looked at yet")))
    out += [f"[{one['id']}] {incidents.line(one, now)}" for one in open_] or ["No trouble is open."]
    if seen.get("so far"):
        out += ["", "The shift so far:", *work.says(seen["so far"]["facts"])]
    if seen.get("last round"):
        now_right = {one["id"] for one in seen["cameras"] if one.get("at") and not one["says"]}
        old = dict(seen["last round"], items=[one for one in seen["last round"]["items"] if one["part"] not in now_right])
        out += ["", f"The last round, {spoken(max(0, since(old['at'], now)))} ago. " + rounds.says(old)]
    due = [name for name in seen.get("due") or [] if name in rounds.BY_HAND]
    if due:
        out.append("Due by hand: " + ", ".join(due))
    out += [f"Not working in the watch itself: {one}" for one in seen.get("problems") or []]
    return "\n".join(out)


@action("Open trouble, or one incident in full", "Without an id: everything that is open. With one: what was seen, who has it, what to do, what must be shown "
        "before work counts again, and the pictures.", reads=True, incident=INCIDENT)
def trouble(root, now, incident=None):
    if incident:
        one = _incident(root, incident)
    else:
        every = incidents.every(root, require_all=True)
        open_ = [one for one in every if not one["closed"]]
        if len(open_) != 1:
            over = [one for one in every if one["closed"]][:3]
            return "\n".join([f"[{one['id']}] {incidents.line(one, now)}" for one in open_] or ["Nothing is open."]) + (
                "\n\nLately over:\n" + "\n".join(f"[{one['id']}] {incidents.line(one, now)}" for one in over) if over else "")
        one = open_[0]
    shown = [root / path for path in dict.fromkeys(one["evidence"]) if (root / path).is_file()][-6:]
    return {"text": incident_text(root, now, one), "pictures": [{"path": str(path), "label": f"{path.parent.name}/{path.name}"} for path in shown]}


def incident_text(root, now, one):
    """The command and Watch use the same description. Only the command needs picture paths."""
    site, book = common.read(root / "watch" / "site.json", {}), _book(root)
    return incidents.tell(one, now, site, book["people"]) + "\n\n" + _what_next(one, root)


def _who(by):
    """Whose word it is, where a name may be left out. An agent that gives its own name is still an agent."""
    return "person" if common.is_person(by) else "agent"


def _incident(root, name=None):
    if name:
        one = incidents.load(root, name)
        if one:
            return one
    open_ = incidents.every(root, still_open=True, require_all=True)
    if name:
        raise ValueError(f"No incident is called {words(name, 60)}. Open now: {', '.join(each['id'] for each in open_) or 'none'}.")
    if len(open_) != 1:
        raise ValueError("Say which incident: " + ", ".join(one["id"] for one in open_) if open_ else "Nothing is open.")
    return open_[0]


def _what_next(one, root):
    if one["step"] == incidents.CLOSED:
        return "It is over."
    if not one["fixed"]:
        return "When somebody has it: answer mine. When it is put right: answer fixed. Then Station looks for the proof by itself."
    if one["missing"]:
        if "cause written down" in one["missing"]:
            return ("Station is proving it. Somebody has to write down why it happened: cause CAUSE WHY SURE. After a stop that protects people it has to be a person, "
                    "by name. `trouble` lists what else is missing.")
        by_person = [name for name in one["missing"] if name not in proof.PROOFS]
        said = f"A person has to say: {', '.join(by_person)}. Use `confirm`." if by_person else ""
        if "next unit good" in one["missing"] and not _looks_itself(root):
            said += (" " if said else "") + "Somebody has to look at the next finished unit and say whether it is good."
        return "Station is proving it. " + (said or "Nothing more is needed from anybody yet.")
    return "Everything is shown. A person at the station may now say that work counts again: `release`."


def _looks_itself(root):
    """Will the agent on call look at the next unit by itself, or has a person to?"""
    try:
        chosen = oncall.settings(root) or {}
        kept = (common.read(root / "watch" / "state.json", {}) or {}).get("judging") or {}
    except (OSError, ValueError):
        return False
    return bool(chosen.get("checks_units") and kept.get("job")) and kept.get("runs", 0) < chosen["units_a_day"]


@action("The shift sheet", "Everything about the shift on one page: the numbers, the trouble, what changed and what the next shift must know. The shift that is on, or the last one.", reads=True,
        shift=text("The folder of an earlier shift, such as 2026-12-24-2200. Leave it out for the newest."))
def sheet(root, now, shift=None):
    seen = common.read(root / "watch" / "now.json") or {}
    if not shift and seen.get("so far"):
        return "This shift is still on.\n" + "\n".join(work.says(seen["so far"]["facts"]))
    folders = [root / "shifts" / common.plain_id(shift)] if shift else sorted((root / "shifts").glob("*"), reverse=True)
    for folder in folders:
        written = sorted(folder.glob("sheet-*.txt"), key=lambda path: int(path.stem[6:]))
        if written:
            read = common.lines(folder / "handover.jsonl")
            return written[-1].read_text(encoding="utf-8") + "\n" + (f"Taken over by {read[-1]['by']}, {clock(read[-1]['at'])}." if read else "Nobody has taken it over yet: `took_over`.")
    raise ValueError("No shift sheet has been written yet. The watch writes one five minutes after each shift.")


# ------------------------------------------------------------------------------------------------ trouble, by word of mouth

BURNT = re.compile(r"\b(?:burn|smok|scorch|sing(?:e|ed)\b|melt|on fire|flame|quemad|quema|humo|derret)", re.I)


@action("Report trouble", "Somebody saw, heard or smelled something, or you saw it in a picture. If anybody may be hurt, the red button and the emergency number come first. "
        "Station tells the right people and holds the work that cannot be trusted.",
        kind=text("What it is. The nearest one, or other. These call everybody at once: "
                  + "; ".join(f"{name}, {one['title']}" for name, one in kinds.KINDS.items() if one["level"] == "danger") + ".", True,
                  sorted(kinds.KINDS, key=lambda name: (kinds.KINDS[name]["level"] != "danger", name))), seen=text("What was seen, in one plain sentence.", True),
        part=text("Which camera, tool or place."), last_good=text("When everything was last known to be right, such as 2026-12-24T21:40. Work after it is held."),
        by=text("Who saw it. Leave it out when you saw it yourself."))
def report(root, now, kind, seen, part=None, last_good=None, by=None):
    if kind == "noise_or_smell" and BURNT.search(seen):      # a melting cable is no odd noise
        kind = "smoke_or_fire"
    danger = kinds.KINDS[kind]["level"] == "danger"          # a second report of an injury may be a second person: it calls again
    good = _last_good(last_good, now) if last_good else None
    unread = [f'"{words(last_good, 60)}" is no moment that has passed, so work from before this report is not held. Tell the operator.'] * bool(last_good and not good)
    told = ["The watch tells people within seconds." if _running(root, now) else
            "THE WATCH IS NOT RUNNING, so nobody is told by it. Call them yourself, and start it: ./fullshift watch"]
    for one in incidents.every(root, still_open=True) if not danger else ():
        if one["kind"] == kind and one["part"] == part:
            if one["fixed"]:                                 # it was said to be over, and here it is again: that calls people
                incidents.add(root, one["id"], "seen again", now, who=_who(by), by=by or "agent", kind=kind, part=part, seen=seen, last_good=good,
                              trouble=True)
                return "\n".join([f"This is {one['id']}, which was said to be fixed. So it is not, and people are called again.", *unread, *told])
            incidents.add(root, one["id"], "note", now, who=_who(by), by=by or "agent", text=seen)
            return f"This is already open as {one['id']}. Your words are added to it."
    try:
        name = incidents.open_incident(root, kind, now, seen, part=part, last_good=good, by=by or "agent", who=_who(by),
                                       shows=_shows(root, kind))
    except OSError as problem:
        raise ValueError(f"THIS COULD NOT BE SAVED, so Station calls nobody ({words(problem, 100)}). "
                         + ("Call the emergency number and the operator yourself, now." if danger else "Tell the operator yourself, now.")) from None
    first = kinds.KINDS[kind]
    return "\n".join([f"Opened {name}.", *unread, "What to do: " + first["do"], "Careful: " + first["dont"], *told])


def _last_good(said, now):
    """When all was last right, the way people say it: 2026-12-24T21:40, or 21:40 and 9:40 pm for the latest one that has passed.
    None when it cannot be told: no report ever waits for it."""
    found = re.fullmatch(r"\s*([01]?\d|2[0-3])(?:[:.]([0-5]\d))?\s*([ap]m)?\s*", said.lower())
    if found and (found[2] or found[3]):
        hour = int(found[1]) % 12 + 12 * (found[3] == "pm") if found[3] else int(found[1])
        at = now.astimezone().replace(hour=hour, minute=int(found[2] or 0), second=0, microsecond=0)
        return at if at <= now else at - timedelta(days=1)
    at = common.dated(said)
    return at if at and at <= now else None


def _shows(root, kind):
    """What this station can prove of a trouble, as the watch works it out. None, which asks for everything, when that cannot be told."""
    with contextlib.suppress(Exception):                     # whatever is wrong with the settings, the report goes on
        listed, feeds, box = cameras.load(root), {one["from"] for one in sources.load(root)}, (root / "outbox").is_dir()
        # Lines about units are no word about how the robot is. Before the watch has ever looked, nobody knows which they are.
        kept = (common.read(root / "watch" / "state.json") or {}).get("feeds")
        heard = bool(kept.get("voices")) if kept else box
        units = (root / "attempts.csv").is_file() or any((root / "records").glob("*/record.json"))
        can = proof.able(listed, heard or bool(feeds & set(robots.READERS)), box or units or bool(feeds & set(sources.ADAPTERS)))
        # A camera that rides on the arm cannot say whether the bench stands where it stood.
        return can if kind != "bench_moved" or any(one["mount"] == "fixed" and one.get("marks") for one in listed) else can - {"same view"}


def _running(root, now):
    seen = common.read(root / "watch" / "now.json") or {}
    age = since(seen.get("at"), now)
    return age is not None and age <= 180


@action("What you think is behind it", "Your own reading of one incident after looking at its pictures and facts. It is written down as an agent's reading. It proves nothing and closes nothing.",
        cause=text("The likeliest cause, or \"cannot tell\".", True), why=text("What you saw that says so.", True),
        sure=text("How it is known.", True, oncall.SURE), incident=INCIDENT, next_look=text("The one look that would settle it."), by=text("The person whose reading it is, when it is a person's."))
def cause(root, now, cause, why, sure, incident=None, next_look=None, by=None):
    one = _incident(root, incident)
    incidents.add(root, one["id"], "looked", now, who=_who(by), by=by or "agent", cause=cause, why=why, basis=sure,
                  next_look=next_look or "")
    return f"Written down for {one['id']}." + (
        f" It is kept as an agent's reading: {words(by, 40)} is no person's name." if by and _who(by) == "agent" else "")


@action("What a person says about it", "Somebody has it, cannot come, says it is fixed, or adds something. Fixed is a claim: from then on Station looks for fresh proof by itself.",
        word=text("What they said.", True, ("mine", "cannot", "fixed", "note")), by=BY, incident=INCIDENT, says=text("Their words: what they did, or what they saw."))
def answer(root, now, word, by, incident=None, says=None):
    one, who = _incident(root, incident), people.named(_book(root), by)
    event, more = {"mine": ("has it", {"person": who}), "cannot": ("cannot", {"person": who}),
                   "fixed": ("fixed", {"what": says or "They say it is fixed.", "person": who}),
                   "note": ("note", {"text": says or ""})}[word]
    after = incidents.add(root, one["id"], event, now, who="person", by=by, **more)
    return f"{incidents.line(after, now)}.\n{_what_next(after, root)}"


@action("A person confirms what no camera can", "One thing on an incident's list that only a person can show, such as that the area is clear or that stock is there. They must have looked.", decides=True,
        check=text("Which one, as the incident lists it.", True, [name for name in kinds.CHECKS if name not in proof.PROOFS]), by=BY,
        says=text("What they looked at and what they found.", True), incident=INCIDENT, passed=yes("false when it is not right. All proofs then start again. True if left out."))
def confirm(root, now, check, by, says, incident=None, passed=True):
    after = incidents.add(root, _incident(root, incident)["id"], "check", now, who="person", by=by, check=check, passed=passed, says=says)
    return f"{incidents.line(after, now)}.\n{_what_next(after, root)}"


@action("Work may count again", "A person decides that this trouble is over and that work counts again. Only once everything on its list is shown. It does not start the robot: that is done at the robot.",
        decides=True, by=BY, incident=INCIDENT)
def release(root, now, by, incident=None):
    after = incidents.add(root, _incident(root, incident)["id"], "released", now, who="person", by=by, person=by)
    return f"{incidents.line(after, now)}. Starting the robot again is done at the robot, the usual way."


@action("It was nothing", "A person decides that there was no trouble at all. Work that was held for it counts again.", decides=True, by=BY, why=text("How they know.", True), incident=INCIDENT)
def false_alarm(root, now, by, why, incident=None):
    after = incidents.add(root, _incident(root, incident)["id"], "false alarm", now, who="person", by=by, person=by, why=why)
    return f"{incidents.line(after, now)}."


# ------------------------------------------------------------------------------------------------ the day's work

@action("I stepped in", "Somebody helps the robot: clears, moves, resets, or steers it from afar. Say it when it begins and again when it ends. Without it Station cannot say which units the robot did alone.",
        on=yes("true when it begins, false when it ends. True if left out."), where=text("Where the help came from.", False, ("at the robot", "remote")), by=text("Who."),
        what=text("What was done."))
def stepped_in(root, now, on=True, where="at the robot", by=None, what=None):
    last = (common.lines(root / "watch" / "help.jsonl") or [{}])[-1]
    if bool(last.get("on")) == on:
        raise ValueError("Help is already written down as going on. Say when it ends: stepped_in on=false" if on else "Nobody was written down as helping.")
    common.append(root / "watch" / "help.jsonl", {"at": stamp(now), "on": on, "where": where, "by": words(by or "", 60) or None, "what": words(what or "") or None})
    return "Written down. Say when it ends: stepped_in on=false" if on else f"Written down: {spoken(since(last['at'], now))} of help."


@action("A check done by hand", "One of the checks that only a person can make is done. The list says what each one is.", decides=True,
        check=text("Which one.", True, list(rounds.REPORTABLE)), by=BY, says=text("What was found."), passed=yes("false when something was wrong. Optional stop reports need an explicit result."))
def done(root, now, check, by, says="", passed=None):
    if passed is None and check == "stop button":            # whether it stops a robot is never taken for granted
        raise ValueError("Did everything stop? Say passed=true or passed=false, as that person saw it.")
    passed = passed is not False
    rounds.by_hand(root, now, check, rounds.PASSED if passed else rounds.FAILED, by, says)
    out = f"Written down: {check}, " + ("passed." if passed else "failed.")
    if not passed:
        out += " Report what is wrong as trouble too, so that the right people hear of it: `report`."
    left = rounds.due(root, now)
    return out + (f"\nStill due: {', '.join(left)}." if left else "\nNothing else is due.")


@action("A planned stop", "A break, a clean, a delivery: written down before it begins, it is not counted against the robot and nobody is called for it. A day at most.",
        decides=True, minutes=number("How long it will take.", True), why=text("What for.", True), by=BY, start=text("When it begins, such as 2026-12-24T12:00. Now, if left out."))
def pause(root, now, minutes, why, by, start=None):
    first = moment(start) if start else now
    rounds.plan_stop(root, now, first, first + timedelta(minutes=minutes), why, by)
    last = first + timedelta(minutes=minutes)
    return f"Planned: {first.astimezone():%A %d %B} {clock(first)} to {last.astimezone():%A %d %B} {clock(last)}. Trouble is still written down in that time, and danger still calls everybody."


@action("Something was changed", "New software, model, tool, camera, table or light. Each change starts a new setup with its own number, so that before and after can be compared.",
        part=text("What changed: " + ", ".join(setups.PARTS) + ". Add which one, such as \"camera side\".", True), to=text("What it is now, such as a version.", True),
        by=text("Who changed it."), why=text("Why."))
def changed(root, now, part, to, by=None, why=None):
    new = setups.change(root, now, {part: to}, by or "agent", why)
    return f"Setup {new['id']} from now on. {setups.says(new)}\nRun one unit and check it before you leave: a change is only finished once a unit has come out right." if new else "That is what was written down already."


@action("Took over the shift", "The next person has read the shift sheet. Until then a handover has been written, not given.", by=BY, note=text("Anything they add."))
def took_over(root, now, by, note=""):
    folders = [folder for folder in sorted((root / "shifts").glob("*"), reverse=True) if list(folder.glob("sheet-*.json"))]
    if not folders:
        raise ValueError("There is no shift sheet to take over yet.")
    rounds.take_over(root, folders[0].name, now, by, note)
    return f"{words(by, 60)} has taken over the shift of {folders[0].name}."


# ------------------------------------------------------------------------------------------------ cameras

@action("Look now", "A fresh picture from one camera or from all, beside the view that was approved for it. With keep, the picture is put aside for `approve_view`.",
        camera=text("Which one. All of them, if left out."), keep=yes("Put this picture aside for approving the view. Take four to eight, with the arm in a different place in each."))
def look(root, now, camera=None, keep=False):
    listed = [one for one in cameras.load(root) if camera in (None, one["id"])]
    if not listed:
        raise ValueError(f"There is no camera called {words(camera, 60)}." if camera else "No camera is set up here. Station works without one: see `layout`.")
    out, shown, results = [], [], {}

    def take(one):
        try:
            shot = cameras.take(one, root, now)
            results[one["id"]] = shot["data"], cameras.outdated(one, shot, now)
        except Exception as problem:
            results[one["id"]] = words(problem, 200) or type(problem).__name__
    threads = [threading.Thread(target=take, args=(one,), daemon=True) for one in listed]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(22)
    for one in listed:
        got = results.get(one["id"], "It took too long.")
        if isinstance(got, str):
            out.append(f"{one['id']}: no picture. {got}")
            continue
        got, old = got
        suffix = ".png" if got.startswith(b"\x89PNG") else ".jpg"
        aside = root / "watch" / "aside" / one["id"]
        aside.mkdir(parents=True, exist_ok=True)
        for before in aside.glob("now.*"):
            before.unlink()
        path = aside / f"now{suffix}"
        path.write_bytes(got)
        shown.append({"path": str(path), "label": f"{one['id']}, " + ("not now: an old picture" if old else "now")})
        if keep and not old:
            (aside / f"{now.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}{suffix}").write_bytes(got)
        listed_ = [path.name for path in _put_aside(aside, now)]
        count = len(listed_)
        if count:
            sheet_ = aside / "look-at-these.html"
            sheet_.write_text(f"<!doctype html><meta charset=utf-8><title>{one['id']}</title><body style='font:16px sans-serif;margin:24px'><h1>Camera {one['id']}</h1>"
                              "<p>Is the whole work area in every picture, sharp and lit, with nothing in the way? Then say so to your agent, with your name.</p>"
                              + "".join(f"<img src='{name}' style='width:46%;margin:0 1% 12px 0' alt='{name}'>" for name in listed_), encoding="utf-8")
        held, why = cameras.approved(root, one)
        if old:
            out.append(f"{one['id']}: {old}")
        out.append(f"{one['id']} ({one['view']}): " + (f"approved {clock(held['approved'])} by {held['by']}." if held else f"{why}.") + (f" {count} put aside for approving. The person can see them all by opening {sheet_.resolve().as_uri()}" if count else ""))
        if held and len(listed) <= 3:
            best = next(iter(sorted(held["place"].glob("1.*"))), held["place"] / "plate.png")
            shown.append({"path": str(best), "label": f"{one['id']}, as it was approved {clock(held['approved'])}"})
    return {"text": "\n".join(out), "pictures": shown}


def _put_aside(folder, now):
    """The pictures put aside in the last half hour, twelve at most, oldest first. The others go: the camera may have hung otherwise."""
    kept = sorted(folder.glob("[0-9]*"))
    begin = f"{now.astimezone(timezone.utc) - timedelta(minutes=30):%Y%m%dT%H%M%SZ}"
    new = [path for path in kept if path.stem >= begin][-12:]
    for path in set(kept) - set(new):
        path.unlink()
    return new


@action("Approve what a camera shows", "A person has looked at the picture and says that this is how it must look: the whole work area, sharp, lit, nothing in the way. From then on Station notices when it moves. "
        "It uses the pictures put aside with look keep=true, or takes one now.", decides=True, camera=text("Which one.", True), by=BY,
        pose=text("For a camera that rides on the robot: the named pose the robot was parked in, when its software reports it."))
def approve_view(root, now, camera, by, pose=None):
    aside = root / "watch" / "aside" / common.plain_id(camera)
    one = next((each for each in cameras.load(root) if each["id"] == camera), None)
    if not one:
        raise ValueError(f"There is no camera called {words(camera, 60)}.")
    kept = _put_aside(aside, now)
    if not kept:
        shot = cameras.take(one, root, now)
        old = cameras.outdated(one, shot, now)
        if old:
            raise ValueError(f"{old} So nobody can see how it looks now. Let the robot's software save a new one, and approve it then.")
    said = cameras.approve(root, camera, kept or [shot["data"]], now, by, pose)
    for path in [*kept, *aside.glob("look-at-these.html")]:
        path.unlink()
    setups.change(root, now, {f"camera {camera}": f"view approved {stamp(now)[:16]}"}, by, "a view was approved")
    able = next(each for each in cameras.watchable(cameras.load(root)) if each["camera"] == camera)
    return f"Approved by {words(by, 60)}.\nStation will notice: {able['can']}\nIt will not: {able['cannot']}" + (f"\nBetter: {said['hint']}" if said["hint"] else "")


@action("An alignment measured elsewhere", "The robot maker's own calibration check, or anybody's, gave a number for how far a camera is off. Station keeps it, with who measured it, and holds work when it is over its limit.",
        camera=text("Which camera.", True), value=number("How far it is off.", True), limit=number("The limit that the maker gives.", True), unit=text("Such as mm, px or degrees.", True), by=text("Who or what measured it.", True))
def measured(root, now, camera, value, limit, unit, by):
    one = next((each for each in cameras.load(root) if each["id"] == camera), None)
    if not one:
        raise ValueError(f"There is no camera called {words(camera, 60)}.")
    return cameras.measured(root, one, now, value, limit, unit, by)["signals"][0]["seen"]


@action("Which cameras this job wants", "The recommended cameras for the job, what is missing here, what can stand in for it, and which numbers this station cannot know. Read it before anybody travels.", reads=True,
        job=text("The job file's name, or the work in a few words, such as \"pack orders into mailers\". The job this station is set up for, if left out."))
def layout(root, now, job=None):
    old = station(root)
    name = job or ((old.latest_station() or {}).get("job") or {}).get("id")
    card = old.job_called(name) if name in old.jobs() else {"title": words(job or "", 300)}
    listed = cameras.load(root)
    site = common.read(root / "watch" / "site.json", {}) or {}
    feeds = sources.load(root)
    said = layouts.advise(layouts.work_of(card), listed, robot_state=any(one["from"] in robots.READERS for one in feeds) or (root / "outbox").is_dir(),
                          tries=any(one["from"] in sources.ADAPTERS for one in feeds) or (root / "outbox").is_dir() or (root / "attempts.csv").is_file(),
                          helped=bool(site.get("help_recorded")) or (root / "watch" / "help.jsonl").is_file(), instead=site.get("settled_by") or ())
    seen = [f"{one['camera']}: Station will notice: {one['can']} It will not: {one['cannot']}" for one in cameras.watchable(listed)]
    return "\n".join(said["says"] + ([""] + seen if seen else []))


# ------------------------------------------------------------------------------------------------ setting up

SITE = {"hours": 'when shifts are, such as "mon-fri 22:00-06:00" or "always"', "breaks": 'planned breaks, such as "02:00-02:30"', "closed": 'days without work, such as ["2026-12-25"]',
        "visits": "when a visitor may come in, written like hours", "notice_min": "minutes of notice the site wants before a visit", "travel_min": "minutes the operator needs to get there",
        "escort": "true when a visitor may not walk in alone", "units_needed": "good units the site needs each shift", "help_recorded": "true when every time somebody helps is written down",
        "ready_min": "minutes before a shift that its first check begins", "robot": "what people on site call the robot", "language": "en or es, for messages to this station's own screen", "line": "how the edge nobody may cross looks, such as \"the yellow line\"",
        "emergency": "the emergency number at this site", "settled_by": f"how a unit is known to be good without a camera, any of {', '.join(layouts.INSTEAD)}",
        "stop_by": "the time by which the setup day must end, such as 17:00", "standing": "true when the robot already stands where it will work"}
PARTS = ("site", "camera", "source", "person", "agent")


def _site(new):
    strange = set(new) - set(SITE)
    if strange:
        raise ValueError(f"{', '.join(sorted(strange))} means nothing here. The site takes: {', '.join(SITE)}.")
    for key, value in new.items():
        says = rounds.wrong(key, value)
        if says:
            raise ValueError(says)
    return new


def _book(root):
    try:
        return people.load(root)
    except ValueError:
        return {"people": []}


HELP = {
    "site": lambda: ["The site, as one { }. Leave out what nobody knows.", *(f"  {key}: {what}" for key, what in SITE.items())],
    "camera": lambda: [
        'One camera: {"id": "overhead", "view": "overhead", "mount": "fixed", "picture": {...}}', "  mount: fixed, arm (it rides on the arm or gripper), moving (on a mobile base or head), unknown",
        "  picture, where Station finds a fresh one. The best is a picture that the robot's own software saves anyway:",
        '    {"from": "file", "path": "/full/path/latest.jpg"}   one file that is written again and again',
        '    {"from": "newest", "folder": "/full/path", "match": "*.jpg"}   the newest file in a folder',
        '    {"from": "url", "address": "http://192.168.0.20/snapshot.jpg", "secret": "name of a kept login"}   a network camera',
        '    {"from": "stream", "address": "rtsp://192.168.0.20/live"}   needs ffmpeg on this computer',
        '    {"from": "device", "device": "/dev/video0"}   only for a camera the robot does not use: most let only one program in',
        "  late_s: how old a picture may be. needed: does this job rely on it. robot_steers_by_it: does the robot's model see through it. area: where the work is, [left, top, right, bottom] from 0 to 1"],
    "source": lambda: ['What to read from the robot. One entry: {"id": "arm", "from": "ur", "host": "192.168.0.10"}. Reading is all it does.', "  Controllers on the network:",
                       *(f"    {name}: {one['title']}" + (f". Also needs: {', '.join(one['needs'])}" if one["needs"] else "") for name, one in robots.READERS.items()),
                       "  What the robot's software already saves: " + ", ".join(name for name in sources.ADAPTERS if name != "outbox") + '. Example: {"id": "runs", "from": "lerobot", "path": "/full/path"}',
                       '  Any log with a line for each finished attempt: {"id": "line", "from": "table", "path": "/full/path/cycles.csv", "columns": {"attempt": "Cycle", '
                       '"ended": "Time"}}. When its counter begins again every day, add "each_day": true.',
                       '  The robot\'s program runs on another computer: let it write its lines to a shared folder, and save {"id": "cell", "from": "outbox", "path": "/shared/robot.jsonl"}',
                       "  Anything else writes one line to Station's outbox: `robot_line` gives the lines to paste. " + "Robots known to need that: " + ", ".join(name for name in robots.OTHERS if name != "other")],
    "person": lambda: ['One person: {"id": "sam", "name": "Sam", "roles": ["operator"], "hours": "always", "channels": [{"by": "ntfy"}]}',
                       "  roles: " + "; ".join(f"{name}, {what}" for name, what in people.ROLES.items()), "  may, what the site lets them do: " + ", ".join(people.MAY), "  language: en or es",
                       "  channels:", *(f"    {name}: {one['title']}. {one['how']}" + (" Needs: " + ", ".join(need["field"] + (" (a kept key)" if need["secret"] else "") for need in one["needs"] if not need["optional"]) if one["needs"] else "")
                                        for name, one in channels.CHANNELS.items() if name not in ("screen", "ping")),
                       "  A key is never typed into a chat: the person runs ./fullshift secret NAME WHERE at this computer, where WHERE is the only address it may be sent to (leave it out for a key that names no address), and NAME goes in the settings."],
    "agent": lambda: [f'The agent on call: {{"agent": one of {", ".join(oncall.AGENTS)}, "minutes": 4, "usd": 1.0, "a_day": 40, "checks_units": false, "units_a_day": 200}}',
                      "  It is started by the watch when there is something to look at. It can read what it is given and answer, and nothing else.",
                      "  checks_units: also answer every finished unit from pictures that the watch takes when it begins and ends. It starts once the station is ready for work.",
                      "  other: a command of your own, only from the FULLSHIFT_AGENT setting of this computer, never from this folder."],
}


@action("The settings", "What is set up now, and what each part can hold, with examples: site, camera, source (the robot), person, agent.", reads=True, part=text("Which part.", True, PARTS))
def settings(root, now, part):
    shown = {"site": lambda: common.read(root / "watch" / "site.json", {}), "agent": lambda: common.read(root / "watch" / "agent.json"),
             "camera": lambda: cameras.load(root), "source": lambda: sources.load(root),
             "person": lambda: [dict(one, channels=[{"by": way["by"]} for way in one.get("channels", [])]) for one in _book(root)["people"]]}[part]()
    wrong = people.check(root) if part == "person" and (root / "watch" / "people.json").is_file() else []
    typed = [f"  {IN_A_FILE}"] if os.name == "nt" else []
    return "\n".join(["Now: " + (json.dumps(shown, ensure_ascii=False) if shown else "nothing yet"), *(f"Not right: {one}" for one in wrong), "",
                      *HELP[part](), *typed])


@action("Save a setting", "Save the site, one camera, one source, one person or the agent, as JSON in the shape that `settings` shows. One with the same id is replaced. It says at once what is wrong. "
        "Only what the person at this station asked for: a setting decides who is called at night.",
        decides=True, part=text("Which part.", True, PARTS), value=text("The setting, as one JSON { }.", True))
def save(root, now, part, value):
    try:
        new = common.parse(value)
    except ValueError as problem:
        raise ValueError(f"That is not whole JSON: {problem}. {IN_A_FILE}") from None
    if not isinstance(new, dict):
        raise ValueError("Give one { }.")
    if part == "site":
        with common.changing(root):
            before = common.read(root / "watch" / "site.json", {}) or {}
            kept = {key: value for key, value in dict(before, **new).items() if value is not None}
            common.write(root / "watch" / "site.json", _site(kept))
        at = rounds.shift_at(kept, now)
        coming = at["start"] if at["state"] != "off" else rounds.next_shift(kept, now)
        return "Saved." + (f" {'A shift is on. It began' if at['state'] == 'on' else 'The next shift begins'} {coming.astimezone():%A} {clock(coming)}." if coming else " No shift begins in the next days.")
    if part == "camera":
        way = cameras.checked(new)["picture"]
        refused = cameras.controller(root, way["address"], True) if "address" in way else None
        if refused:
            raise ValueError(refused)
        with common.changing(root):
            cameras.save(root, [one for one in cameras.load(root) if one.get("id") != new.get("id")] + [new])
        return f"Saved. Now look at it: look camera={new['id']}"
    if part == "source":
        tried = sources.test(new, now, root)
        with common.changing(root):                          # as it was written: the entry that is put right here may be what spoils the list
            others = [one for one in common.read(root / "watch" / "sources.json", []) if not isinstance(one, dict) or one.get("id") != new.get("id")]
            sources.save(root, others + [new], now)
        return ("Saved. It reads: " if tried["ok"] else "Saved, but it does not read yet: ") + tried["says"]
    if part == "agent":
        before = common.read(root / "watch" / "agent.json")
        common.write(root / "watch" / "agent.json", new)
        try:
            chosen = oncall.settings(root)
        except ValueError:
            common.write(root / "watch" / "agent.json", before)
            raise
        return f"Saved: {chosen['agent']}. The watch tries it within a few seconds, and says here if it cannot run: now"
    return _save_person(root, now, new)


def _save_person(root, now, new):
    with common.changing(root):
        old, told = _put_person(root, new)
    if people.moved(root, old, new, now):
        told.append("They were told of this change where they were reached until now.")
    return "\n".join(["Saved.", *told, f"Now send them a test alert, with their phone locked and on silent: test_call person={new['id']}"])


def _put_person(root, new):
    """Put one person on the list: (as they were before, what to tell whoever saved them). `new` is completed in place."""
    book, told = _book(root), []
    if book.get("problem"):
        raise ValueError(book["problem"])                    # saving over a damaged list would lose the others on it
    for field in ("drilled", "drilled_on"):                  # only an answered test alert writes these
        new.pop(field, None)
    for way in new.get("channels") or []:                    # a private name nobody has to invent, and nobody can guess
        if isinstance(way, dict) and way.get("by") == "ntfy":
            old = next((each for one in book["people"] if one["id"] == new.get("id") for each in one.get("channels", []) if each["by"] == "ntfy"), {})
            kept = common.read(root / "watch" / "secrets.json", {}) or {}
            for field in ("topic", "answers"):
                made = f"ntfy-{common.plain_id(new.get('id'))}-{field}"
                if way.get(field) not in (None, "", made, old.get(field)):      # another name would send, or read out, somebody else's key
                    raise ValueError(f'Leave "{field}" out: Station makes a private name for it.')
                way[field] = way.get(field) or old.get(field) or made
                if way[field] == made and made not in kept:
                    people.keep_secret(root, made, people.private_name())
            topic = (common.read(root / "watch" / "secrets.json", {}) or {}).get(way["topic"]) if way["topic"].startswith("ntfy-") else "the one they have"
            told.append(f"On their phone: install the ntfy app, press +, and type this name exactly: {topic}\nWhoever knows that name can read the messages, so show it only to them.")
    old = next((one for one in book["people"] if one["id"] == new.get("id")), {})
    ways = [way for way in old.get("channels") or [] if way["by"] == old.get("drilled_on", way["by"])]
    same = bool(ways) and all(way in (new.get("channels") or []) for way in ways)      # what they answered on is still set up as it was
    keep = ("agreed", "drilled", "drilled_on") if same else ("agreed",)
    for key, value in {"hours": "always", "roles": ["operator"], **{key: old[key] for key in keep if key in old}}.items():
        new.setdefault(key, value)
    people.save(root, dict(book, people=[one for one in book["people"] if one["id"] != new.get("id")] + [new]))
    return old, told


@action("Remove a setting", "Take one camera, source or person off the list. What was recorded stays.", decides=True, part=text("Which part.", True, ("camera", "source", "person")), id=text("Its id.", True))
def remove(root, now, part, id):
    lists = {"camera": lambda: cameras.load(root), "source": lambda: sources.load(root), "person": lambda: people.load(root)["people"]}
    with common.changing(root):
        listed = lists[part]()
        left = [one for one in listed if one["id"] != id]
        if len(left) == len(listed):
            raise ValueError(f"There is no {part} called {words(id, 60)}.")
        if part == "camera":
            cameras.save(root, left)
        elif part == "source":
            sources.save(root, left, now)
        else:
            people.save(root, dict(people.load(root), people=left))
    if part == "person":
        people.moved(root, next(one for one in listed if one["id"] == id), None, now)
    return f"{id} is off the list."


@action("Test alert", "Send one person a test alert the way a real one would come. They count as reachable once they have answered it.", decides=True, person=text("Their id.", True))
def test_call(root, now, person):
    said = people.drill(root, person, now)
    if not said["sent"]:
        raise ValueError(f"Nothing could be sent to {person}. {said['why']}")
    return f"Sent by {channels.CHANNELS[said['channel']]['title']}. Ask them to press the button. " + (
        "Then look: now" if _running(root, now) else "The watch takes in the answer, and it is not running. Start it: ./fullshift watch")


@action("Lines for the robot's own program", "A few lines to paste into the robot's software, so that it writes down when a unit begins and ends. They only write to a file and can never stop the robot. "
        "When that program runs on another computer, see `settings source` for how Station reads it there.", reads=True,
        kind=text("What the program is written in.", True, list(outbox.HOW)))
def robot_line(root, now, kind):
    return outbox.how(kind, root)


@action("Is everything in order?", "Goes through the whole station and this computer: settings, cameras, robot, people, agent, website, disk, sleep. Says what is wrong and how to put it right.", reads=True)
def doctor(root, now):
    import checkup
    return checkup.says(checkup.run(root, now))


# ------------------------------------------------------------------------------------------------ the older half, for agents without a terminal

@action("How to do this work", "Station's own instructions for agents: setting up, checking an attempt, the first day, running every day. Read this first.", reads=True,
        part=text("A heading to read alone. All headings, if left out."))
def guide(root, now, part=None):
    whole = (HERE / "SKILL.md").read_text(encoding="utf-8")
    pieces = re.split(r"(?m)^(?=## )", whole.split("---", 2)[-1])
    names = [piece.splitlines()[0][3:] for piece in pieces[1:]]
    if part is None:
        return pieces[0].strip() + "\n\nHeadings to read next: " + "; ".join(names)
    found = [piece for piece, name in zip(pieces[1:], names) if words(part, 80).lower() in name.lower()]
    if not found:
        raise ValueError(f"No heading like that. There are: {'; '.join(names)}.")
    return found[0]


@action("The jobs", "The jobs written down here: what to do, what counts as one unit, what proves it, what does not count.", reads=True)
def jobs(root, now):
    old = station(root)
    return json.dumps({name: old.job_called(name) for name in old.jobs()}, ensure_ascii=False, indent=1)


def _older(root, command, value):
    try:
        given = common.parse(value)
    except ValueError as problem:
        raise ValueError(f"That is not whole JSON: {problem}.") from None
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        getattr(station(root), command)(given)
    return out.getvalue()


@action("Save a look at the station", "Save what the station shows right now and whether it is ready, in the shape that `guide part=\"Setting up\"` shows.", value=text("The look, as one JSON { }.", True))
def save_look(root, now, value):
    return _older(root, "station", value)


@action("Save the answer for one attempt", "Delivered, not delivered or cannot tell, with the pictures it rests on, in the shape that `guide part=\"Checking an attempt\"` shows.", value=text("The answer, as one JSON { }.", True))
def save_answer(root, now, value):
    with contextlib.suppress(ValueError):                    # what is not whole is refused below, with why
        given = common.parse(value)
        if isinstance(given, dict) and given.get("settled_by") == "person":
            person(given.get("checked_by"))
    return _older(root, "record", value)


def _damaged(old):
    return f"\n\n{old.left_out()}" if old.UNREADABLE else ""


@action("What has an answer, and what waits for one", "Every checked attempt with its record's name, which `decide` asks for, and the attempts that ended and have no answer yet.", reads=True)
def checked(root, now):
    out = io.StringIO()
    old = station(root)
    with contextlib.redirect_stdout(out):
        old.checked()
    answered, ended = {str(one.get("attempt")) for one in old.everything(with_days=False)[0]}, {}
    with contextlib.suppress(ValueError, OSError):           # a damaged setting is told by `now` and `doctor`; the answers are still there
        memory = (common.read(root / "watch" / "state.json", {}) or {}).get("sources") or {}
        ended = {name: one for name, one in sources.attempts(root, memory).items() if one.get("ended") and name not in answered}
    waiting = sorted(ended, key=lambda name: ended[name]["ended"])
    said = out.getvalue().rstrip() + _damaged(old)
    return said + (f"\n\nEnded, and no answer yet ({len(waiting)}): {', '.join(waiting[-40:])}" + (" and earlier ones" if len(waiting) > 40 else "") + "." if waiting else "")


@action("A person settles one unit", "The final word of a person who looked at the unit or its pictures. `checked` lists the records.", decides=True, record=text("The record's name.", True),
        decision=text("What they decided.", True, ("delivered", "not delivered")), by=BY, why=text("What they saw.", True))
def decide(root, now, record, decision, by, why):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        station(root).decide([record, decision, why], by)
    return out.getvalue()


@action("The count", "Units per day and job: attempts, delivered, not delivered, waiting for a person.", reads=True)
def count(root, now):
    old = station(root)
    return json.dumps(old.tally(), ensure_ascii=False, indent=1) + _damaged(old)


# ------------------------------------------------------------------------------------------------ three ways in

def person(by):
    """The name of whoever said it. The usual names of agents are refused, and so is no name. That is a reminder and no proof:
    Station cannot know who is speaking, so whoever calls this answers for having asked that person."""
    by = words(by or "", 60)
    if not common.is_person(by):
        raise ValueError("This needs the name of the person who said it. Ask them. An agent never says it for them.")
    return by


def do(root, name, fields=None, now=None):
    """Run one action. The fields are checked the same way for everybody."""
    from agent_link import checked
    name = str(name).replace("-", "_")
    if name not in ACTIONS:
        raise ValueError(f"There is no {words(name, 40)}. There are: {', '.join(ACTIONS)}.")
    good, wrong = checked(ACTIONS[name], fields or {})
    if wrong:
        raise ValueError(" ".join(wrong))
    if ACTIONS[name]["input"].get("by") is BY:
        good["by"] = person(good["by"])
    return ACTIONS[name]["run"](Path(root), now or common.utcnow(), **good)


def tools(root):
    return [dict(one, run=lambda given, name=name: do(root, name, given)) for name, one in ACTIONS.items()]


def _kinds():
    return [f"  {name:<22} {one['title']}" + ("  (calls everybody at once)" if one["level"] == "danger" else "")
            for name, one in sorted(kinds.KINDS.items(), key=lambda each: (kinds.LEVELS.index(each[1]["level"]), each[0]))]


IN_A_FILE = ("Some shells, such as the PowerShell of Windows, take the quotes out of a { }. Put it in a file and give the name of "
             "the file: save site site.txt")


def main(root, name, rest):
    """./fullshift NAME value value field=value. A value of - is read from standard input."""
    one = ACTIONS[name.replace("-", "_")]
    order, given, bare = list(one["input"]), {}, None
    if {"-h", "--help"} & set(rest):
        print(f"{one['title']}. {one['description']}\n" + "\n".join(
            f"  {field}{'' if spec.get('required') else ' (may be left out)'}: {spec['description']}" + (f" One of: {', '.join(spec['enum'])}." if "enum" in spec and len(spec["enum"]) < 20 else "")
            for field, spec in one["input"].items()))
        if name == "report":
            print("\n".join(_kinds()))
        return
    rest = list(rest)
    while rest:
        word = rest.pop(0)
        flag = word.lstrip("-").replace("-", "_").lower()
        if one["input"].get(flag, {}).get("type") == "boolean":              # the bare word says yes
            given[flag] = True
            continue
        field, equals, value = word.partition("=")
        if re.fullmatch(r"--[A-Za-z][\w-]*", field):         # --by "Ana Silva" means by="Ana Silva", and is nobody's name
            field = field[2:].replace("-", "_").lower()
            if field not in order and f"{field}_" not in order:
                raise ValueError(f"There is no {words(word, 40)}. {name} takes: {', '.join(order) or 'nothing'}.")
            if not equals and not rest:
                raise ValueError(f"{field} needs a value: {field}=...")
            equals, value = "=", value if equals else rest.pop(0)
        if name == "save" and given.get("part") == "site" and equals and field in SITE:       # no quotes that a shell could take out
            value = {"true": True, "false": False}.get(value.lower(), [one.strip() for one in value.split(",")] if field == "settled_by" else value)
            given["value"] = json.dumps({**json.loads(given.get("value") or "{}"), field: value})
            continue
        if not equals or (field not in order and f"{field}_" not in order):
            field, value = next((key for key in order if key not in given), None), word
            if bare and " " not in value:                    # or half a name would sign, and the other half be what was found
                raise ValueError(f'Put the whole name in quotes: by="{bare} {value}". When {value} is no part of the name, give it as {field or "note"}="{value}".')
            if field is None:
                raise ValueError(f"That is too much. {name} takes: {', '.join(order) or 'nothing'}."
                                 + (f" {IN_A_FILE}" if "value" in order else ""))
            bare = value if field == "by" and " " not in value.strip() else None
        field = field if field in order else f"{field}_"
        value = common.typed(sys.stdin.buffer.read()) if value == "-" else value
        if field == "value" and not value.lstrip().startswith("{") and len(value) < 1000:      # JSON in a file: no shell can spoil its quotes
            if not Path(value).is_file():
                raise ValueError(f"value is one {{ }} in JSON, or the name of a file that holds it. There is no file {words(value, 80)}. {IN_A_FILE}")
            value = common.typed(Path(value).read_bytes())
        if field == "kind" and name == "report" and value not in kinds.KINDS:
            named = [key for key, each in kinds.KINDS.items() if words(value).lower().strip(" .") == each["title"].lower()]
            if not named:
                raise ValueError(f"There is no kind {words(value, 60)}. Give the first word of one of these lines, or other:\n" + "\n".join(_kinds()))
            value = named[0]
        kind = one["input"][field]["type"]
        if kind == "boolean":
            if value.lower() not in ("true", "false", "yes", "no"):
                raise ValueError(f"{field} is true or false.")
            value = value.lower() in ("true", "yes")
        elif kind == "number":
            try:
                value = float(value)
            except ValueError:
                raise ValueError(f"{field} is a number.") from None
        given[field] = value
    said = do(root, name, given)
    if isinstance(said, dict):
        said = "\n".join([said["text"], *(f"Picture, {each['label']}: {each['path']}" for each in said["pictures"])])
    print(said)
