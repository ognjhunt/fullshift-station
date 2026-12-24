"""What proves that trouble is over. Station works out every proof it can from evidence newer than the fix.

"It's fixed" is a claim, whoever says it. Each kind of trouble lists what has to be shown before work counts again
(kinds.KINDS, needs). This looks for each of those in what the station has seen since, and gives one of three answers:
passed, failed, or nothing yet. Nothing yet is never passed. What only a person can know is left for a person to say.
"""
from datetime import timedelta

from common import moment, spoken
from kinds import CHECKS

UNSEEN = ("camera_missing", "camera_frozen", "camera_dark", "camera_blurred", "camera_blocked")
A_PERSON = ("arm check", "area checked", "looked after", "records agree", "stock is there")


def able(cameras, robot, work):
    """What this station can show at all, given what it has. Everything else is left out of what an incident asks for,
    except what a person can say instead."""
    out = set(CHECKS)
    if not cameras:
        out -= {"fresh picture", "same view"}
    elif not any(one.get("marks") for one in cameras):
        out -= {"same view"}
    if not robot:
        out -= {"robot answers"}
    if not robot and not work:
        out -= {"running again"}
    if not work:
        out -= {"next unit good"}
    return out


def look_for(incident, seen, now):
    """[(check, passed, sentence)] for what can be told about this incident right now.

    seen: "looks" {camera: [{"at","age_s": of its picture,"on": [kinds seen], "off": [kinds looked for and not seen]}]} oldest first,
          "approved" {camera: when its view was last approved}, "fixed cameras" [names], "blind" [cameras without landmarks],
          "robot" {"at","state","fresh"} and "robot well since", "started" [when attempts began],
          "units" [{"result","started","ended","kind"}] oldest first, "setup" the newest setup or None,
          "clear" [signs of this incident that are off: when], "agent well at", "answered" {person: when}.
    """
    if not incident["fixed"]:
        return []
    fixed, out = moment(incident["fixed"]["at"]), []
    for check in incident["missing"]:
        found = PROOFS[check](incident, seen, fixed, now) if check in PROOFS else None
        if found:
            out.append((check, found[0], found[1]))
    return out


def _cameras(incident, seen):
    return [incident["part"]] if incident["part"] in seen["looks"] else list(seen["looks"])


def _two_new(name, seen, since):
    """The newest two looks at a picture that was itself taken since then, or []. A look at an old picture shows nothing new."""
    new = [one for one in seen["looks"][name] if moment(one["at"]) - timedelta(seconds=one.get("age_s") or 0) > since][-2:]
    return new if len(new) == 2 else []


def _clear(looks):
    return bool(looks) and all({"camera_missing", "camera_frozen"} <= set(one["off"]) and not set(one["on"]) & set(UNSEEN) for one in looks)


def _fresh_picture(incident, seen, fixed, now):
    names = _cameras(incident, seen)
    if not all(_clear(_two_new(name, seen, fixed)) for name in names):
        return None
    return (True, "New pictures from " + " and ".join(names) + ".") if names else None


def _same_view(incident, seen, fixed, now):
    names = [name for name in _cameras(incident, seen) if name in seen["fixed cameras"] or name == incident["part"]]
    began = moment(incident.get("since") or incident["opened"])                       # approved for the time before says nothing about this one
    for name in names:
        approved = moment(seen["approved"][name]) if seen["approved"].get(name) else None
        new = _two_new(name, seen, max(fixed, approved) if approved else fixed)
        if name in seen.get("blind", ()):                    # nothing in it can show that it is in place: a person has said so since
            if not approved or approved < began or not _clear(new) or any("camera_moved" in one["on"] for one in new):
                return None
        elif not new or not all("camera_moved" in one["off"] for one in new):
            return None
    if not names:
        return None
    again = [name for name in names if name in seen.get("blind", ()) or (moment(seen["approved"][name]) if seen["approved"].get(name) else began) > fixed]
    return True, ("The new view was approved and holds." if again else "Two new pictures match the approved view.")


def _robot_answers(incident, seen, fixed, now):
    well = seen.get("robot well since")
    if not well or not seen["robot"].get("fresh"):
        return None
    lasted = (now - max(fixed, moment(well))).total_seconds()
    return (True, f"Its controller has answered for {spoken(lasted)} without a fault.") if lasted >= 90 else None


def _running(incident, seen, fixed, now):
    robot = seen["robot"]
    if robot.get("fresh") and robot.get("state") == "running" and moment(robot["at"]) > fixed:
        return True, "The robot says it is working."
    if any(moment(at) > fixed for at in seen["started"]):
        return True, "A new attempt has begun."
    done = any(one["kind"] in ("work", "rehearsal") and (one.get("started") or one["ended"]) > fixed for one in seen["units"])
    return (True, "A unit was finished after it.") if done else None


def _unit(kind, good, bad):
    def find(incident, seen, fixed, now):
        for one in seen["units"]:
            begun = one.get("started") or one["ended"]
            if one["kind"] == kind and begun and begun > fixed and one["result"] in (good, bad):
                return one["result"] == good, f"{'The first unit' if kind == 'work' else 'A ' + kind} after it: {one['result']}."
        return None
    return find


def _cause(incident, seen, fixed, now):
    cause = incident["cause"]
    if not cause or cause["cause"] in ("cannot tell", None):
        return None
    if cause["who"] == "person":
        return True, f"{cause['by']}: {cause['cause']}."
    # The agent's reading is enough for the record when it rests on evidence, but not after a stop that protects people.
    if incident["reason"] in ("emergency_stop", "protective_stop", "safety_fault") or incident["level"] == "danger":
        return None
    return (True, f"By the agent, from the evidence: {cause['cause']}.") if cause.get("basis") in ("seen directly", "fits the evidence") else None


def _gone(sentence):
    def find(incident, seen, fixed, now):
        signs = seen["clear"]
        return (True, sentence) if signs and all(at and now - max(fixed, moment(at)) >= timedelta(seconds=30) for at in signs) else None
    return find


def _versions(incident, seen, fixed, now):
    setup = seen.get("setup")
    if setup and moment(setup["at"]) >= moment(incident.get("since") or incident["opened"]) - timedelta(minutes=10) and any(one.get("to") for one in setup["changed"].values()):
        return True, f"Setup {setup['id']} is written down."
    return None


def _agent(incident, seen, fixed, now):
    return (True, "It passed its own small test.") if seen.get("agent well at") and moment(seen["agent well at"]) > fixed else None


def _person(incident, seen, fixed, now):
    late = [name for name, at in seen["answered"].items() if at and moment(at) > fixed]
    return (True, f"{late[0]} answered.") if late else None


PROOFS = {
    "fresh picture": _fresh_picture, "same view": _same_view, "robot answers": _robot_answers, "running again": _running,
    "next unit good": _unit("work", "delivered", "not delivered"), "rehearsal": _unit("rehearsal", "delivered", "not delivered"),
    # The deliberately bad case is right when it is caught.
    "bad case": _unit("test", "not delivered", "delivered"),
    "cause written down": _cause, "source reads": _gone("It can be read again."), "back online": _gone("The internet is back."),
    "review clear": _gone("The camera review has nothing open."),
    "versions written down": _versions, "agent answers": _agent, "person answered": _person,
}
