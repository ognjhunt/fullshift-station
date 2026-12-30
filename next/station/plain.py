"""What the robot does and how it ended, in words for somebody who has never seen a robot. No AI is asked for it.

The AI that works says with each call in a few words what it does (`SAY`, a word of its tools). Where it does not, its steps tell.
"""

import re

SAY = {"type": "string", "description": "What you do with this call, for the person who watches: two to seven plain words that begin with the "
       "doing and name the thing, such as: Going over the red cube"}
LINE, NOTE = 60, 300  # characters
NUMBER = r"-?\d+(?:\.\d+)?"
UNIT = r"(?:\s*(?:mm|cm|m|degrees|°)\b)?"
PLACE = re.compile(rf"\s*(?:\b(?:at|to|near|towards)\s+)?\(?\b[xyz]\s*[=:]?\s*{NUMBER}{UNIT}(?:\s*(?:,|and)?\s*(?:[xyz]|down|turn|open)\s*[=:]?\s*{NUMBER}{UNIT})*\)?", re.I)
PAIR = re.compile(rf"\s*(?:\b(?:at|to|near|towards)\s+)?[(\[]\s*{NUMBER}(?:\s*,\s*{NUMBER})+\s*[)\]]")
SIDES = ("left", "right")


def _less(text):
    """Without places, numbers in brackets and line ends."""
    text = PAIR.sub("", PLACE.sub("", " ".join(str(text or "").split()).replace("`", "")))
    return re.sub(r"\s+([.,])", r"\1", " ".join(text.split()))


def _short(text, most):
    if len(text) <= most:
        return text
    whole = re.match(rf"(.{{20,{most - 1}}}[.!?])\s", text) if most > LINE else None  # whole sentences where there are some
    return whole[1] if whole else text[: most - 1].rsplit(" ", 1)[0].rstrip(" ,;:.") + " …"


def line(events):
    """What it does now, such as "Going over the red cube"."""
    for event in reversed(events or ()):
        if event.get("kind") == "second":
            return "Looking at the result"
        if event.get("kind") != "call":
            continue
        given = event["given"] if isinstance(event.get("given"), dict) else {}
        said = re.sub(r"^(?:now,?\s+)?(?:i am|i'm|i will|i'll|the robot is|we are)\s+(?:now\s+)?", "", _less(given.get("say") if isinstance(given.get("say"), str) else ""), flags=re.I)
        said = _short(said.strip(" .:!"), LINE)
        if said:
            return said[0].upper() + said[1:]
        if event.get("tool") == "move":
            return _steps(given.get("steps"))
        return {"finish": "Going back to rest", "job": "Reading the job", "ask": "It has a question"}.get(event.get("tool"), "Looking")
    return "Working"


def _steps(steps):
    """From the steps alone nobody knows which thing it is, but what the hand does."""
    steps = [step for step in steps if isinstance(step, dict)] if isinstance(steps, list) else []
    hands = [[step.get(side) for step in steps if isinstance(step.get(side), dict)] for side in SIDES]
    hand = max(hands, key=len) or steps  # an arm on a desk has only one, and no name for it
    wide, high = ([step[key] for step in hand if type(step.get(key)) in (int, float)] for key in ("open", "z"))
    if len(wide) > 1 and wide[-1] < max(wide) or len(wide) == 1 and wide[0] < 50 and len(hand) > 1:
        return "Picking something up"
    if len(wide) == 1 and len(hand) == 1:
        return "Closing the hand" if wide[0] < 50 else "Opening the hand"
    if wide and wide[-1] >= 50 and high and len(high) > 1 and high[-1] > min(high):
        return "Putting something down"
    return "Moving"


def over(row, desk=False, events=()):
    """How a try ended, for the page: {"id", "how": "done", "not", "unsure" or "stopped", "words", "left" where the AI
    said whether there is more to do, and "right" and "lesson" once somebody said so}.
    `events` of the try tell whether the AI had said that it is done before it gave up, because a second look at the pictures did not agree."""
    doubted = any(event.get("kind") == "call" and event.get("tool") == "finish" and (event.get("given") or {}).get("done") is True for event in events)
    ended, done, note = row.get("ended"), row.get("done"), _short(_less(row.get("note")), NOTE)
    if done is True:
        how = "done"
    elif row.get("said") or doubted and ended == "finished":
        how, note = "unsure", _more(note, "The pictures do not show it clearly, so please look yourself." if doubted or row.get("checked") is False
                                    else "Nobody could check it, so please look yourself.")
    elif row.get("checked"):
        how, note = "unsure", _more(note, "By the pictures it looks done, so please look yourself.")
    elif done is None and ended == "finished":
        how, note = "unsure", "Please look yourself."
    elif ended == "stopped":
        how, note = "stopped", "" if note == "It was stopped." else note  # by a person, or by what the program says in the note
    else:
        how = "not"
        if ended != "finished":
            note = {"failed": _silent(row, desk), "out of time": "It took too long.", "ended": "It stopped in the middle and did not say why."}.get(ended, note)
    return dict({key: row[key] for key in ("right", "lesson", "left") if key in row}, id=row.get("id"), how=how, words=note)


def gave_up(row, events=()):
    """{"right": False} when the AI itself says that it could not, ran out of time or fell silent. Nobody is asked then, and without
    this only the good tries would be counted. An AI that says it is done is never believed here."""
    alone = row.get("ended") in ("finished", "out of time", "ended") and not row.get("fault") and not row.get("batch")
    return {"right": False} if alone and over(row, events=events)["how"] == "not" else {}


def _more(text, more):
    return (text + ("" if text[-1] in ".!?" else ".") + " " if text else "") + more


def _silent(row, desk):
    """The AI did not answer. Whose account it is decides what somebody can do."""
    code = re.search(r"answered (\d{3})", str(row.get("why")))
    if row.get("fault"):
        return _less(row["fault"])
    if desk and code and code[1] in ("401", "403"):
        return "The AI did not take the key."
    if desk and code and code[1] in ("402", "429"):
        return "The AI says that your account is at its limit. Look at its credit, or wait a minute."
    return "The AI did not answer. See whether this computer is on the internet, then try again." + ("" if desk else " If that does not help, call Fullshift.")
