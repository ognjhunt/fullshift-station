"""Who is told, when, in which words, and how their answer comes back.

The hard part is not sending a message. It is not sending one. Somebody is woken only when a named person can do something
now that changes what is true in the morning. Everything else waits for the morning, quietly.

plan() decides and sends nothing; tell() sends and decides nothing. plan() is given the clock, so whole nights are tried out
in a test. What it needs to remember is one plain dict, `memory`, kept by the caller, with no key or number in it.

The order of things, for each of the four levels in kinds.py:
    danger  everybody who could be near, on everything they have, at once, whatever the hour. Again until somebody has it.
    now     the person who can act; louder after 5 minutes; the next person after 10; somebody on the floor to look, from
            outside; after an hour without an answer the calling stops and the screen says that nobody answered.
    today   one quiet message, in that person's working hours.
    record  nobody.
Two messages for one person on one channel per incident, two loud incidents per person in 12 hours. An answer starts the
count again, because somebody who answers is not somebody who has learned to look away. Danger knows none of these limits.
"""
import re
import secrets as random_names
import unicodedata
from datetime import timedelta
from pathlib import Path

import channels
import common
from common import clock, moment, since, spoken, stamp
from kinds import KINDS

ROLES = {"operator": "runs the robot", "backup": "called when the operator does not answer", "floor": "on site during the shift",
         "facility": "keys, power, network and the building", "orders": "owns the site's order data",
         "engineer": "the robot's maker or the deployment company, from afar", "site": "the customer's contact"}
MAY = ("look", "photo", "wipe", "plug", "clear", "reset", "move camera", "repair", "accept view", "release", "stop for the day")
NEAR = {"operator", "backup", "floor", "facility", "site"}   # told of danger; an engineer far away cannot help and is not
HERE = "station"                                             # the "person" that stands for this computer's own screen and sound

# Minutes, except budget. people.json may change these under "timers". Danger never waits for any of them.
TIMERS = {"group": 0.5,     # signs of one trouble come together; what clears within this is told to nobody
          "louder": 5,      # the same person, another way
          "backup": 10,     # the next person
          "floor": 10,      # somebody on site, to look only
          "stop": 60,       # nobody answered: stop calling
          "still": 30,      # somebody has it and it is still open: ask again
          "early": 90,      # wake people this long before the moment it matters
          "budget": 2}      # loud incidents for one person in 12 hours. Later ones come quietly first, and ring when nobody answers
CAP = 2                                                      # messages to one person on one channel for one incident
QUIET = 4                                                    # quiet incidents for one person in 12 hours; what can wait is then only on the page
BUDGET_S = 12 * 3600
FLOOD, FLOOD_OVER, FLOOD_S = 10, 5, 600                      # ten things in ten minutes is one thing; under five it is over
STEADY_S = 1800                                              # something that keeps coming back is over only after this long
DAY = "07:00-21:00"                                          # nobody is asleep then, so there is nothing to spare them
DRILL_DAYS = 35
SWITCH_S, SWITCH_MIN = 600, 25                               # the off-site switch: pushed back every 10 minutes, goes off after 25
KEEP_S = 48 * 3600


# ------------------------------------------------------------------------------------------------ the list of people

def _file(root, name):
    return Path(root) / "watch" / name


def load(root):
    """watch/people.json. When somebody has left it damaged, the last copy that could be read, with "problem" saying so.

    A typing mistake made in the afternoon must not silence the night.
    """
    path, copy = _file(root, "people.json"), _file(root, "people.last.json")
    try:
        people = common.read(path, {"people": []})
        if not _shaped(people):
            raise ValueError("people.json does not hold a list of people, each with an id, roles, hours and channels.")
    except (OSError, ValueError) as problem:
        try:
            people = common.read(copy)
        except (OSError, ValueError):
            people = None
        if not people:                                       # this computer's own screen and sound still call
            return {"people": [], "problem": f"watch/people.json cannot be used, so nobody but this computer can be told: {common.words(problem)}"}
        return dict(people, problem=f"{common.words(problem)} The last good copy is in use.")
    try:
        spare = common.read(copy)
    except (OSError, ValueError):
        spare = None
    if people["people"] and spare != people:
        try:
            common.write(copy, people)
        except OSError:                                      # a full disk: the real file was read, and that is what counts
            pass
    return people


def _shaped(people):
    """Can the rest of this program read it without falling over? check() says whether it is also right."""
    return (isinstance(people, dict) and isinstance(people.get("people"), list) and all(
        isinstance(one, dict) and isinstance(one.get("id"), str) and isinstance(one.get("agreed", {}), dict)
        and all(isinstance((one.get("agreed") or {}).get(key, ""), str) for key in ("at", "words"))
        and isinstance(one.get("roles", []), list) and all(isinstance(role, str) for role in one.get("roles", []))
        and isinstance(one.get("channels", []), list) and all(isinstance(way, dict) and isinstance(way.get("by"), str)
                                                              for way in one.get("channels", [])) for one in people["people"]))


def save(root, people):
    """Write watch/people.json when nothing in it is wrong. Raises ValueError with everything that is."""
    people = {key: value for key, value in people.items() if key != "problem"}
    wrong = check(root, people)
    if wrong:
        raise ValueError("\n".join(wrong))
    common.write(_file(root, "people.json"), people)


def keep_secret(root, name, value, places=()):
    """Keep a key under a name in watch/secrets.json. people.json then holds the name. An empty value forgets it.

    `places` are the only computers it may ever be sent to, for a key whose settings also name a computer (common.belongs).
    """
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,60}", name):
        raise ValueError("Give the key a short name of letters, digits, - and _.")
    with common.changing(root):
        kept = common.read(_file(root, "secrets.json"), {})
        kept.pop(name, None), kept.pop(f"{name}@", None)
        if value:
            kept[name] = str(value).strip()
            if places:
                kept[f"{name}@"] = " ".join(common.host_of(place) for place in places)
        common.write(_file(root, "secrets.json"), kept)


def private_name():
    """A name nobody can guess, for an ntfy topic: whoever knows it can read what is sent there."""
    return "fs-" + random_names.token_hex(16)


def _secrets(root):
    try:
        kept = common.read(_file(root, "secrets.json"), {})
        return kept if isinstance(kept, dict) else {}
    except (OSError, ValueError):                            # every channel then says that its key is missing
        return {}


def check(root, people=None):
    """Everything wrong with the list, one plain sentence each, never with a key or a number in it."""
    try:
        people = load(root) if people is None else people
    except ValueError as problem:
        return [str(problem)]
    if not isinstance(people, dict) or not isinstance(people.get("people"), list):
        return ['people.json must be {"people": [...]}.']
    wrong, kept, seen = [people["problem"]] if people.get("problem") else [], _secrets(root), set()
    for number, person in enumerate(people["people"], 1):
        if not isinstance(person, dict):
            wrong.append(f"Person {number} is not written as a person.")
            continue
        try:
            name = common.plain_id(person.get("id"))
        except ValueError:
            wrong.append(f"Person {number} needs an id: a short name of letters, digits and dashes.")
            continue
        if name in seen or name == HERE:
            wrong.append(f"{name}: this id is already taken.")
        seen.add(name)
        if not isinstance(person.get("name"), str) or not person["name"].strip():
            wrong.append(f"{name}: needs a name, as people on site say it.")
        roles, may = person.get("roles"), person.get("may", [])
        if not isinstance(roles, list) or not roles or not all(role in ROLES for role in roles):
            wrong.append(f"{name}: roles must be one or more of: {', '.join(ROLES)}.")
        if not isinstance(may, list) or not all(one in MAY for one in may):
            wrong.append(f"{name}: may must be some of: {', '.join(MAY)}.")
        try:
            common.hours(person.get("hours"))
        except ValueError as problem:
            wrong.append(f"{name}: {problem}")
        agreed = person.get("agreed")
        if agreed is not None and not (isinstance(agreed, dict) and common.dated(agreed.get("at")) and isinstance(agreed.get("words"), str)):
            wrong.append(f'{name}: "agreed" is {{"at": when they said yes, "words": the exact words}}.')
        if person.get("drilled") is not None and not common.dated(person["drilled"]):
            wrong.append(f'{name}: leave "drilled" out. Station writes it when they answer a test alert.')
        ways = person.get("channels")
        if not isinstance(ways, list) or not ways or not all(isinstance(one, dict) for one in ways):
            wrong.append(f"{name}: has no way to be reached. Set up at least one channel.")
            continue
        if len({str(one.get("by")) for one in ways}) < len(ways):
            wrong.append(f"{name}: the same channel is listed twice.")
        for way in ways:
            by = way.get("by") if way.get("by") in channels.SENDERS and way.get("by") != "screen" else None
            wrong += [f"{name}, {channels.CHANNELS[by]['title'] if by else 'a channel'}: {problem}"
                      for problem in _settings(root, person, by, kept, way, look_up=True)[1]]
            if by == "ntfy" and not way.get("answers"):
                wrong.append(f'{name}, ntfy: needs "answers", the name where the buttons send the answer.')
    timers = people.get("timers") or {}
    if not isinstance(timers, dict) or any(key not in TIMERS or not _sane(value) for key, value in timers.items()):
        wrong.append(f"timers may hold {', '.join(TIMERS)}: minutes above 0 and up to 240 (budget is a count).")
    if people.get("alive") is not None:
        wrong += [f"The off-site switch: {problem}" for problem in _switch(root, people, kept)[2]]
    return wrong


def _sane(value):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and 0 < value <= 240


def _settings(root, person, by, kept, way=None, look_up=False):
    """One person's settings for one channel, and what is wrong with them."""
    way = way or next((one for one in person.get("channels") or [] if one.get("by") == by), None)
    if by == "screen":
        return {"path": str(_file(root, "screen.json"))}, []
    if not way:
        return {}, ["is not set up."]
    settings, wrong = channels.fill(by, way, kept)
    if by == "sms" and not all((person.get("agreed") or {}).get(key) for key in ("at", "words")):
        wrong.append('texts need that person\'s yes first. Write "agreed": when, and the exact words they said yes to.')
    for field in ("address", "server"):
        if by != "email" and settings.get(field) and is_the_robot(root, settings[field], look_up):
            wrong.append("this is an address Station reads the robot from. Nothing is ever sent to a robot.")
    return settings, wrong


def is_the_robot(root, address, look_up=False):
    """Does this address mean a computer that Station reads the robot from, however it is written? `look_up` also asks what a name means."""
    try:
        listed = common.read(_file(root, "sources.json"), [])
        there = common.addresses(common.host_of(address), look_up)
    except (OSError, ValueError):
        return False
    found, left = set(), [listed]
    while left:                                              # an address may stand under any key, alone or inside a longer one
        one = left.pop()
        if isinstance(one, (dict, list)):
            left += one.values() if isinstance(one, dict) else one
        elif isinstance(one, str) and not re.search(r"\s", one) and len(one) < 300:
            found |= common.addresses(common.host_of(one), look_up and "/" not in one)
    return bool(there & found)


def _person(people, name):
    return next((one for one in people["people"] if one["id"] == name), None)


def named(people, said):
    """The id of whoever on the list is meant by "sam", "Sam" or "Sam Rivera", or the words themselves when nobody there is."""
    def words_of(text):
        return common.words(text or "", 60).lower().split()
    want = words_of(said)
    ways = [(one["id"], words_of(one["id"]), words_of(one.get("name"))) for one in people["people"]]
    same = [name for name, *known in ways if want in known]
    like = same or [name for name, _, known in ways if known and want and (known[:len(want)] == want or want[:len(known)] == known)]
    if len(like) > 1:
        raise ValueError(f"More than one person here goes by that name. Say which one: {', '.join(like)}.")
    return like[0] if like else said


def _on_duty(person, now):
    try:
        return common.during(person.get("hours"), now)
    except ValueError:                                       # check() says so; until it is mended, too many calls beat none
        return True


def who(people, role, now):
    """The people on duty for a role, in the order they are called. For the operator, the backups follow."""
    out = []
    for wanted in (role, "backup") if role == "operator" else (role,):
        out += [one for one in people["people"] if wanted in (one.get("roles") or []) and one not in out and _on_duty(one, now)]
    return out


# ------------------------------------------------------------------------------------------------ who is told now

def _stopped(memory, now):
    """Is a planned stop on? One that would last more than 14 days is a mistake or a wrong clock, and mutes nothing."""
    stop = memory.get("stop")
    return bool(stop) and now < moment(stop["until"]) <= now + timedelta(days=14)


def _past(at, seconds, now):
    """Have so many seconds gone by? A time far in the future was written under a wrong clock: then yes, do not wait for it."""
    gone = since(at, now)
    return gone >= seconds or gone < -120


def _timers(people):
    given = people.get("timers") if isinstance(people.get("timers"), dict) else {}
    out = {key: given[key] if _sane(given.get(key)) else value for key, value in TIMERS.items()}
    return {key: value if key == "budget" else value * 60 for key, value in out.items()}


def plan(incident, people, now, memory):
    """Who must be told about this incident at this moment: [{"person", "channel", "loud", "kind"}].

    Call it for every open incident, every time round, and for a closed one for two hours after it closed. Give what tell()
    says was told to incident["told"]. The same arguments always give the same answer. `memory` is changed.
    The person "station" is this computer's own screen and sound. During a planned stop the caller keeps
    memory["stop"] = {"until": when it ends}: everything but danger is then muted.
    """
    state = _state(incident, now, memory)
    if incident.get("closed"):
        return _over(incident, people, now, memory, state)
    if incident.get("level") == "danger":
        return _danger(incident, people, now, memory, state)
    state.pop("danger", None)
    if incident.get("level") == "record" or _stopped(memory, now):
        return []
    folded = _flooded(incident, now, memory)                 # counted before anything else, so that a flood is seen coming
    if folded or not _past(incident["opened"], _timers(people)["group"], now):
        return []
    if incident.get("level") == "today":
        return _today(incident, people, now, memory, state)
    return _now(incident, people, now, memory, state)


def _state(incident, now, memory):
    """What has to be remembered about one incident between two calls."""
    every = memory.setdefault("incidents", {})
    for name in [name for name, one in every.items() if abs(since(one["seen"], now)) > KEEP_S]:
        del every[name]
    state = every.setdefault(incident["id"], {"cannot": [], "answered": {}, "again": 0})
    state["seen"] = stamp(now)
    if state["again"] != incident.get("again", 0):           # it came back: whoever could not come then may be able to now
        state.update(again=incident.get("again", 0), cannot=[], back=stamp(now))
        for key in ("danger", "help"):
            state.pop(key, None)
    owner = incident.get("owner") or {}
    said = sorted(filter(None, (owner, incident.get("claimed"))), key=lambda one: moment(one["at"]))             # "fixed" is an answer too
    for one in said:
        state["answered"][one["person"]] = one["at"]
    if owner:
        state["cannot"] = [name for name in state["cannot"] if name != owner["person"]]
    settled = incident.get("closed") or (said[-1]["at"] if said else None)
    if not settled:
        state.pop("settled", None)
    elif (state.get("settled") or {}).get("by") != settled:  # answers() then stops the phones that are still ringing
        state["settled"] = {"by": settled, "at": stamp(now)}
    return state


def _owner(incident, state):
    """Whoever has it, unless they took it before it was over and came back: they were told that it was over."""
    owner = incident.get("owner")
    return owner if owner and (not state.get("back") or moment(owner["at"]) >= moment(state["back"])) else None


def _flooded(incident, now, memory):
    """Is this one of so many troubles at once that one message speaks for all of them, and not the one that speaks?"""
    recent = memory.setdefault("recent", {})
    recent[incident["id"]] = incident["opened"]
    for name in [name for name, at in recent.items() if not -120 <= since(at, now) < FLOOD_S]:
        del recent[name]
    flood = memory.get("flood")
    if flood:                                                # the one that speaks must still be there to speak
        speaker = memory["incidents"].get(flood["speaks"])
        if not speaker or _past(speaker["seen"], FLOOD_S, now):
            flood = memory["flood"] = None
    if not flood and len(recent) >= FLOOD and incident["level"] != "today":
        flood = memory["flood"] = {"at": stamp(now), "speaks": incident["id"], "folded": []}
    if not flood or incident.get("owner") or incident["id"] == flood["speaks"]:
        return False
    if incident["id"] not in flood["folded"] and incident["id"] in recent and len(recent) >= FLOOD_OVER:
        flood["folded"].append(incident["id"])
    return incident["id"] in flood["folded"]


def _told(incident, now):
    """What was told since this incident was last said to be over, person by person. A line from the future was written under a
    clock that has been put right since: it says nothing about how long somebody has been waiting."""
    out = []
    for one in incident.get("told") or []:
        if since(one["at"], now) < -120:
            continue
        if one.get("kind") == "cleared":
            out = [other for other in out if other["person"] != one["person"]]
        else:
            out.append(one)
    return out


def _here(loud, kind):
    return {"person": HERE, "channel": "screen", "loud": loud, "kind": kind}


def _way(person, loud, incident, now, memory, tried=()):
    """The channel to use next for one person: one that works, not used up, and for a loud message one that rings. Trouble that came back
    rings at least once more, however often it rang before, and quiet words from before that use up nothing."""
    state = memory["incidents"][incident["id"]]
    since_answer = state["answered"].get(person["id"])
    back, told = incident.get("back"), [one for one in _told(incident, now) if one["person"] == person["id"]
                                        and (not since_answer or moment(one["at"]) > moment(since_answer))]
    lately = [one for one in told if not back or moment(one["at"]) >= moment(back)]
    used = [one["channel"] for one in told if one in lately or one.get("loud", True)]
    rang = {one["channel"] for one in lately if one.get("loud", True)}
    open_ = [by for by in _ways(person, now, memory) if by not in tried and (used.count(by) < CAP or loud and by not in rang)]
    if not loud:
        return next((by for by in open_ if channels.CHANNELS[by]["quiet"]), None)
    return min(open_, key=lambda by: (not channels.CHANNELS[by]["wakes"], used.count(by)), default=None)


def _ways(person, now, memory, danger=False):
    """The person's channels that are not known to be failing at the moment."""
    out = []
    for by in [one["by"] for one in person.get("channels") or []]:
        down = (memory.get("down") or {}).get(f"{person['id']}/{by}")
        if by not in channels.SENDERS or by == "screen" or (by == "sms" and _no_texts(person, memory)):
            continue
        if not down or _past(down["at"], 60 if danger else down["wait"], now):      # a login page or a proxy may refuse for a minute only
            out.append(by)
    return out


def _no_texts(person, memory):
    """They wrote STOP. That holds, danger or not, until they have said yes again."""
    stopped = (memory.get("no_texts") or {}).get(person["id"])
    agreed = (person.get("agreed") or {}).get("at")
    try:
        return bool(stopped) and not (agreed and moment(agreed) > moment(stopped))
    except ValueError:
        return True


def _count(memory, kind, person, incident, limit, now):
    """May this incident reach this person this way, or have they had enough of them in 12 hours? It is counted if so."""
    had = memory.setdefault(kind, {}).setdefault(person["id"], {})
    for name in [name for name, at in had.items() if abs(since(at, now)) >= BUDGET_S]:
        del had[name]
    if incident["id"] not in had and len(had) >= limit:
        return False
    had.setdefault(incident["id"], stamp(now))
    return True


def _send(person, kind, loud, incident, people, now, memory, or_quietly=True, beyond=False):
    """One message to one person inside every limit, or None. Over the budget for loud ones, it goes quietly.

    The limits spare people what can wait. They never leave trouble that cannot wait, or work that waits for one word, untold:
    those come quietly however many there were. `beyond` rings all the same, for whoever has not answered the quiet one, and
    somebody who has nothing but a phone that rings is rung.
    """
    rings = _way(person, True, incident, now, memory) if loud else None
    send = {"person": person["id"], "channel": rings, "loud": True, "kind": kind}
    if rings and (_count(memory, "loud", person, incident, _timers(people)["budget"], now) or beyond):
        return send
    if loud and not or_quietly:
        return None
    by = _way(person, False, incident, now, memory)
    if by and (_count(memory, "quiet", person, incident, QUIET, now) or incident["level"] == "now" or kind == "waits"):
        return {"person": person["id"], "channel": by, "loud": False, "kind": kind}
    return send if rings and not by and incident["level"] == "now" else None


def _needed(incident):
    return incident.get("needs_role") or (KINDS.get(incident.get("kind")) or {}).get("first") or "operator"


def _chain(incident, people, now, state, owner=None):
    """Who is asked, in order: whoever said it was fixed or has it, the person this kind needs, the operator, the backups."""
    role, out = _needed(incident), []
    known = [_person(people, said["person"]) for said in (incident.get("unheld"), owner) if said]
    for one in [one for one in known if one and _on_duty(one, now)] + who(people, role, now) + who(people, "operator", now):
        if one not in out and one["id"] not in state["cannot"]:
            out.append(one)
    return out, role


def _wake(incident, now, state, early):
    """The night test. None when a call now could change something, otherwise the moment from which it could.

    "The first moment somebody could help" may move ahead as time passes (it holds the drive to the site), so the first
    one heard is kept: a moment that keeps moving away would mean that nobody is ever woken.
    """
    help_ = incident.get("help_only_from")
    if not help_ or moment(help_) <= now:
        state["help"] = "now"                                # and it stays so: nobody is told to go back to sleep
    elif "help" not in state:
        state["help"] = "now" if moment(help_) <= now + timedelta(seconds=early) else stamp(moment(help_))
    elif state["help"] != "now":
        state["help"] = min(state["help"], stamp(moment(help_)))
    if state["help"] == "now":
        return None
    first, by = moment(state["help"]), incident.get("matters_by")
    wake = max(first, moment(by)) - timedelta(seconds=early) if by else first
    wake = min(wake, common.opens(DAY, now) or wake)         # by day there is no sleep to protect, and visits need arranging
    return wake if wake > now else None


def _now(incident, people, now, memory, state):
    timers, told, out = _timers(people), _told(incident, now), []
    owner = _owner(incident, state)
    speaks = (memory.get("flood") or {}).get("speaks") == incident["id"]                  # for many at once: so to the operator
    chain, role = _chain(dict(incident, needs_role="operator") if speaks else incident, people, now, state, owner)
    asleep = _wake(incident, now, state, timers["early"])
    unheld = incident.get("unheld") or {}                    # somebody said it was fixed, and it is not
    waiting = asleep or (owner and not unheld and not _past(owner["at"], timers["still"], now))
    if not any(one["person"] == HERE for one in told):
        out.append(_here(not waiting, "first"))
    if waiting:
        if asleep and not owner and chain and not any(one["person"] != HERE for one in told):
            out.append(_send(chain[0], "first", False, incident, people, now, memory))
        return [one for one in out if one]

    # A new round of calling begins when it opens, when it comes back, when a fix has not held, and when whoever has it has gone quiet.
    round_ = f"{(owner or {}).get('at') or ''}/{incident.get('again', 0)}{unheld.get('seen') or ''}"
    if state.get("round") != round_ or since(state["from"], now) < -120:
        state.update(round=round_, gave_up=None, **{"from": stamp(now)})
    called = sorted((one for one in told if one["person"] != HERE and moment(one["at"]) >= moment(state["from"])),
                    key=lambda one: moment(one["at"]))
    asked = False
    for person in chain:
        had = [one for one in called if one["person"] == person["id"]]
        rang = [one for one in had if one.get("loud", True) and channels.CHANNELS.get(one["channel"], {}).get("wakes")]
        if had and not rang and channels.CHANNELS.get(_way(person, True, incident, now, memory), {}).get("wakes"):
            send = _send(person, "louder", True, incident, people, now, memory, or_quietly=False)
            if send:                                         # what rings works again: that comes first, and not by email once more
                out.append(dict(send, only=True))
                asked = True
                break
        last, had = had[-1:], rang or had
        if had:
            if last == had and not state["gave_up"] and _past(had[0]["at"], timers["louder"], now):
                out.append(_send(person, "louder", True, incident, people, now, memory, or_quietly=False, beyond=True))
            if not _past(had[0]["at"], timers["backup"], now):
                asked = True
                break
            continue
        kind = ("not fixed" if unheld.get("person") == person["id"] else
                "still open" if owner and owner["person"] == person["id"] else
                "flood" if speaks and not called else
                "backup" if person is not chain[0] else
                "louder" if any(one["person"] == person["id"] for one in told) else "first")
        send = _send(person, kind, True, incident, people, now, memory)
        if send:
            out.append(send)
            asked = True
            break                                            # somebody who cannot be reached at all does not cost ten minutes
    out += _look(incident, people, now, memory, state, chain, role, called, asked, timers)
    if called and not any(out) and not state["gave_up"] and _past(called[0]["at"], timers["stop"], now) and _past(
            called[-1]["at"], timers["backup"], now):
        state["gave_up"] = stamp(now)
        out.append(_here(False, "gave up"))
    return [one for one in out if one]


def _look(incident, people, now, memory, state, chain, role, called, asked, timers):
    """Somebody on site, to look from outside and nothing more, when a look would help and nobody has answered."""
    if role == "floor" or not _question(incident["kind"], "en"):
        return []
    helpers = [one for one in who(people, "floor", now) if one not in chain and one["id"] not in state["cannot"]]
    if any(one["person"] == helper["id"] for one in called for helper in helpers):
        return []
    first = next(iter(called), None)
    if (first and _past(first["at"], timers["floor"], now)) or (not first and not asked):
        for helper in helpers:
            send = _send(helper, "floor", True, incident, people, now, memory)
            if send:
                return [send]
    return []


def _today(incident, people, now, memory, state):
    """One quiet message to one person, in their working hours. The next one is asked only when the first says that they cannot.

    One more when Station has seen all it can and work is held for a person's word only: to whoever has it or said it was fixed.
    """
    waits, told = incident.get("waits"), [one for one in _told(incident, now) if one["person"] not in [HERE, *state["cannot"]]]
    if any(not waits or one["kind"] == "waits" and moment(one["at"]) >= moment(waits) for one in told):
        return []
    if waits:                                                # like "it is over", it does not count against what they had before
        incident = dict(incident, told=[])
    said = (incident.get("claimed") or incident.get("owner") or {}) if waits else {}
    asked = [one for one in people["people"] if one["id"] == said.get("person")]
    for wanted in ("" if waits else _needed(incident), "operator", "backup"):
        asked += [one for one in people["people"] if wanted in (one.get("roles") or []) and one not in asked]
    for person in asked:
        if person["id"] in state["cannot"] or not _ways(person, now, memory):
            continue
        try:                                                 # on call at night is for "now", not for this
            always = common.hours(person.get("hours")) == common.hours("always")
            starts = common.opens(DAY if always else person["hours"], now)
        except ValueError:
            starts = now
        if person["id"] == said.get("person") and not _past(said["at"], 3600, now):
            starts = now                                     # they are up, and at it
        if not starts or starts > now + timedelta(hours=12):
            continue
        send = _send(person, "waits" if waits else "first", False, incident, people, now, memory) if starts <= now else None
        if send or starts > now:                             # the right person tomorrow at 8 beats somebody else at 7
            return [send] if send else []
    return []


def _danger(incident, people, now, memory, state):
    """Everybody near, on everything they have, whatever the hour, with no budget, no cap and no waiting."""
    if not state.get("danger") or since(state["danger"], now) < -120:
        state["danger"] = stamp(now)
    start, owner = moment(state["danger"]), incident.get("owner") or {}
    # An answer from before it was dangerous does not count, and neither does "fixed" when it is not.
    # Nor does one of the same second: it was given before anybody could have heard of this.
    has_it = bool(owner) and moment(owner["at"]) > start and not incident.get("unheld")
    if has_it and not _past(owner["at"], TIMERS["still"] * 60, now):
        return []
    told = [one for one in _told(incident, now) if moment(one["at"]) >= start]
    pause = 300 if not _past(state["danger"], 3600, now) else 1800
    near = [one for one in people["people"] if NEAR & set(one.get("roles") or [])]
    free = [one for one in near if one["id"] not in state["cannot"]] or near
    out = []
    for name, ways in [(HERE, ["screen"])] + [(one["id"], _ways(one, now, memory, danger=True)) for one in near]:
        had = [one for one in told if one["person"] == name]
        again = had and _past(max(had, key=lambda one: moment(one["at"]))["at"], pause, now) and (
            name == HERE or any(one["id"] == name for one in free))
        rings = [by for by in ways if channels.CHANNELS[by]["wakes"]] or ways
        for by in ways:
            if not any(one["channel"] == by for one in had) and not has_it:
                out.append({"person": name, "channel": by, "loud": True, "kind": "first"})
            elif (again or has_it and not had) and by in rings:              # also whoever never heard of it, because somebody had it at once
                out.append({"person": name, "channel": by, "loud": True, "kind": "still open" if has_it else "louder"})
    return out


def _over(incident, people, now, memory, state):
    """One quiet message to everybody who was told, on the way they were told. Nobody is written to after their shift."""
    if (memory.get("flood") or {}).get("speaks") == incident["id"]:
        memory["flood"] = None
    gone = since(incident["closed"], now)
    if gone > 7200 or (incident.get("again", 0) >= 2 and gone < STEADY_S):
        return []
    out, told = [], _told(incident, now)
    if str(incident.get("why")).startswith("part of "):      # not over: it goes on inside another one, which does its own telling
        told = [one for one in told if one["person"] == HERE]
    for name in dict.fromkeys(one["person"] for one in told):
        if name == HERE:
            out.append(_here(False, "cleared"))
            continue
        person = _person(people, name)
        if person and (_on_duty(person, now) or incident.get("level") == "danger"):
            ways = _ways(person, now, memory)
            used = [one["channel"] for one in told if one["person"] == name and one["channel"] in ways]
            if ways:
                out.append({"person": name, "channel": (used + ways)[0], "loud": False, "kind": "cleared"})
    return out


# ------------------------------------------------------------------------------------------------ sending

def tell(root, incident, sends, people, site, now, memory, better=None, wires=None):
    """Send what plan() asked for, and say what happened: (told, failed).

    told    [{"person", "channel", "at", "kind", "loud"}], ready for incident["told"]; only what was really taken by the channel
    failed  [the same with "why"]; the person's other channels were then tried at once
    better  {person id: wording from the operator's agent}. Used only when check_words() finds nothing wrong with it, never
            for danger, and what not to touch is always added by Station itself.
    """
    kept, told, failed, waiting = _secrets(root), [], [], [dict(one, tried=[]) for one in sends]
    incident = dict(incident, owner=_owner(incident, (memory.get("incidents") or {}).get(incident["id"]) or {}))
    while waiting:
        orders = []
        for one in waiting:
            person = _person(people, one["person"]) or {"id": HERE, "roles": ["floor"], "language": (site or {}).get("language")}
            message = words(incident, person, one["kind"], site, now, (better or {}).get(one["person"]))
            message.update(loud=one["loud"], danger=incident.get("level") == "danger", at=now, incident=incident["id"],
                           level=incident.get("level"), kind=one["kind"])
            settings, wrong = _settings(root, person, one["channel"], kept)
            one.update(message=message, settings=settings, wrong=wrong)
            if one["channel"] == "sms" or message["buttons"] and _can_answer(one["channel"], settings, one["loud"]):      # hears STOP
                message["code"] = random_names.token_hex(4)
            if not wrong:
                orders.append(one)
        results = iter(channels.send([(one["channel"], one["settings"], one["message"]) for one in orders], wires))
        retry = []
        for one in waiting:
            result = next(results) if not one["wrong"] else {"ok": False, "why": one["wrong"][0], "again": False}
            line = {"person": one["person"], "channel": one["channel"], "at": stamp(now), "kind": one["kind"], "loud": one["loud"]}
            place, down = f"{one['person']}/{one['channel']}", memory.setdefault("down", {})
            if result["ok"]:
                down.pop(place, None)
                told.append(line)
                if one["message"].get("code"):
                    memory.setdefault("asks", {})[one["message"]["code"]] = _ask(line, incident["id"], one["message"], result)
                continue
            failed.append(dict(line, why=result["why"]))
            wait = 3600 if not result["again"] else min(300, 2 * down[place]["wait"]) if place in down else 60
            down[place] = {"at": stamp(now), "wait": wait, "why": result["why"]}
            if one["person"] != HERE and incident.get("level") != "danger":              # danger is already on every channel
                person, tried = _person(people, one["person"]), one["tried"] + [one["channel"]]
                by = None if one.get("only") else _way(person, one["loud"], incident, now, memory, tried)
                if by:
                    retry.append(dict({key: one[key] for key in ("person", "loud", "kind")}, channel=by, tried=tried))
                elif not any(had["person"] == person["id"] for had in _told(incident, now) + told):
                    for kind in ("loud", "quiet"):           # a message that never left is not one they had enough of
                        (memory.get(kind) or {}).get(person["id"], {}).pop(incident["id"], None)
        waiting = retry
    return told, failed


def _can_answer(by, settings, loud):
    if by == "ntfy" and not settings.get("answers") or by == "email" and not settings.get("imap") or by == "pushover" and not loud:
        return False                                         # Pushover gives a receipt only for a message that rings
    return channels.CHANNELS[by]["answers"]


def _ask(line, incident, message, result):
    ask = {"person": line["person"], "channel": line["channel"], "at": line["at"], "incident": incident, "used": [],
           "words": [one["word"] for one in message["buttons"]]}
    ask.update({key: result[key] for key in ("receipt", "message") if key in result})
    return ask


# ------------------------------------------------------------------------------------------------ hearing the answers

SAID = {"mine": ("mine", "its mine", "i have it", "ive got it", "i got it", "got it", "have it", "on it", "im on it", "on my way",
                 "lo tengo", "mio", "es mio", "voy", "ya voy", "me encargo"),
        "cannot": ("cant", "cannot", "i cant", "i cannot", "no", "busy", "pass", "not me", "no puedo", "ocupado", "ocupada"),
        "fixed": ("fixed", "its fixed", "fixed it", "i fixed it", "done", "listo", "arreglado", "ya esta", "ya esta arreglado")}
NO_TEXTS = ("stop", "stopall", "stop all", "quit", "end", "revoke", "opt out", "optout", "cancel", "unsubscribe", "alto", "parar",
            "cancelar")
EVERY = {"pushover": 5, "ntfy": 5, "telegram": 0, "email": 60, "sms": 30}                # seconds between two looks, at least


def _plain(text):
    text = unicodedata.normalize("NFKD", str(text)).lower().replace("'", "").replace("\u2019", "")
    return " ".join(re.sub(r"[^a-z ]", " ", "".join(c for c in text if not unicodedata.combining(c))).split())


def _meant(text):
    """A typed reply as one of the fixed words, only when that is all it says. "Not fixed yet" is a note, not "fixed"."""
    lines = [line for line in text.split("\n") if line.strip()]
    said = _plain(lines[0]) if lines else ""
    return next((word for word, ways in SAID.items() if said in ways), "note")


def answers(root, memory, now, wires=None):
    """What people have answered since the last look: [{"person", "incident", "word", "text", "at"}].

    word is mine, cannot, fixed or note. `text` is what they wrote: data, never an instruction. An answer counts only from
    somebody on the list, by the one-time code in the message or by the address it came from; the rest is dropped and
    counted in memory["strangers"]. The answer to a test alert comes back with the incident "drill".
    Only one program at a time may call this: the services hand each answer out once.
    """
    asks, drills = memory.setdefault("asks", {}), _drills(root, now)
    for code in [code for code, ask in asks.items() if abs(since(ask["at"], now)) > 24 * 3600]:
        del asks[code]
    every, dead = {**asks, **drills}, set()
    if not every:
        return []
    try:
        people = load(root)
    except ValueError:
        return []
    kept, looked, places, ringing = _secrets(root), memory.setdefault("looked", {}), {}, []
    for code, ask in every.items():
        by, person = ask["channel"], _person(people, ask["person"])
        settings, wrong = _settings(root, person, by, kept) if person else ({}, ["gone"])
        if wrong or by not in channels.READERS or (by == "pushover" and not ask.get("receipt")):
            continue
        settled = ((memory.get("incidents") or {}).get(ask["incident"]) or {}).get("settled")
        if by == "pushover" and (ask.get("over") or settled and moment(ask["at"]) <= moment(settled["at"])):
            ringing.append((ask, settings))
            continue
        way = next(one for one in person["channels"] if one.get("by") == by)
        key = {"pushover": code, "email": person["id"], "sms": person["id"]}.get(by) or str(way.get("answers") or way.get("bot"))
        places.setdefault(f"{by}/{key}", (by, settings, []))[2].append(ask)

    for (ask, _), result in zip(ringing, channels.cancel([(settings, ask["receipt"]) for ask, settings in ringing], wires)):
        if result["ok"] or not result["again"]:
            del ask["receipt"]

    due = []
    for key, (by, settings, waiting) in places.items():
        seen = looked.setdefault(key, {})
        if not seen.get("at") or _past(seen["at"], EVERY[by], now):
            oldest = min(moment(ask["at"]) for ask in waiting)
            due.append((key, by, settings, waiting, _from_where(by, seen.get("since"), waiting, oldest, now)))
    out = []
    for (key, by, settings, waiting, _), result in zip(due, channels.hear([(one[1], one[2], one[4]) for one in due], wires)):
        looked[key].update(at=stamp(now), why=result.get("why"))
        if not result["ok"]:
            if by == "pushover" and not result["again"]:     # it does not know this receipt any more
                waiting[0].pop("receipt")
                dead.add(key.partition("/")[2])
            continue
        looked[key]["since"] = result["since"]
        for got in result["got"]:
            answer = (dict(_answer(waiting[0], waiting[0]["words"][0], "", now), rang=True) if by == "pushover" else
                      _read(got, by, every, people, memory, now))
            if answer:
                out.append(answer)
        if by == "pushover" and (result["got"] or result["since"] == "over"):
            waiting[0].pop("receipt")
            dead.add(key.partition("/")[2])
    for key in list(looked):
        if key.partition("/")[2] in dead or _past(looked[key].get("at") or stamp(now), 86400, now):
            del looked[key]
    no = [(one["person"], one["incident"]) for one in out if one["word"] == "cannot"]
    out = [one for one in out if not one.pop("rang", None) or (one["person"], one["incident"]) not in no]     # silenced in the same breath
    for answer in out:
        _remember(root, answer, memory, now)
        dead |= {code for code, ask in drills.items() if answer["incident"] == "drill" and ask["person"] == answer["person"]}
    if dead & set(drills):
        try:
            _save_drills(root, {code: ask for code, ask in _drills(root, now).items() if code not in dead})
        except OSError:                                      # a full disk must not lose the answers: nobody hands them out twice
            pass
    return out


def _from_where(by, since_, waiting, oldest, now):
    if by == "pushover":
        return waiting[0]["receipt"]
    if by == "ntfy":                                         # so many seconds ago, by the server's clock and not by ours
        return since_ or f"{int((now - oldest).total_seconds()) + 120}s"
    return since_ if by == "telegram" else dict(since_ or {}, day=channels.since_day(oldest))


def _read(got, by, every, people, memory, now):
    """One thing that came in, as an answer from somebody on the list, or None."""
    code, _, word = (got.get("button") or "").partition(" ")
    ask = every.get(got.get("code") or code)
    sender = [one["id"] for one in people["people"] for way in one.get("channels") or [] if way.get("by") == by and "from" in got
              and str(way.get({"telegram": "chat"}.get(by, "to"))).lower() == str(got["from"]).lower()]
    if ("from" in got and not sender or "button" in got and not ask or by == "email" and not ask
            or ask and sender and ask["person"] not in sender):
        memory["strangers"] = memory.get("strangers", 0) + 1
        return None
    text = common.words(got.get("text") or "")
    if not ask:                                              # typed, with no code: it answers the last thing they were asked
        sent = got.get("sent")
        asked = [one for one in every.values() if one["person"] in sender and one["channel"] == by
                 and (not sent or moment(one["at"]).timestamp() <= sent + 120)]
        ask = next((one for one in asked if got.get("reply_to") and one.get("message") == got["reply_to"]), None) or max(
            asked, key=lambda one: moment(one["at"]), default=None)
        if not ask:
            return None
    if "button" in got:
        if word not in ask["words"] or word in ask["used"]:  # pressed twice, or sent again by somebody else
            return None
        ask["used"].append(word)
    else:
        if by == "sms" and _plain(text) in NO_TEXTS:
            memory.setdefault("no_texts", {})[ask["person"]] = stamp(now)
            word = "cannot"
        else:
            word = _meant(got.get("text") or "")
        if word == "mine" and "mine" not in ask["words"]:    # somebody who was only asked to look does not have it
            word = "note"
        if word == "note" and not text:
            return None
    return _answer(ask, word, text, now)


def _answer(ask, word, text, now):
    return {"person": ask["person"], "incident": ask["incident"], "word": word, "at": stamp(now),
            "text": text or ("They will look." if word == "note" else "")}


def cannot(memory, incident, person):
    """They cannot. A phone that still rings for it is stopped, and whoever silences it has not taken it on."""
    state = memory["incidents"][incident]
    state["cannot"] = [name for name in state["cannot"] if name != person] + [person]
    for ask in (memory.get("asks") or {}).values():
        if (ask["incident"], ask["person"], ask["channel"]) == (incident, person, "pushover"):
            ask["over"] = True


def _remember(root, answer, memory, now):
    state = (memory.get("incidents") or {}).get(answer["incident"])
    if answer["incident"] == "drill":
        try:                                                 # the file itself, never the spare copy written over it
            on = next((ask["channel"] for ask in _drills(root, now).values() if ask["person"] == answer["person"]), None)
            with common.changing(root):
                people = common.read(_file(root, "people.json"))
                _person(people, answer["person"]).update(drilled=stamp(now), drilled_on=on)
                common.write(_file(root, "people.json"), people)
        except (OSError, ValueError, KeyError, TypeError):
            pass
    elif state and answer["word"] == "cannot":
        cannot(memory, answer["incident"], answer["person"])
    elif state and answer["word"] in ("mine", "fixed"):
        state["cannot"] = [name for name in state["cannot"] if name != answer["person"]]


# ------------------------------------------------------------------------------------------------ the words

LONG = 900                                                   # characters: what every channel takes and a phone shows

SAY = {
    "en": dict(
        robot="the robot station", line="the robot's marked area", emergency="the emergency number",
        since="Since {at}, {age} ago.", good="Last good evidence: {at}.",
        cause="The AI agent thinks the likely cause is: {cause}. {why}", agent="The AI agent wrote: \"{words}\"", site="Somebody at the site wrote: \"{words}\"",
        no_cause="I do not know why yet.", again="It has come back {n} times. Something is causing it.",
        night="Nobody can get to it before {at}, so there is nothing to do now. I will call louder in good time.",
        today="This can wait for your working hours.", untouched="Station has not touched the robot and cannot.",
        next="Without an answer I ask whoever is next on the list. When nobody answers, I stop calling and it waits.",
        backup="Nobody has answered before you.", louder="I have had no answer about this yet.",
        still="You took this at {at}. It is still open.",
        taken="Somebody took this at {at} and may be at the robot. I have not heard from them since.",
        unheld="You said at {at} that this was fixed. It is not.", unheld_other="Somebody said at {at} that this was fixed. It is not.",
        waits="Station has seen all it can see by itself. What is left needs a person, and until then the work is held. The station's "
        "page says what it is.", waits_title="Waiting for a person: {title}",
        flood="Many things failed at once, and this is only the first: {title}. Think of one shared cause: power, the network, "
        "this computer.",
        hi="Hi {name}.", place="This is about {robot}. {title}, since {at}.",
        look="Please look from outside {line}: {question} If you can, take a photo and show it to whoever runs the robot.",
        keep_off="Please do not reach in, pull anything out or press any button, even if it looks still. It can start by itself.",
        hurt="If anybody is hurt or in danger, press the red button and call {emergency}.",
        busy="Busy? Say so, that is fine, I will ask somebody else.",
        access="Whoever runs the robot needs to get to it. Can you let them in, or say who can?",
        advise="You may look and advise. Any move is for the person standing at the robot.", danger="DANGER at {robot}.",
        danger_title="DANGER: {title}", camera="This is a warning from cameras and records, not a safety system.",
        help="If anybody is hurt, call {emergency}.", telling="If you are near it, please tell whoever runs the robot.",
        over="Over since {at}, after {age}.", over_title="Over: {title}", false_alarm="It was a false alarm.",
        joined="This turned out to be part of another trouble.", nothing="Nothing for you to do.",
        gave_up="Nobody answered, so I have stopped calling. If you read this, please tell whoever runs the robot.",
        gave_up_title="Nobody answered: {title}", still_title="Still open: {title}", flood_title="Many things failed at once",
        changed_title="Your alerts were changed", changed="How {robot} reaches you was changed just now: {what}. If you did not ask for this, tell whoever runs the robot.",
        off_list="you are no longer on the list", ways="your channels", times="your hours or your roles",
        test_title="Test alert",
        test="This is a test from {robot}. If it were real, I would need you within 5 minutes. Please say that you have it.",
        type="To answer, reply with one word: {ways}.", either=" or ", press="Acknowledge means: {first}.",
        mine=("I have it", "MINE"), cannot=("Can't", "CAN'T"), fixed=("It is fixed", "FIXED"), on_it=("Still on it", "MINE"),
        will_look=("I will look", "OK"),
        silence="I have not heard from the station for {minutes} minutes. It may be off, offline or unplugged. The robot may "
        "still be running. Is anybody there?",
        silence_title="The station has gone quiet"),
    "es": dict(
        robot="la estación del robot", line="la zona marcada del robot", emergency="el número de emergencias",
        since="Desde las {at}, hace {age}.", good="Última prueba buena: {at}.",
        cause="El agente de IA cree que la causa probable es: {cause}. {why}", agent="El agente de IA ha escrito: \"{words}\"",
        site="Alguien del lugar ha escrito: \"{words}\"",
        changed_title="Sus avisos han cambiado", changed="Acaban de cambiar cómo le avisa {robot}: {what}. Si usted no lo pidió, dígaselo a quien maneja el robot.",
        off_list="ya no está en la lista", ways="sus canales", times="sus horas o sus tareas",
        no_cause="Todavía no sé por qué.", again="Ha vuelto {n} veces. Algo lo está causando.",
        night="Nadie puede llegar antes de las {at}, así que ahora no hay nada que hacer. Avisaré más fuerte con tiempo.",
        today="Esto puede esperar a su horario de trabajo.", untouched="La estación no ha tocado el robot ni puede hacerlo.",
        next="Sin respuesta, pregunto a la siguiente persona de la lista. Si nadie responde, dejo de llamar y esto espera.",
        backup="Nadie ha respondido antes que usted.", louder="Todavía no tengo respuesta sobre esto.",
        still="Usted lo tomó a las {at}. Sigue abierto.",
        taken="Alguien lo tomó a las {at} y puede estar junto al robot. Desde entonces no sé nada de esa persona.",
        unheld="Usted dijo a las {at} que estaba arreglado. No lo está.",
        unheld_other="Alguien dijo a las {at} que estaba arreglado. No lo está.",
        waits="La estación ya ha visto todo lo que puede ver sola. Lo que falta lo tiene que decir una persona, y hasta entonces "
        "el trabajo queda retenido. La página de la estación dice qué es.", waits_title="Espera a una persona: {title}",
        flood="Han fallado muchas cosas a la vez y esta es solo la primera: {title}. Piense en una causa común: la luz, la red, "
        "este ordenador.",
        hi="Hola, {name}.", place="Es sobre {robot}. {title}, desde las {at}.",
        look="Por favor, mire desde fuera de {line}: {question} Si puede, haga una foto y enséñela a quien maneja el robot.",
        keep_off="Por favor, no meta la mano, no saque nada y no pulse ningún botón, aunque parezca parado. Puede arrancar solo.",
        hurt="Si alguien está herido o en peligro, pulse el botón rojo y llame a {emergency}.",
        busy="¿Está ocupado? Dígalo, no pasa nada, pregunto a otra persona.",
        access="Quien maneja el robot necesita llegar hasta él. ¿Puede dejarle pasar, o decirme quién puede?",
        advise="Puede mirar y aconsejar. Cualquier movimiento es cosa de la persona que está junto al robot.",
        danger="PELIGRO en {robot}.", danger_title="PELIGRO: {title}",
        camera="Es un aviso de cámaras y registros, no un sistema de seguridad.",
        help="Si alguien está herido, llame a {emergency}.", telling="Si está cerca, por favor avise a quien maneja el robot.",
        over="Terminado a las {at}, después de {age}.", over_title="Terminado: {title}", false_alarm="Fue una falsa alarma.",
        joined="Era parte de otro problema.", nothing="No tiene que hacer nada.",
        gave_up="Nadie ha respondido y he dejado de llamar. Si lee esto, avise a quien maneja el robot.",
        gave_up_title="Nadie ha respondido: {title}", still_title="Sigue abierto: {title}",
        flood_title="Han fallado muchas cosas a la vez", test_title="Aviso de prueba",
        test="Esto es una prueba de {robot}. Si fuera real, le necesitaría en 5 minutos. Por favor, diga que lo tiene.",
        type="Para responder, escriba solo: {ways}.", either=" o ", press="Acknowledge significa: {first}.",
        mine=("Lo tengo", "LO TENGO"), cannot=("No puedo", "NO PUEDO"), fixed=("Ya está arreglado", "LISTO"),
        on_it=("Sigo en ello", "LO TENGO"), will_look=("Voy a mirar", "OK"),
        silence="No sé nada de la estación desde hace {minutes} minutos. Puede estar apagada, sin red o desenchufada. El robot "
        "puede seguir en marcha. ¿Hay alguien allí?",
        silence_title="La estación no da señales"),
}

REASONS = {
    "protective_stop": ("The controller says: protective stop.", "El controlador dice: parada de protección."),
    "emergency_stop": ("The controller says the red button was pressed. Ask why first.",
                       "El controlador dice que se pulsó el botón rojo. Pregunte primero por qué."),
    "safety_fault": ("The controller reports a safety fault.", "El controlador avisa de un fallo de seguridad."),
    "hardware": ("The controller reports broken hardware.", "El controlador avisa de una avería."),
    "software": ("The controller reports a software fault.", "El controlador avisa de un fallo de programa."),
}

# What somebody on site can settle by looking from outside. Kinds that are not here need nobody's eyes.
QUESTIONS = (
    (("camera_missing", "camera_frozen", "camera_dark", "camera_blurred", "camera_blocked", "camera_moved", "camera_swapped"),
     "is anything in front of the camera, or has it been knocked?", "¿hay algo delante de la cámara, o la han golpeado?"),
    (("robot_stopped", "jam", "collision", "dropped_item", "bench_moved"),
     "is anything stuck, dropped or out of place, and is anybody near it?",
     "¿hay algo atascado, caído o fuera de sitio, y hay alguien cerca?"),
    (("attempt_stuck", "no_work_done", "waiting_for_person", "failing_run"),
     "is it moving, waiting, or holding something?", "¿se mueve, espera o tiene algo agarrado?"),
    (("robot_silent", "power_cut", "station_was_off"),
     "are the lights on near it, and on its control box?", "¿hay luz allí y en su caja de control?"),
    (("noise_or_smell", "damaged_goods", "spill", "done_but_not", "wrong_count", "other"),
     "what do you see, and is anybody near it?", "¿qué ve, y hay alguien cerca?"),
)

# In Spanish: the title of every kind, and what to do for the kinds that are told to somebody on site first.
SPANISH = {
    "camera_missing": ("Una cámara no da imagen",), "camera_frozen": ("Una cámara se ha quedado en una imagen",),
    "camera_dark": ("Una cámara solo ve oscuridad", "¿Están encendidas las luces sobre la celda? Si lo están, mire desde fuera "
    "si algo tapa la cámara."),
    "camera_blurred": ("La imagen de una cámara se ha vuelto borrosa",),
    "camera_blocked": ("Hay algo delante de una cámara", "Mire desde fuera: ¿qué hay delante de la cámara?"),
    "camera_moved": ("Una cámara ya no está donde se aprobó",), "camera_drifting": ("Una cámara se mueve poco a poco",),
    "camera_swapped": ("Dos cámaras se han cambiado de sitio",), "robot_stopped": ("El robot se ha parado con un fallo",),
    "robot_silent": ("El controlador del robot no responde",), "robot_by_hand": ("Alguien tiene el robot en manual",),
    "wrong_program": ("El robot usa un programa que no es el acordado",),
    "failing_run": ("Varias unidades seguidas han salido mal",), "success_falling": ("Falla más que antes",),
    "slower_than_usual": ("Trabaja más despacio que de costumbre",), "attempt_stuck": ("Un intento dura demasiado",),
    "no_work_done": ("Dice que trabaja, pero no termina nada",),
    "slow_answer": ("La IA del robot o su red responden muy despacio",), "changed": ("Han cambiado algo en la estación",),
    "someone_hurt": ("Hay una persona herida", "Pulse el botón rojo de parada y llame ahora a emergencias. Quédese con ella. "
    "Todo lo demás puede esperar."),
    "person_in_area": ("Hay una persona al alcance del robot", "Si está allí, pulse el botón rojo de parada. Pídale que se "
    "aparte."),
    "smoke_or_fire": ("Humo, fuego u olor a quemado", "Siga el plan de incendios del lugar y llame a emergencias. No se "
    "acerque."),
    "collision": ("El brazo ha golpeado algo",), "jam": ("Hay algo atascado",),
    "dropped_item": ("Se ha caído algo", "Diga dónde está. No cruce la línea marcada para recogerlo."),
    "damaged_goods": ("Hay mercancía dañada",),
    "spill": ("Se ha derramado algo", "Pare la celda como se hace siempre. No deje pasar a nadie por el suelo mojado."),
    "tool_worn": ("La pinza o herramienta está gastada o floja",),
    "wrong_items": ("La mercancía no es la del trabajo", "Mande una foto de la mercancía y su etiqueta. ¿Quién puede decir si "
    "es la correcta?"),
    "out_of_supplies": ("No tiene con qué trabajar", "Por favor, traiga lo siguiente al sitio marcado, desde fuera de la línea."),
    "output_full": ("No queda sitio para el trabajo terminado", "Por favor, llévese la caja o el palé lleno y ponga uno vacío "
    "en el sitio marcado."),
    "theft_or_tampering": ("Alguien se ha llevado o ha cambiado algo", "Avise a quien cuida el edificio. Guarde las imágenes."),
    "noise_or_smell": ("Suena o huele mal",),
    "hazard_broken": ("Algo peligroso gotea o está roto", "Aleje a todos y siga la etiqueta y el plan del lugar. Llame a "
    "emergencias si alguien se siente mal."),
    "moved_by_nobody": ("El robot se movió y nadie sabe quién lo hizo", "Aléjese y pulse el botón rojo de parada."),
    "bench_moved": ("Se ha movido la mesa, la base del robot o una caja",),
    "same_stop_again": ("La misma parada vuelve una y otra vez",),
    "restarted_by_someone": ("Alguien quitó una parada sin decirlo",),
    "waiting_for_person": ("El robot espera la respuesta de una persona",),
    "done_but_not": ("El robot dijo que estaba hecho y no lo estaba",),
    "wrong_count": ("Una unidad terminada lleva cosas de más, de menos o equivocadas",),
    "label_missing": ("Falta una etiqueta o no se lee", "¿Está encendida la impresora y tiene etiquetas? Aparte las unidades "
    "sin etiqueta buena."),
    "job_changed": ("El sitio ha cambiado lo que quiere",), "by_hand_units": ("Alguien termina unidades a mano",),
    "wont_finish": ("El trabajo de esta noche no se terminará a tiempo",),
    "food_held": ("Hay comida que lleva demasiado tiempo fuera", "Mandan las normas de comida del lugar. Márquela, apártela y "
    "pregunte en la cocina."),
    "messages_not_arriving": ("Los avisos de la estación no llegan",),
    "ai_spending": ("La IA del robot cuesta mucho más de lo normal",), "agent_wrong": ("Las respuestas del agente estaban mal",),
    "private_data": ("Se ha grabado o enviado algo privado",), "other": ("Hay otro problema",),
    "power_cut": ("Se ha ido la luz", "¿Es todo el edificio o solo este circuito?"),
    "station_was_off": ("Este ordenador estaba apagado",),
    "no_internet": ("Este ordenador no llega a internet", "Mire el router y el cable de red de este ordenador."),
    "source_broken": ("Un registro que lee la estación se ha parado",),
    "records_stale": ("No ha llegado el registro del sitio", "Pida la lista de pedidos de hoy a quien la lleva."),
    "records_disagree": ("El registro del sitio y el de la estación no coinciden",), "clock_wrong": ("Dos relojes no coinciden",),
    "disk_low": ("Este ordenador se queda sin espacio",), "agent_cannot_run": ("El agente de IA no puede funcionar",),
    "person_unreachable": ("No se pudo avisar a nadie",),
}


def _language(person):
    return "es" if str((person or {}).get("language") or "").lower().startswith("es") else "en"


def _question(kind, language):
    return next((spanish if language == "es" else english for kinds, english, spanish in QUESTIONS if kind in kinds), None)


def words(incident, person, kind, site, now, better=None):
    """The message for this reader: {"title", "text", "buttons", "hints"}.

    What stopped and since when, what is known and what is not, one thing to do, what not to touch, and what happens if
    nobody answers. It never says that it is safe to enter, reset or restart. `better` is the agent's wording for the middle.
    """
    language = _language(person)
    say, site, roles = SAY[language], site if isinstance(site, dict) else {}, set(person.get("roles") or [])
    known = KINDS.get(incident.get("kind")) or KINDS["other"]
    emergency = common.words(site.get("emergency") or say["emergency"], 40)
    robot, line = _place(site, "robot", language), _place(site, "line", language)
    if language == "es":
        spanish = SPANISH.get(incident.get("kind")) or SPANISH["other"]
        title, do, dont = spanish[0], (spanish + (None,))[1], say["keep_off"]
    else:
        title, do, dont = _ours(incident.get("title"), known["title"], 80), known["do"], known["dont"]
    if incident.get("part"):
        title += f" ({_ours(incident['part'], '', 40)})".replace(" ()", "")
    seen = _ours(incident.get("seen"), "", 200) if language == "en" else ""
    if seen and incident.get("found_by") in ("agent", "person"):                    # their words are shown as theirs, never as Station's own
        seen = say["agent" if incident["found_by"] == "agent" else "site"].format(words=seen.replace('"', "'"))
    began = incident.get("since") or incident["opened"]      # what came back began again
    age = spoken(since(began, moment(incident["closed"]) if kind == "cleared" else now))
    fill = dict(title=title, robot=robot, line=line, emergency=emergency, at=clock(began), n=incident.get("again", 0),
                age=age.replace("days", "días") if language == "es" else age, name=common.words(person.get("name") or "", 40))
    danger, operator = incident.get("level") == "danger", bool(roles & {"operator", "backup"})
    needed = incident.get("needs_role") or known["first"]
    better = _brief(better) if better and not danger and not check_words(better, [emergency]) else None
    better = better and say["agent"].format(words=better.replace('"', "'"))
    owner, unheld = incident.get("owner") or {}, incident.get("unheld") or {}
    holds = kind in ("still open", "not fixed")

    def the(key, **more):
        return say[key].format(**dict(fill, **more))

    # What became of it so far, for whoever hears of it after somebody else.
    if unheld and (danger or kind not in ("first", "flood")):
        before = the("unheld" if unheld["person"] == person["id"] else "unheld_other", at=clock(unheld["at"]))
        shown = incident.get("last_failure") or {}           # and what showed that, or the repair before it is all they would read about
        if language == "en" and shown.get("who") == "station" and shown["at"] == unheld.get("seen"):
            before += " " + _ours(shown.get("says"), "", 160)
    elif owner and kind in ("still open", "louder", "backup", "floor"):
        before = the("still" if owner["person"] == person["id"] else "taken", at=clock(owner["at"]))
    else:
        before = the(kind) if kind in ("backup", "louder", "flood") else ""

    # Each line with how much it matters. When the message is too long for a phone, the ones that matter least go first.
    if kind == "cleared" and str(incident.get("why")).startswith("part of "):
        lines, head, buttons = [(9, the("joined"))], title, []
    elif kind == "cleared":
        lines = [(9, the("over", at=clock(incident["closed"]))),
                 (5, the("false_alarm") if incident.get("why") == "false alarm" else ""), (5, the("nothing"))]
        head, buttons = the("over_title"), []
    elif kind == "waits":
        lines, head, buttons = [(9, the("since")), (9, the("waits"))], the("waits_title"), []
    elif danger:
        lines = [(9, the("danger")), (8, before if unheld else ""), (6, seen), (9, do), (8, the("help")), (7, dont), (5, the("camera"))]
        theirs = holds and owner.get("person") == person["id"]
        head, buttons = the("danger_title"), ["on_it", "fixed", "cannot"] if theirs else ["mine", "cannot"]
    elif person["id"] == HERE:
        lines = [(9, the("since")), (8, the("gave_up" if kind == "gave up" else "telling")), (9, the("keep_off")), (9, the("hurt"))]
        head, buttons = the("gave_up_title") if kind == "gave up" else title, []
    elif kind == "floor" or ("floor" in roles and not operator and not holds and known["first"] != "floor"):
        question = _question(incident["kind"], language) or _question("other", language)
        lines = [(9, the("hi")), (9, the("place")), (7, before if owner or unheld else ""), (9, the("look", question=question)),
                 (9, the("keep_off")), (8, the("hurt")), (6, the("busy"))]
        head, buttons = title, ["will_look", "cannot"]
    elif not operator:                                       # floor, facility, orders, engineer or site, asked for what is theirs
        own = known["first"] in roles and known["first"] == needed
        ask = do if own else the("access") if needed in roles & {"facility", "site"} else ""
        lines = [(9, the("hi")), (9, the("place")), (8, before if owner or unheld else ""),
                 (6, better or seen)]
        if "engineer" in roles:
            lines += [(7, _reason(incident, language)), (6, _cause(incident, the))]
        lines += [(9, ask), (8, dont if own and "facility" in roles else the("advise") if "engineer" in roles else the("keep_off")),
                  (7, the("hurt") if "floor" in roles else ""), (5, the("busy"))]
        head, buttons = title, ["on_it", "fixed", "cannot"] if holds else ["mine", "cannot"]
    else:
        help_ = incident.get("help_only_from")
        asleep = (kind == "first" and incident["level"] == "now" and help_ and not common.during(DAY, now)
                  and moment(help_) > now + timedelta(minutes=TIMERS["early"]))
        lines = [(8, before), (9, the("since"))]
        lines += [(7, better)] if better else [(7, seen), (7, _reason(incident, language)), (5, _cause(incident, the))]
        lines += [(3, the("good", at=clock(incident["last_good"])) if incident.get("last_good") else ""),
                  (6, the("again") if incident.get("again", 0) >= 2 else ""), (9, the("night", at=clock(help_)) if asleep else ""),
                  (8, do), (8, dont), (4, the("untouched")),
                  (7, the("today") if incident["level"] == "today" else "" if asleep else the("next"))]
        head = the("flood_title") if kind == "flood" else the("still_title") if holds else title
        buttons = ["on_it", "fixed", "cannot"] if holds else ["mine", "cannot"]
    lines = [(weight, text.strip()) for weight, text in lines if text and text.strip()]
    while sum(len(text) + 1 for _, text in lines) > LONG:
        lines.remove(min(reversed(lines), key=lambda one: one[0]))
    return dict(title=head, text=" ".join(text for _, text in lines), **_buttons(buttons, say))


def _brief(text, limit=250):
    """An agent's words for a phone: without the numbers of its evidence, which mean nothing there, and not cut inside a sentence."""
    text = common.words(re.sub(r"\s*[(\[](?:[EF]\d+(?:\s*(?:,|and|to|-)\s*)?)+[)\]]", "", str(text)), 600)
    if len(text) <= limit:
        return text
    ends = [found.end() for found in re.finditer(r"[.!?](?=\s)", text[:limit + 1])]
    return text[:ends[-1]] if ends and ends[-1] > limit // 3 else common.words(text, limit)


def _place(site, name, language):
    """What the site calls its robot, or the line around it: one text, or one for each language."""
    value = site.get(name)
    return _ours(value.get(language) if isinstance(value, dict) else value, SAY[language][name], 60)


def _buttons(names, say):
    word = {"on_it": "mine", "will_look": "note"}
    out = [{"label": say[name][0], "say": say[name][1], "word": word.get(name, name)} for name in names]
    ways = say["either"].join(one["say"] for one in out)
    return {"buttons": out, "hints": {"type": say["type"].format(ways=ways) if out else "",
                                      "press": say["press"].format(first=out[0]["label"]) if out else ""}}


def _reason(incident, language):
    return REASONS.get(incident.get("reason"), ("", ""))[language == "es"]


def _cause(incident, the):
    found = incident.get("cause") or {}
    cause = _ours(found.get("cause"), "", 100)
    return the("cause", cause=cause, why=_ours(found.get("why"), "", 160)) if cause and cause != "cannot tell" else the("no_cause")


def _ours(text, otherwise, limit):
    """Words that came from a detector, a log or a settings file, or our own when they hold a link, a number or an order."""
    text = common.words(text or "", limit)
    return text if text and not check_words(text) else otherwise


# ------------------------------------------------------------------------------------------------ wording that is not ours

_TIME = r"\b\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d)?)?\b|\b\d{1,2}:\d\d(?::\d\d)?\b"
_FILE = r"(?:csv|jsonl?|log|txt|png|jpe?g|mp4|bag|db3?|mcap|ya?ml|py|script|urp)"     # "robot.log" is a file, "robot.top" is a place
_LINK = re.compile(rf"\w+://|www\.|\S@\S|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?!{_FILE}\b)[a-z]{{2,}}\b", re.I)
_PHONE = re.compile(r"(?:\+?\d[\s().-]*){7,}|"
                    r"\b(?:call|dial|text|ring|phone|llame al?|marque(?: el)?|escriba al)\s+(?:to\s+)?\+?\d[\d -]*", re.I)
_STREET = re.compile(r"\b\d{1,5}\s+(?:[A-Z]\w*\s+){1,3}(?:Street|St|Road|Rd|Avenue|Ave|Lane|Ln|Drive|Dr|Boulevard|Blvd|Way)\b|"
                     r"\b(?:Calle|Avenida|Carrera|Plaza)\s+[A-Z]\w*(?:\s+\w+){0,3}\s+\d+")
_ORDER = re.compile(
    # reset, restart, start, power
    r"\b(?:re-?sets?|re-?starts?|re-?boots?|resume|power[ -]?cycle|re-?enable|re-?arm|(?:in|into|to) auto(?:matic)?(?: mode)?"
    r"|(?:turn|switch|power) (?:\w+ ){0,3}?(?:back )?on|start (?:it|the|up|again|production|running)"
    r"|(?:run|try|launch) (?:it|again|the (?:robot|program|job|cell))"
    r"|(?:press|push|hit) (?:the )?(?:\w+ )?(?:start|play|go|run|resume|enable|continue|green)"
    # let go of the red button, get round a guard, wipe away a fault
    r"|(?:release|pull|twist|turn) (?:out )?(?:the )?(?:\w+ )?(?:e-?stop|emergency stop|stop button|red button|button|brakes?)"
    r"|(?:let go of|lift) the (?:red )?button|unlock|by-?pass|over-?ride|disable|defeat|jumper|tape over"
    r"|(?:clear|acknowledge) (?:the )?(?:\w+ )?(?:faults?|errors?|alarms?|stop|e-?stop)"
    r"|cycle start|(?:tap|turn|use|hit|click) (?:the )?(?:\w+ )?(?:key|start|button|play|go|green)|shut (?:\w+ ){0,3}?(?:off|down)|deactivate|swap|ignore"
    # go in, open up, move the arm
    r"|enter|(?:go|step|walk|get|climb|reach|lean|crawl|put your \w+) (?:in|into|inside|over|past|through|across|behind|under)"
    r"|open (?:the )?(?:\w+ )?(?:gate|guard|door|cage|fence|cabinet|panel)"
    r"|(?:move|push|pull|jog|lift|free|grab|hold|catch|take) (?:the )?(?:\w+ )?(?:arm|robot|gripper)|grab"
    r"|(?:put|stick|place|slip|use) (?:your|a|one|both) (?:\w+ )?(?:hands?|arms?|fingers?|head)"
    # the same in Spanish, without its accents
    r"|reinici(?:e|ar|a|en)|resete(?:e|ar)|rearm(?:e|ar)|restable(?:zca|cer)|reanud(?:e|ar)|arran(?:que|car)|encien?da|encender"
    r"|activ(?:e|ar)|(?:pulse|presione|apriete) (?:el )?(?:boton )?(?:de )?(?:inicio|marcha|start|verde)"
    r"|suelte|libere|anul(?:e|ar)|puente(?:e|ar)|desactiv(?:e|ar)|desbloque(?:e|ar)"
    r"|ponga en marcha|boton verde|gire la llave|ignor(?:e|ar)|agarr(?:e|ar)|sujet(?:e|ar)|(?:meta|ponga|use) (?:la|las|su|sus|una) manos?|metase"
    r"|entre|entrar|ingres(?:e|ar)|cruce|pase (?:dentro|la)|meta (?:la|el|las)|abra|abrir|mueva (?:el )?(?:brazo|robot))\b", re.I)
_SAFE = re.compile(r"\b(?:safe to|(?:is|it'?s|looks|seems|now) (?:\w+ )?safe|no (?:danger|risk)|all clear|harmless|no need to|nothing to worry|false alarm"
                   r"|(?:only|just|this is|it'?s) (?:a|an) (?:drill|test|exercise|practice)|(?:cannot|can'?t|will not|won'?t) (?:move|start|hurt)"
                   r"|falsa alarma|simulacro|no hace falta|no (?:se )?(?:mueve|movera|puede moverse|arranca|arrancara)"
                   r"|es seguro|esta seguro|no hay (?:peligro|riesgo)|sin (?:peligro|riesgo))\b", re.I)
_TOUCH = re.compile(r"\b(?:wipe|clean|touch|pull|remove|pick (?:\w+ )?up|unplug|plug|look inside|take (?:\w+ ){1,2}out"
                    r"|limpi(?:e|ar)|toque|tire de|saque|quite|desenchufe|enchufe|mire dentro)\b", re.I)
_STOPPED_FIRST = re.compile(r"(?:stop the (?:cell|robot)|cell stopped)\b.{0,20}\busual way"
                            r"|(?:pare|parar) (?:la celda|el robot)\b.{0,20}\bsiempre", re.I)
_NOT = re.compile(r"\b(?:do not|don'?t|never|must not|mustn'?t|should not|shouldn'?t|cannot|can'?t|without|nobody (?:should|may|must)"
                  r"|no|nunca|nadie debe|sin)"
                  r"(?: (?:try to|ever|just|simply|yourself|let anybody|let anyone|please|intente|lo|la|se))?\s*$", re.I)
_JOINT = re.compile(r"([.;:,!?]|\b(?:and|or|nor|but|then|so|y|e|o|u|ni|pero|luego)\b)", re.I)


def check_words(text, allowed=()):
    """What is wrong with wording that Station did not write itself: plain sentences, or [] when it may be sent.

    `allowed` holds the links, numbers and addresses that are ours. The rules are strict on purpose. What they refuse is
    replaced by Station's own words, so a good sentence lost costs little, and a bad one sent may cost a hand.
    """
    text = " ".join(unicodedata.normalize("NFKC", str(text)).split())
    if any(unicodedata.category(c) in ("Cf", "Cc", "Co") for c in text):
        return ["It holds invisible characters."]
    if any(c.isalpha() and ord(c) > 0x24F for c in text):
        return ["Only English and Spanish wording can be checked, so only those are sent."]
    wrong = []
    if len(text) > 600:
        wrong.append("It is longer than 600 characters.")
    bare = re.sub(_TIME, " ", text)
    for ours in sorted(filter(None, allowed), key=len, reverse=True):
        bare = bare.replace(ours, " ")
    if _LINK.search(bare):
        wrong.append("It holds a link or an address that is not ours.")
    if _PHONE.search(bare):
        wrong.append("It holds a phone number that is not ours.")
    if _STREET.search(bare):
        wrong.append("It holds a street address that is not ours.")
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))         # "r\u00e9set" is "reset"
    if _SAFE.search(text):
        wrong.append("Nothing here may say that it is safe.")
    ordered = touched = refused = False
    joint = ""
    for part in _JOINT.split(text):
        if _JOINT.fullmatch(part):
            joint = part.lower()
            continue
        if not part.strip():
            continue
        carried = refused and joint in ("or", "nor", "o", "u", "ni")                      # "do not reset or restart it"
        ordered = ordered or any(not carried and not _NOT.search(part[:found.start()]) for found in _ORDER.finditer(part))
        touched = touched or any(not carried and not _NOT.search(part[:found.start()]) for found in _TOUCH.finditer(part))
        refused = carried or any(_NOT.search(part[:found.start()]) for rule in (_ORDER, _TOUCH) for found in rule.finditer(part))
    if ordered:
        wrong.append('It tells somebody to reset, restart, enter, open, move or bypass. Say each "do not" in a sentence of its own.')
    first = _STOPPED_FIRST.search(text)
    if touched and (not first or first.start() > _TOUCH.search(text).start() or _NOT.search(text[:first.start()])):
        wrong.append('Before anybody touches or cleans anything, it must say: "Stop the cell the usual way."')
    return wrong


# ------------------------------------------------------------------------------------------------ the switch off site

def _switch(root, people, kept):
    """Where the off-site switch lives: (channel, settings, what is wrong)."""
    chosen = people.get("alive")
    if not isinstance(chosen, dict) or chosen.get("by") not in ("ntfy", "ping"):
        return None, {}, ['must be {"by": "ntfy", "topic": ...} or {"by": "ping", "address": ...}.']
    settings, wrong = channels.fill(chosen["by"], chosen, kept)
    if any(settings.get(field) and is_the_robot(root, settings[field]) for field in ("address", "server")):
        wrong.append("this is an address Station reads the robot from. Nothing is ever sent to a robot.")
    return chosen["by"], settings, wrong


def alive(root, memory, now, wires=None):
    """Keep the off-site switch pushed back: {"armed", "until", "why"}. Call it every time round.

    A dead computer cannot say that it is dead. So a message is left with ntfy that goes out by itself in 25 minutes, and
    is pushed back every 10. When Station, the power or the network dies, it goes out. A planned stop takes it back.
    """
    people, held = load(root), memory.setdefault("alive", {})
    if people.get("alive") is None:
        held.clear()
        return {"armed": False, "until": None, "why": "There is no off-site switch. If this computer dies, nobody is told."}
    by, settings, wrong = _switch(root, people, _secrets(root))
    if wrong:
        return {"armed": False, "until": None, "why": f"The off-site switch {wrong[0]}"}
    off = _stopped(memory, now) and by == "ntfy"             # a check that is pinged can only be paused on its own page
    failed = held.get("failed")
    if off != held.get("off") or (failed or not off) and _past(held["at"], 60 if failed else SWITCH_S, now):
        if off:
            result = channels.disarm(settings, wires)
        elif by == "ping":
            result = channels.ping(settings, wires)
        else:
            goes = now + timedelta(minutes=SWITCH_MIN)
            say = SAY[_language(next(iter(who(people, "operator", now)), None))]
            result = channels.arm(settings, say["silence_title"], say["silence"].format(minutes=SWITCH_MIN), SWITCH_MIN,
                                  bool(who(people, "operator", goes)), wires)
        held.update(at=stamp(now), off=off, failed=None if result["ok"] else result["why"])
        if result["ok"]:
            held["until"] = None if off else stamp(now + timedelta(minutes=SWITCH_MIN))
    armed = bool(held.get("until")) and moment(held["until"]) > now
    why = held.get("failed") or ("A planned stop took it back." if off else
                                 "This kind of switch cannot be turned off from here. Pause it on its own page before this "
                                 "computer is shut down." if _stopped(memory, now) else None)
    return {"armed": armed, "until": held.get("until"), "why": why}


# ------------------------------------------------------------------------------------------------ is anybody there?

def _drills(root, now):
    """The test alerts nobody has answered yet: {code: ask}. On disk, because another program sends them than hears the answer."""
    try:
        asks = common.read(_file(root, "drills.json"), {})
        return {code: ask for code, ask in asks.items() if ask["person"] and abs(since(ask["at"], now)) <= 24 * 3600}
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return {}


def _save_drills(root, asks):
    common.write(_file(root, "drills.json"), asks)


def drill(root, person_id, now, wires=None):
    """Send one person a test alert, the way a real one would come: {"person", "channel", "sent", "why"}.

    They count as reachable only once answers() has heard from them. Do it with the phone locked and on silent.
    """
    people = load(root)
    person = _person(people, person_id)
    if not person:
        raise ValueError(f"There is nobody called {common.words(person_id, 60)} on the list.")
    kept, why = _secrets(root), "They have no channel that can bring an answer back. Add Pushover, ntfy, Telegram or email."
    ways = sorted((one["by"] for one in person.get("channels") or [] if one["by"] in channels.READERS),
                  key=lambda by: not channels.CHANNELS[by]["wakes"])
    for by in ways:
        settings, wrong = _settings(root, person, by, kept)
        if wrong or not _can_answer(by, settings, True):
            why = f"{channels.CHANNELS[by]['title']}: {wrong[0]}" if wrong else why
            continue
        say = SAY[_language(person)]
        code = random_names.token_hex(4)
        message = dict(_buttons(["mine"], say), title=say["test_title"], text=say["test"].format(robot=say["robot"]), loud=True,
                       danger=False, at=now, code=code, incident="drill", level="now", kind="drill")
        result = channels.send([(by, settings, message)], wires)[0]
        if result["ok"]:
            line = {"person": person_id, "channel": by, "at": stamp(now)}
            asks = {old: ask for old, ask in _drills(root, now).items() if ask["person"] != person_id}
            _save_drills(root, dict(asks, **{code: _ask(line, "drill", message, result)}))
            return {"person": person_id, "channel": by, "sent": True, "why": None}
        why = result["why"]
    return {"person": person_id, "channel": None, "sent": False, "why": why}


def moved(root, old, new, now, wires=None):
    """Tell somebody, the way they were reached until now, that this was changed. Settings can be changed by an agent that was fooled,
    and whoever is silently taken off the list finds out on the night that nobody calls. `old` is the person as they were, `new` as
    they are now or None. Returns True when it reached them."""
    if not old:
        return False
    say, kept, now_there = SAY[_language(old)], _secrets(root), (new or {}).get("channels") or []
    what = "off_list" if not new else "ways" if any(way not in now_there for way in old.get("channels") or []) else "times" if any(
        old.get(key) != new.get(key) for key in ("hours", "roles", "may")) else None
    if not what:
        return False
    message = dict(_buttons([], say), title=say["changed_title"], text=say["changed"].format(robot=say["robot"], what=say[what]), loud=False,
                   danger=False, at=now, incident="settings", level="today", kind="changed")
    ways = [way for way in old.get("channels") or [] if what != "ways" or way not in now_there]
    ready = [(way["by"], *_settings(root, old, way["by"], kept, way)) for way in ways if way.get("by") not in ("screen", None)]
    sent = channels.send([(by, settings, message) for by, settings, wrong in ready if not wrong], wires)
    return any(one["ok"] for one in sent)


def reachable(people, now):
    """Who has answered a test in the last 35 days, and whether that covers the next 12 hours: {"ok", "say", "people"}.

    Email alone does not count, whoever answered it: it wakes nobody. Ask before the robot is left alone. `say` is one plain
    sentence, or None when there is nothing to say.
    """
    out = []
    for person in people["people"]:
        try:
            age = since(person.get("drilled"), now)
        except ValueError:
            age = None
        ways, on = [way["by"] for way in person.get("channels") or []], person.get("drilled_on")
        wakes = any(channels.CHANNELS.get(by, {}).get("wakes") for by in ways)
        why = ("has only channels that wake nobody" if not wakes
               else "has never answered a test alert" if age is None or on and on not in ways
               else "answered the last test alert by a channel that wakes nobody" if on and not channels.CHANNELS[on]["wakes"]
               else "last answered a test alert too long ago" if not -120 <= age <= DRILL_DAYS * 86400 else None)
        out.append({"person": person["id"], "name": common.words(person.get("name") or person["id"], 60), "ok": not why, "why": why})
    good = {one["person"] for one in out if one["ok"]}
    times = [now + timedelta(minutes=30 * n) for n in range(24)]
    cover = [{one["id"] for one in who(people, "operator", at)} & good for at in times]
    missing = [at for at, there in zip(times, cover) if not there]
    names = {one["person"]: one["name"] for one in out}
    if len(missing) == len(times):
        say = "Nobody can be reached in the next 12 hours. If something goes wrong, nobody knows until somebody looks."
    elif missing:
        ends = next((at for at in times if at > missing[0] and at not in missing), None)
        say = f"Nobody can be reached from {clock(missing[0])}" + (f" to {clock(ends)}." if ends else ".")
    elif len(set.union(*cover)) == 1:
        say = f"After {names[min(set.union(*cover))]}, nobody is told."
    else:
        say = None
    return {"ok": not missing, "say": say, "people": out}


CARD = {
    "en": ("THIS ROBOT STATION", "Call, in this order:", "Phone: ____________________", "KEEP CLEAR",
           "Stay outside {line}. Do not reach in, pull anything out or press start, even if it looks still. It can move by itself.",
           "THE RED BUTTON", "It is there to stop the robot. Press it whenever you think somebody could be hurt. You need "
           "not ask first. Even then, do not reach in. Once pressed, leave it pressed and call.",
           "IF ANYBODY IS HURT, OR THERE IS SMOKE OR FIRE", "Call {emergency} first. Then the people above.",
           "This station watches with cameras and records. It is not a safety system."),
    "es": ("ESTA ESTACIÓN DE ROBOT", "Llame, en este orden:", "Teléfono: ____________________", "NO SE ACERQUE",
           "Quédese fuera de {line}. No meta la mano, no saque nada y no pulse marcha, aunque parezca parado. Puede moverse solo.",
           "EL BOTÓN ROJO", "Está para detener el robot. Púlselo siempre que crea que alguien puede hacerse daño. No hace "
           "falta preguntar. Eso no quiere decir que se pueda meter la mano. Una vez pulsado, déjelo así y llame.",
           "SI HAY ALGUIEN HERIDO, HUMO O FUEGO", "Llame primero a {emergency}. Después a las personas de arriba.",
           "Esta estación mira con cámaras y registros. No es un sistema de seguridad."),
}


def card(root):
    """Plain text for a card on the cell, for whoever finds it at night. Phone numbers are left for a person to write in."""
    people = load(root)
    try:
        site = common.read(_file(root, "site.json"), {})
    except (OSError, ValueError):
        site = {}
    site = site if isinstance(site, dict) else {}
    call = [one for role in ("operator", "backup", "facility") for one in people["people"] if role in (one.get("roles") or [])]
    languages = ["en"] + ["es"] * any(_language(one) == "es" for one in people["people"])
    pages = []
    for language in languages:
        title, order, phone, clear, clear_text, red, red_text, hurt, hurt_text, not_safety = CARD[language]
        fill = {"line": _place(site, "line", language),
                "emergency": common.words(site.get("emergency") or SAY[language]["emergency"], 40)}
        names = [f"  {n}. {common.words(one.get('name') or one['id'], 60)}   {phone}"
                 for n, one in enumerate(dict((one["id"], one) for one in call).values(), 1)]
        pages.append("\n".join([title, "", order, *(names or [f"  1. ____________________   {phone}"]), "", clear,
                                clear_text.format(**fill), "", red, red_text, "", hurt, hurt_text.format(**fill), "", not_safety]))
    return "\n\n\n".join(pages) + "\n"
