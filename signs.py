"""From signs to incidents: how long is long enough, what belongs together, and what has come back.

Everything that can notice something hands in signs ("this camera has moved", "it has not moved", "cannot tell"). Most signs
are nothing: one bad picture, one lost packet. This decides which of them become an incident, and it is strict in three ways.
- A sign has to last as long as its kind asks for before anybody hears about it. One that comes and goes counts as well.
- One cause is one incident. What it explains is written into it, so that a cut cable is one message and not nine.
- A sign that nobody could check is neither good nor bad. It never opens an incident and never closes one.
"""
from datetime import timedelta

import incidents
from common import moment, spoken, stamp
from kinds import COVERS, KINDS, OVER_ALREADY, TOGETHER

BACK = 30 * 60              # seconds: the same trouble within this time of being over is the same incident again
COMES_AND_GOES = 4          # times within an hour: as real as one that stays
GRACE = 120                 # seconds after a fix before a sign that is still there counts against it
# Off shift nobody is told that the lights are out and the robot is quiet. These matter at any hour.
ANY_HOUR = ("power_cut", "theft_or_tampering", "private_data", "disk_low", "clock_wrong", "spill", "messages_not_arriving", "changed")


def one_time(sign):
    """A thing that happened once and is handed in once, as against something that is so until it is not."""
    return bool(sign.get("once"))


def settle(root, signals, now, memory, watching=True, shows=None, fixed_cameras=()):
    """Take in signs, open and update incidents. Returns the ids of the incidents that opened or came back just now."""
    signs, touched = memory.setdefault("signs", {}), []
    standing = {one["id"]: one for one in incidents.every(root, still_open=True)}
    for name in [name for name in standing if name not in memory.setdefault("known", [])]:
        if name in standing:                                 # somebody opened this one by hand since the last turn
            touched.append(name)
            _over_already(root, name, now)
            standing[name] = incidents.load(root, name)
            _explain(root, name, signs, standing, now)
    for one in signals:
        _note(signs, one, now)
    for key, sign in list(signs.items()):
        if not _ripe(sign, now):
            if sign.get("clear") and not sign.get("incident") and not _recent(sign, now):
                del signs[key]
            continue
        if not (watching or KINDS[sign["kind"]]["level"] == "danger" or sign["kind"] in ANY_HOUR or sign.get("told")):
            continue
        name = _place(root, sign, signs, standing, now, shows, fixed_cameras)
        if name:
            touched.append(name)
            standing[name] = incidents.load(root, name)
        if one_time(sign):
            del signs[key]                                   # it has been written down; a second one will be its own sign
    _cleared(root, signs, standing, now)
    memory["known"] = [name for name, one in standing.items() if not one["closed"]]
    return [name for name in dict.fromkeys(touched) if name in standing]


def _note(signs, one, now):
    kind = one["kind"] if one["kind"] in KINDS else "other"
    at, key = one.get("at") or stamp(now), f"{kind}|{one.get('part') or ''}"
    if one_time(one):
        key += f"|{at}|{one.get('seen', '')[:40]}"           # each time it happens is its own sign
    sign = signs.get(key)
    if one["on"] is None:
        return
    if one["on"]:
        good = one.get("last_good")
        if good and moment(good) > now:                      # a robot's own clock runs ahead of ours: then this is no moment at all
            good = None
        if sign is None or sign.get("clear") or one.get("happened") and moment(at) > moment(sign["last"]):      # it happened once more
            starts = [at] + [then for then in (sign or {}).get("starts", []) if (now - moment(then)).total_seconds() < 3600]
            sign = signs[key] = {"kind": kind, "part": one.get("part"), "first": at, "looks": 0, "starts": starts[:12], "once": one_time(one),
                                 "happened": bool(one.get("happened")),
                                 "told": bool(one.get("told")), "incident": (sign or {}).get("incident"),
                                 "last_good": (sign or {}).get("last_good") if len(starts) >= COMES_AND_GOES and not (sign or {}).get("incident") else None}
        sign.update(looks=sign["looks"] + 1, last=at, seen=one["seen"], evidence=(one.get("evidence") or [])[:12],
                    numbers=one.get("numbers") or {}, last_good=sign.get("last_good") or good)
    elif sign is not None:
        if sign.get("clear"):
            sign["clear_looks"] += 1
        else:
            sign.update(clear=at, clear_looks=1)


def _recent(sign, now):
    return any((now - moment(then)).total_seconds() < 3600 for then in sign["starts"])


def _ripe(sign, now):
    if len(sign["starts"]) >= COMES_AND_GOES and _recent(sign, now) and not sign.get("incident"):
        return True
    if sign.get("clear"):
        return False
    seconds, looks = KINDS[sign["kind"]]["lasts"]
    return sign["looks"] >= looks and (now - moment(sign["first"])).total_seconds() >= seconds


def _place(root, sign, signs, standing, now, shows, fixed_cameras):
    """Put a sign that counts where it belongs. Returns the incident's id when that is news."""
    kind, part = sign["kind"], sign["part"]
    mine = sign.get("incident")
    if mine in standing:
        one = standing[mine]
        if one["fixed"] and moment(sign["last"]) > moment(one["fixed"]["at"]) + timedelta(seconds=GRACE):
            incidents.add(root, mine, "seen again", now, kind=kind, part=part, seen=sign["seen"], evidence=sign["evidence"], trouble=True)
            _over_already(root, mine, now)
            return mine
        return None
    if mine and not one_time(sign):
        over = incidents.load(root, mine)
        # Somebody said this is nothing, or accepted it as it is. It has to go away once before it can be news again.
        # Where it had only been written into other trouble, nobody has said a word about it: then it is news.
        same = over and ((over["kind"], over["part"]) == (kind, part) or _was_all_of_them(over, sign))
        # What began again after the repair, a minute before somebody released it, nobody had seen: that is news as well.
        known = over and (over["fixed"]["at"] if over["why"] == "released" and over["fixed"] else over["closed"])
        if same and over["why"] in ("false alarm", "released") and moment(sign["first"]) <= moment(known):
            return None
    if (one_time(sign) or sign.get("happened")) and _told_before(root, sign):
        return None

    together = TOGETHER.get(kind)
    if together and len(fixed_cameras) >= 2:                 # every fixed view moved at once: then it was not the cameras
        others = [signs.get(f"{kind}|{name}") for name in fixed_cameras]
        # Pictures of another size show nothing about where anything is: one setting was changed for all of them.
        # And where somebody has just said that it was nothing for all of them, one that had moved before that is alone again.
        settled = [other for other in others if other and _was_all_of_them(incidents.load(root, other["incident"]) if other.get("incident") else None, other)]
        if not [one for one in settled if one is not sign] and all(
                other and not other.get("clear") and "wide" not in (other.get("numbers") or {}) for other in others):
            for other in others:
                other["incident"] = None
            earlier = [one for one in standing.values() if one["kind"] == kind]
            found = [one["id"] for one in standing.values() if one["kind"] == together]
            # The bench moved when the first of them saw it, whichever camera is looked at last.
            begun = min(others, key=lambda one: moment(one.get("last_good") or one["first"]))
            says = ("Every fixed camera went dark at about the same time." if together == "lights_out" else
                    "Every fixed camera sees the same scene in another place.")
            if found:
                incidents.add(root, found[0], "seen again", now, kind=kind, seen=says, last_good=begun.get("last_good"), began=begun["first"])
            name = found[0] if found else _open(root, together, None, says, dict(sign, last_good=begun.get("last_good"), first=begun["first"]),
                                                now, shows)
            for other in others:
                other["incident"] = name
            for one in earlier:
                incidents.join(root, one["id"], name, now, "it was the same in every fixed camera")
                standing.pop(one["id"], None)
            standing[name] = incidents.load(root, name)
            _explain(root, name, signs, standing, now)
            return None if found else name

    for one in standing.values():                            # the same trouble again, or something this one explains
        if (one["kind"] == kind and one["part"] == part) or kind in COVERS.get(one["kind"], ()):
            sign["incident"] = one["id"]
            incidents.add(root, one["id"], "seen again", now, kind=kind, part=part, seen=sign["seen"], evidence=sign["evidence"],
                          last_good=sign.get("last_good"), began=sign["first"], trouble=bool(one["fixed"]) and one["kind"] == kind)
            _over_already(root, one["id"], now)
            return None

    before = _just_over(root, kind, part, now)
    if before:
        sign["incident"] = before["id"]
        incidents.add(root, before["id"], "reopened", now, began=sign["first"], last_good=sign.get("last_good"), seen=sign["seen"],
                      why=f"It came back after {spoken((now - moment(before['closed'])).total_seconds())}: {sign['seen']}")
        _over_already(root, before["id"], now)
        return before["id"]

    name = sign["incident"] = _open(root, kind, part, sign["seen"], sign, now, shows)
    standing[name] = incidents.load(root, name)
    _explain(root, name, signs, standing, now)
    return name


def _was_all_of_them(over, sign):
    """Was this one sign of a thing that every fixed camera saw at once (the bench, the lights), and is that over? Trouble that this camera
    had on its own before then is another matter: nobody has said a word about that."""
    return bool(over and over["closed"] and over["kind"] == TOGETHER.get(sign["kind"]) and moment(sign["first"]) <= moment(over["closed"])
                and not (over["why"] == "false alarm" and any(each["own"] and (each["kind"], each["part"]) == (sign["kind"], sign["part"])
                                                              for each in over["also"])))


def _explain(root, name, signs, standing, now):
    """What was open already and is explained by this one becomes part of it."""
    for one in list(standing.values()):
        if one["id"] != name and one["kind"] in COVERS.get(standing[name]["kind"], ()) and not one["fixed"]:
            incidents.join(root, one["id"], name, now)
            standing.pop(one["id"], None)
            for other in signs.values():
                if other.get("incident") == one["id"]:
                    other["incident"] = name


def _open(root, kind, part, seen, sign, now, shows):
    count = len(sign["starts"])
    if count >= COMES_AND_GOES:
        seen = f"{seen} It has come and gone {count} times within an hour."
    name = incidents.open_incident(root, kind, now, seen, part=part, last_good=sign.get("last_good"), began=sign["first"], evidence=sign["evidence"],
                                   reason=(sign["numbers"] or {}).get("reason"), numbers=sign["numbers"], shows=shows,
                                   who="person" if sign.get("told") else "station", by=sign.get("by") or "Station")
    _over_already(root, name, now)
    return name


def _told_before(root, sign):
    """Is this thing that happened once already written down? After the watch lost its memory it reads old lines as if they were new."""
    what = (sign["first"], sign["kind"], sign["part"])
    return any((line.get("began"), line.get("kind") or one["kind"], line.get("part", one["part"])) == what
               for one in incidents.every(root) for line in one["events"])


def _over_already(root, name, now):
    """Some things are over by the time anybody hears of them, each time they happen. Nobody has to say "fixed": it is only to be proved."""
    one = incidents.load(root, name)
    if one["kind"] in OVER_ALREADY and not one["fixed"] and not one["closed"]:
        incidents.add(root, name, "fixed", now, what=OVER_ALREADY[one["kind"]])


def _just_over(root, kind, part, now):
    for one in incidents.every(root):
        if (one["kind"] == kind and one["part"] == part and one["closed"] and one["why"] != "false alarm"
                and not one["why"].startswith("part of ") and 0 <= (now - moment(one["closed"])).total_seconds() < BACK):
            return one
    return None


def _cleared(root, signs, standing, now):
    """When everything an incident was opened for has gone away by itself, say so. Then the usual proof is asked for."""
    for name, one in standing.items():
        if one["fixed"] or one["closed"]:
            continue
        mine = [sign for sign in signs.values() if sign.get("incident") == name]
        if mine and all(sign.get("clear") and sign["clear_looks"] >= 2 and not _coming_and_going(sign, now) for sign in mine):
            incidents.add(root, name, "fixed", now, what="It cleared without anybody saying what they did.")
    for key, sign in list(signs.items()):                    # signs of incidents that are over and gone are forgotten
        if sign.get("clear") and sign.get("incident") and sign["incident"] not in standing and not _recent(sign, now):
            del signs[key]


def _coming_and_going(sign, now):
    """A loose cable looks healed between two losses. It has to hold for ten minutes before that means anything."""
    return len(sign["starts"]) >= COMES_AND_GOES and (now - moment(sign["clear"])).total_seconds() < 600
