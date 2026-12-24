"""What the Fullshift website hears about trouble: fixed words, counts and times, and nothing else.

    packet(root, now)                     what is wrong right now, for POST /api/fleet/watch
    facts(root, start, end, now)          what one shift was made of, for the "watch" key of its report
    send_watch(root, now, pairing=None)   send the packet when it is due
    send_report(...)                      send a report, also to a website that does not know that key yet

Every word that leaves is one from the tables below, or the name of a kind of trouble from kinds.py. Nothing is passed on as it
stands in a file, so a name, a camera's id, a part, a picture or a sentence cannot slip out. What this station could not know is
null and never 0, and an old state is never sent as a new one: on the website silence says "no word from this station", which
is then true. For the same reason one damaged thing here costs its own place in the report and never the rest of it.
"""
import contextlib
import hashlib
import http.client
import re
from collections import Counter
from pathlib import Path

import cameras
import common
import fleet
import incidents
import rounds
from common import dated, moment, since, stamp
from kinds import KINDS, LEVELS

OLD = 180                    # seconds after which a state is history. The website draws the same line
MINUTE = 55                  # seconds between two packets: a little under, because a turn of the watch takes ten
SOON = 10                    # seconds, when an incident opened, moved on or closed
HOUR, DAY = 3600, 24 * 3600

# Station's words and the website's. A word that is not here is never passed on: it becomes "unknown", "other" or "cannot tell".
STATES = {"running": "running", "idle": "paused", "paused": "paused", "by hand": "by hand", "fault": "fault"}
STEPS = {"noticed": "open", "someone has it": "owned", "checking": "checking", "waiting for release": "release"}
VIEWS = {"overhead": "overhead", "side": "side", "wrist": "wrist"}
ANSWERS = {rounds.PASSED: "passed", rounds.FAILED: "failed"}
TIMES = {"working": "working", "waiting for the site": "site", "idle": "idle", "stopped": "stopped", "by hand": "by_hand",
         "planned stop": "planned", "not known": "unknown"}
CAMERA = ("trouble", "cannot tell", "fine")


# ------------------------------------------------------------------------------------------------ what is wrong right now

def packet(root, now, state=None):
    """What is true right now, or None when there is nothing true to say: no watch here, or one that has gone quiet.

    `state` is what the watch has just found. Without it, what the watch last wrote down counts."""
    root = Path(root)
    state = state or _state(root, now)
    if not state:
        return None
    at = moment(state["at"])
    return {
        "at": _ms(at),
        "until": _part(lambda: _until(root, state["shift"], state.get("stop"), at)),
        "state": _part(lambda: STATES.get(state["robot"]["state"]) if state["robot"]["fresh"] else None) or "unknown",
        "incidents": _troubles(root, at),
        "held": _part(lambda: _held(state["so far"])),
        "cameras": _cameras(root, state["cameras"], at),
        "round": _part(lambda: _round(root, state["last round"], at))}


def _state(root, now):
    """What the watch last wrote down, while that is still true."""
    state = common.read(root / "watch" / "now.json")
    return state if state and -30 <= since(state["at"], now) <= OLD else None


def _part(do, instead=None):
    """One thing that cannot be read is not known, and the website still has to hear of a fire."""
    try:
        return do()
    except (OSError, ValueError, LookupError, TypeError, AttributeError, OverflowError):
        return instead


def _ms(at):
    return int(at.timestamp() * 1000)


def _until(root, shift, stop, at):
    """Until when the website should miss this station if it falls silent: the end of the shift that is on.

    Where the next shift follows at once it is the end of that one. A computer that dies ten minutes before a change of shift, or
    before midnight at a station that never closes, would otherwise be missed by nobody."""
    if shift["state"] != "on" or stop and moment(stop["until"]) > at:
        return None
    end = moment(shift["end"])
    return _ms(_part(lambda: _follows(root, at, end)) or end)


def _follows(root, at, end):
    """When the shift ends that begins the moment this one does, or None. A site.json with a mistake in it says nothing about that."""
    site, problems = rounds.site_of(root, {})
    if problems or rounds.shift_at(site, at)["end"] != end:
        return None
    after = rounds.shift_at(site, end)
    return after["end"] if after["state"] == "on" else None


def _troubles(root, at):
    """The open incidents, the most urgent first. One with a damaged line is still trouble: then the table says how urgent it is."""
    holding, out = _part(lambda: {one["id"] for *_, one in incidents.held(root)}, ()), []
    for one in incidents.every(root, still_open=True):
        kind = KINDS[one["kind"]]
        level = one["level"] if one["level"] in LEVELS else kind["level"]
        if level != "record":
            out.append({"id": _name(one), "kind": one["kind"], "level": level, "opened": _ms(min(at, dated(one["since"]) or at)),
                        # Access may be asked for before anybody has taken it on, so there the owner decides.
                        "step": STEPS.get(one["step"]) or ("owned" if one["owner"] else "open"), "again": min(1000, one["again"]),
                        # A jam holds nothing by itself, but the stop that turned out to be part of it does.
                        "held": kind["hold"] or one["id"] in holding})
    return sorted(out, key=lambda one: (LEVELS.index(one["level"]), one["opened"]))[:20]


def _name(one):
    """Station names an incident by its time and kind. A folder named by hand may hold a person's name: only a number made from it leaves."""
    own = re.fullmatch(r"\d{8}-\d{4}-" + one["kind"].replace("_", "-") + r"(-\d+)?", one["id"])
    return one["id"] if own else hashlib.sha256(one["id"].encode()).hexdigest()[:32]


def _cameras(root, looks, at):
    listed = _part(lambda: common.read(root / "watch" / "cameras.json", []))
    damaged = not isinstance(listed, list)
    if damaged and not looks:                                # that is not "no cameras": nobody can tell
        return [{"view": "other", "state": "cannot tell"}]
    mounts = {} if damaged else {str(one.get("id")): one.get("mount") for one in listed if isinstance(one, dict)}
    seen = [{"view": VIEWS.get(cameras.kind_of_view({"view": one["view"], "mount": mounts.get(one["id"])}), "other"),
             "state": _camera(one, at)} for one in looks]
    return sorted(seen, key=lambda one: CAMERA.index(one["state"]))[:12]


def _camera(one, at):
    """The camera as its last look found it. A look that left a question open is not a camera that is fine."""
    looked = dated(one["at"])
    if not looked or not -30 <= (at - looked).total_seconds() <= OLD:
        return "cannot tell"
    if one["on"]:
        return "trouble"
    # "says" is there whenever something could not be told. "answer" knows better: a wrist camera in its place is fine,
    # although nobody can tell whether it creeps.
    return "fine" if one.get("answer") == "in place" or not one["says"] else "cannot tell"


def _held(so_far):
    """Finished units of this shift that wait because of trouble. With no unit on record nobody knows, and that is not 0."""
    facts_ = (so_far or {}).get("facts")
    return _count(facts_["held"]) if facts_ and any(facts_["units"].values()) else None


def _round(root, last, at):
    """The last round Station made itself. What a person checked by hand is written in the same file and is another thing."""
    if last and last["round"] == "by hand":
        last = next((one for one in reversed(common.lines(root / "watch" / "checks.jsonl")) if one.get("round") != "by hand"), None)
    if not last:
        return None
    answers = Counter(ANSWERS.get(one["answer"], "unknown") for one in last["items"])
    return {"at": _ms(min(at, moment(last["at"]))), **{word: answers[word] for word in ("passed", "failed", "unknown")}}


# ------------------------------------------------------------------------------------------------ what a shift was made of

def facts(root, start, end, now):
    """The "watch" key of one shift's report, or None when the watch did not keep exactly this shift.

    The shift that is on comes from what the watch says right now, a finished one from its newest sheet. The hours have to be
    the same to the second: numbers of another stretch of time beside this shift's units would be wrong in every line.
    """
    root = Path(root)
    if now < end:
        state = _state(root, now)
        so_far = state and state["so far"]
        if not so_far or (so_far["shift"], state["shift"]["end"]) != (stamp(start), stamp(end)):
            return None
        found = so_far["facts"]
    else:
        folder = root / "shifts" / f"{start.astimezone():%Y-%m-%d-%H%M}"
        numbers = [int(path.stem[6:]) for path in folder.glob("sheet-*.json") if path.stem[6:].isdecimal()]      # not "sheet-1 (copy)"
        sheet = common.read(folder / f"sheet-{max(numbers)}.json") if numbers else None
        if not sheet or (sheet["shift"], sheet["until"]) != (stamp(start), stamp(end)):
            return None
        found = sheet["facts"]
    units, seconds, step, back = found["units"], found["seconds"], found["stepped in"], found["back to work"]
    # A robot that never said anything has not "worked 0 seconds". Then none of its time is known.
    silent = seconds["not known"] and not any(seconds[state] for state in TIMES if state not in ("not known", "planned stop"))
    by_person, held = _count(units["finished by a person"]), _count(found["held"])
    if by_person is None or held is None:                    # these two cannot be sent as not known
        return None
    # While no unit is settled, "none came out right alone" would be a guess.
    settled = any(count for outcome, count in units.items() if outcome != "not settled")
    return {
        "needed": _count(found["needed"]),
        "alone": _count(units["good alone"]) if found["help known"] and settled else None,
        "by_person": by_person,
        "held": held,
        "units": sum(units.values()),                        # not sent: beside() needs it
        "help": _all(here=step["at the robot"], afar=step["from afar"], unsaid=step["not said where"],
                     seconds=sum(step["seconds"].values())) if step else None,
        "time": None if silent else _all(**{word: seconds[state] for state, word in TIMES.items()}),
        "back": _all(middle=back["middle"], longest=back["longest"], times=back["times"]) if back else None}


def beside(found, report):
    """The facts of a shift as they go out beside its count. The sheet is not made again for ever, and a unit it held may have been
    settled since: where the count has every unit of the sheet, one that is held is always one of those that wait. Where nobody checks
    units, the count has none of them, and only the sheet knows how many are held."""
    if not found or not report:
        return None
    out = dict(found)
    whole = sum(report.get(key) or 0 for key in ("delivered", "failed", "pending")) >= out.pop("units", 0)
    return dict(out, held=min(found["held"], report["pending"])) if whole else out


def _count(number):
    """A whole number the website takes, or None. One odd number must not cost the whole report."""
    return number if type(number) is int and 0 <= number <= 10_000_000 else None


def _all(**numbers):
    return numbers if all(_count(one) is not None for one in numbers.values()) else None


# ------------------------------------------------------------------------------------------------ sending

def wanted(pairing, now):
    """May a report say what the watch knows? Only when the person who paired said yes, and not to a website that just refused it."""
    if pairing.get("watch") is not True:
        return False
    refused = since(pairing.get("watch_refused"), now)
    return refused is None or not 0 <= refused < DAY


def send_report(url, token, body, endpoint, pairing, now):
    """Send a report, and return what was taken.

    A website from before the watch refuses a whole report over the one key it does not know. It then gets the same report
    without that key, and is not asked again for a day: `pairing` remembers it as "watch_refused".
    """
    plain = _without_watch(body)
    try:
        fleet.send(url, token, body, endpoint)
        return body
    except fleet.Refused as refusal:
        if refusal.status != 400 or plain == body:
            raise
    fleet.send(url, token, plain, endpoint)
    pairing["watch_refused"] = stamp(now)
    return plain


def _without_watch(body):
    out = {key: value for key, value in body.items() if key != "watch"}
    return dict(out, current=_without_watch(out["current"])) if out.get("current") else out


def send_watch(root, now, pairing=None, state=None):
    """Tell the website what is wrong right now, when that is due: about once a minute, and at once when an incident opened,
    moved on or closed. Returns True when it was sent and False when there was nothing to send yet.

    `pairing` is the connection the desktop app keeps. Without one it is the connection of ./fullshift connect in this folder.
    `state` is what the watch has just found, for when the disk is full and it could not be written down.
    A failure raises ValueError with one sentence for a person, which never holds the connection's key, and it is raised again
    on every call until a later try succeeds: waiting for the next try is not the same as being well. When it was last tried
    and what came of it stands in watch/share.json. It may wait for the network, so the watch runs it beside its turns.
    """
    root = Path(root)
    pairing = common.read(root / ".fleet.json") if pairing is None else pairing
    if not pairing or pairing.get("watch") is not True:
        return False
    body = packet(root, now, state)
    if not body:
        return False
    path = root / "watch" / "share.json"
    kept = _remembered(path)
    shows = [[one["id"], one["step"], one["level"]] for one in body["incidents"]]
    wait = HOUR if kept.get("too old") else MINUTE if shows == kept.get("shows") else SOON
    tried = dated(kept.get("tried"))
    if tried and 0 <= (now - tried).total_seconds() < wait:
        if kept.get("problem"):
            raise ValueError(kept["problem"])
        return False
    problem, too_old = None, False
    try:
        fleet.send(fleet.HOSTED, pairing.get("token"), body, "/watch")
    except fleet.Refused as refusal:
        too_old = refusal.status == 404                      # a website from before the watch. That is nobody's trouble
        if not too_old:
            problem = (f"The website did not take what the watch says (HTTP {refusal.status}). " + (
                "If this goes on, check this computer's clock and update Station." if refusal.status == 400 else
                "Station tries again in a minute."))
    except (OSError, http.client.HTTPException):
        problem = "The website could not be reached. Station tries again in a minute."
    except (ValueError, SystemExit) as refusal:              # fleet.send ends the program when a station was disconnected.
        problem = str(refusal)                               # The watch must go on: it still calls people
    told = stamp(now) if not problem and not too_old else kept.get("told")
    with contextlib.suppress(OSError):                       # with no room for this it is sent every turn, which does no harm
        common.write(path, {"tried": now.isoformat(), "told": told, "problem": problem, "too old": too_old, "shows": shows})
    if problem:
        raise ValueError(problem)
    return not too_old


def _remembered(path):
    kept = _part(lambda: common.read(path))                  # cut short by a power cut, it is simply sent once more
    return kept if isinstance(kept, dict) else {}
