"""What the robot does and how it ended, in words for somebody who has never seen a robot. No AI is asked for it.

The AI that works says with each call in a few words what it does and how many come after it (`WORDS`). Where it does not, its
steps tell. Whatever goes wrong has one sentence here, and that says what to do, never in which state the program is.
"""

import errno
import re

from .files import Trouble

WORDS = {
    "say": {"type": "string", "description": "What you do with this call, for the person who watches: two to seven plain words that begin with the "
            "doing and name the thing, such as: Going over the red cube"},
    "left": {"type": "integer", "description": "Only when the job is the same with one thing after the other: how many come after the one that you work on now. "
             "Leave it out if you do not know"}}
FINISH = ("One or two short, plain sentences to the person at the robot, without places or numbers of these tools. When it is done: what you did. When you could not: first what is the matter, "
          "such as \"I could not pack this jar.\", then what they can do about it, such as \"It has no lid. Put one on, or take the jar away.\"")
LINE, NOTE, TITLE = 60, 300, 70  # characters
LONG = 8  # seconds without a call, after which the robot says that it thinks
COUNTS = ("", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve")
NUMBER = r"-?\d+(?:\.\d+)?"
UNIT = r"(?:\s*(?:mm|cm|m|degrees|°)\b)?"
PLACE = re.compile(rf"\s*(?:\b(?:at|to|near|towards)\s+)?\(?\b[xyz]\s*[=:]?\s*{NUMBER}{UNIT}(?:\s*(?:,|and)?\s*(?:[xyz]|down|turn|open)\s*[=:]?\s*{NUMBER}{UNIT})*\)?", re.I)
PAIR = re.compile(rf"\s*(?:\b(?:at|to|near|towards)\s+)?[(\[]\s*{NUMBER}(?:\s*,\s*{NUMBER})+\s*[)\]]")
SIDES = ("left", "right")
BACK = re.compile(r",? so the arms stay where they are|\s*\bBring (?:them|the arms) back\b[^.]*\.")  # what a hold asks for is done by the time its try is told of

# What to do once the arm is back, for what had stopped it. The first are on somebody's own bench only.
MONEY, KEY = "Put money on your AI account.", "The AI does not take my key any more."
THEN = {"money": MONEY, "key": KEY, "internet": "Please check the internet.", "sleep": "Please keep the computer open.",
        "camera": "Please plug my camera in again.", "page": "Please keep this page open.", "long": "It took me too long.", "busy": "The AI has too much to do now."}
HOW = {"key": "Close Fullshift and open it again. Then I ask for a new one.", "money": "For Gemini: aistudio.google.com/billing.", "busy": "Try again in a minute."}

FULL, BROKEN = "This computer's disk is full.", "Something in me went wrong. Close Fullshift and open it again."


def full(problem):
    """Whether something could not be written because the disk takes no more."""
    return isinstance(problem, OSError) and problem.errno == errno.ENOSPC


def raw(problem):
    """What a person reads when the program could not go on. Only a `Trouble` was written for them. All else is for the program's log."""
    if isinstance(problem, Trouble):
        return str(problem)
    print(f"{type(problem).__name__}: {problem}", flush=True)
    return FULL if full(problem) else BROKEN


def _less(text):
    """Without places, numbers in brackets and line ends."""
    text = PAIR.sub("", PLACE.sub("", " ".join(str(text or "").split()).replace("`", "")))
    return re.sub(r"\s+([.,])", r"\1", " ".join(text.split()))


def _short(text, most):
    if len(text) <= most:
        return text
    whole = re.match(rf"(.{{20,{most - 1}}}[.!?])\s", text) if most > LINE else None  # whole sentences where there are some
    return whole[1] if whole else text[: most - 1].rsplit(" ", 1)[0].rstrip(" ,;:.") + " …"


# ---------------------------------------------------------------- while it works

def line(events, seconds=0):
    """What it does now, such as "Going over the red cube". `seconds` is how long this try takes already."""
    newest = events[-1] if events else {}
    if newest.get("kind") == "answer" and seconds - (newest.get("at") or seconds) > LONG:
        return "I am thinking"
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
        return {"finish": "Going back to rest", "job": "Reading the job"}.get(event.get("tool"), "Looking")
    return "Working"


def left(events, seconds=0):
    """How much comes after this, if the job is one for which that can be said: "Two more after this one. About three minutes.\""""
    if line(events, seconds) == "I am thinking":
        return "I can move at any moment."
    told = [(event.get("at") or 0, event["given"]["left"]) for event in events or () if event.get("kind") == "call" and isinstance(event.get("given"), dict)
            and type(event["given"].get("left")) is int and 0 <= event["given"]["left"] <= 100]
    if not told or not told[-1][1]:
        return ""
    more, first = told[-1][1], told[0]
    words = f"{COUNTS[more] if more < len(COUNTS) else more} more after this one."
    done = first[1] - more
    since = next(at for at, one in told if one == more)
    if done > 0:  # by the ones that it has finished
        minutes = max(1, round((more + 1) * since / done / 60))
        words += f" About {COUNTS[minutes].lower() if minutes < len(COUNTS) else minutes} minute{'' if minutes == 1 else 's'}."
    return words


def _steps(steps):
    """From the steps alone nobody knows which thing it is, but what the hand does."""
    steps = [step for step in steps if isinstance(step, dict)] if isinstance(steps, list) else []
    hands = [[step.get(side) for step in steps if isinstance(step.get(side), dict)] for side in SIDES]
    hand = max(hands, key=len) or steps  # an arm on a desk has only one, and no name for it
    wide, high = ([step[key] for step in hand if type(step.get(key)) in (int, float)] for key in ("open", "z"))
    if len(wide) > 1 and wide[-1] < max(wide) or len(wide) == 1 and wide[0] < 50 and len(hand) > 1:
        return "Picking something up"
    if len(wide) == 1 and len(hand) == 1:
        return "Closing my hand" if wide[0] < 50 else "Opening my hand"
    if wide and wide[-1] >= 50 and high and len(high) > 1 and high[-1] > min(high):
        return "Putting something down"
    return "Moving"


# ---------------------------------------------------------------- what went wrong on the way (`station.rules`)

WRONG = {"Dropped": "Something fell down.", "Missed": "My hand closed on nothing three times.", "Slow": "This took longer than usual.", "Broken": "Something is broken.",
         "Spilled": "Something was spilled.", "Person": "Somebody was near my arms.", "Strange": "Something lies here that is not part of the job.",
         "Doubt": "Something does not look right.", "Gave up": "I could not finish."}
DOES = {"pick it up first": "I pick it up first.", "set it aside": "I set it aside first.", "leave it": "I leave it where it is.", "ask": "I ask you first.", "stop": "I stop now."}
DID = {"picked up": "I picked it up again.", "set aside": "I set it aside.", "left": "I left it where it is.", "asked": "I did what you said.", "not so": "I looked again and saw nothing wrong."}
CARE = {"Broken": "Use a brush and a dustpan, not your hands.", "Spilled": "I cannot say what it is, or whether it is harmful.", "Person": "", "Doubt": "Please look at it.", "Gave up": "Please look at it."}
OWN = ("On hold", "Gave up")  # these the page tells in its own way


def wrong(row):
    """One row of `station.rules` in one or two short sentences: what it is, and what the robot does or did about it."""
    title = WRONG.get(row["word"]) or row["word"].rstrip(".") + "."
    if row["state"] == "settled":
        return " ".join(filter(None, (title, DID.get(row["how"]))))
    rule = row["rule"].lower()
    return f"{title} {DOES['stop'] if row['state'] == 'person' else next((says for do, says in DOES.items() if rule.startswith(do)), 'I deal with that first.')}"


ASIDE = {"Dropped": "it fell down", "Doubt": "something was not right with it"}


def aside(rows):
    """What a batch put out of the way and why, in one sentence, or "". The note is by the AI that did it."""
    things = []
    for row in rows:
        note = _short(_less(row["note"]).replace(". ", ", ").rstrip("."), TITLE)
        note = re.sub(r"^(The|An?|One|It|Something)\b", lambda word: word[0].lower(), note)
        things.append(f"{note} ({ASIDE.get(row['word']) or row['word'][:1].lower() + row['word'][1:]})")
    n = len(things)
    return f"{COUNTS[n] if n < len(COUNTS) else n} thing{' lies' if n == 1 else 's lie'} aside: {'; '.join(things)}." if n else ""


def matters(row):
    """The same for a person who has to look at it: {"id", "title", "words", "care", "tell"}. `tell` is who is told besides them."""
    return dict(id=row["id"], title=WRONG.get(row["word"]) or row["word"].rstrip(".") + ".", words=row["words"], care=CARE.get(row["word"], "Please put it right."),
                tell=[who for who in row["to"] if who != "here"], sent=row["sent"])


# ---------------------------------------------------------------- how it ended

def over(row, desk=False, events=(), cause=None):
    """How a try ended, for the page: {"id", "how", "title", "words"}, "left" where the AI said whether there is more to do, and "right"
    and "lesson" once somebody said so.

    `how` is "done", "not" (the AI could not), "unsure" (somebody has to look), "stopped" by a person, or "broke" by one of `THEN`.
    `events` of the try tell whether anything has moved, and whether the AI had said that it is done before it gave up, because a
    second look at the pictures did not agree. `cause` is what the program itself knows of the end."""
    done, ended, note = row.get("done"), row.get("ended"), _short(_less(row.get("note")), NOTE)
    calls = [event for event in events if event.get("kind") == "call"]
    doubted = any(event.get("tool") == "finish" and (event.get("given") or {}).get("done") is True for event in calls)
    title, words, look = "", note, row.get("look") or {}
    if done is True and look.get("job") == "wrong":  # an AI that did not do the work has looked too (`station.rules`)
        how, title, words = "unsure", "Is it done?", _more(note, "A second look says no, so please look.")
    elif done is True:
        how, title = "done", "Done."
    elif row.get("said") or doubted and ended == "finished":
        how, title = "unsure", "Is it done?"
        words = _more(note, "The pictures do not show it clearly, so please look." if doubted or row.get("checked") is False else "Nobody could check it, so please look.")
    elif row.get("checked"):
        how, title, words = "unsure", "Is it done?", _more(note, "By the pictures it looks done, so please look.")
    elif done is None and ended == "finished":
        how, title, words = "unsure", "Is it done?", "Please look."
    elif ended == "finished":
        how = "not"
        title, words = matter(note)
    else:
        cause = cause or (failed(row, desk) if ended == "failed" else "long" if ended == "out of time" else None)
        moved = any(event.get("tool") == "move" for event in calls)
        how = "stopped" if ended == "stopped" and not cause else "broke"
        title, words = (THEN.get(cause) or "I stopped in the middle.") if how == "broke" else "Stopped.", "" if moved or how == "broke" else "I had not moved yet."
        if "too hot" in str(row.get("why")):
            title, words = "My motors are too hot.", "Give them a few minutes."
        elif cause == "internet" and not desk:
            words = "If that does not help, call Fullshift."
            if row.get("away") is False:  # it was reached, so nobody has to look for the internet
                title, words = "The AI did not work.", "Call Fullshift."
            if "MemoryError" in str(row.get("why")):
                title, words = "I stopped in the middle.", note
        elif not cause and (ended == "stuck" or ended == "ended" and not desk):
            words = note
        if desk:
            words = HOW.get(cause, words)
        if row.get("fault"):
            words = _less(BACK.sub("", row["fault"]))
    if row.get("saw"):  # what the program itself has noticed on the way (`agent.Hands.saw`), whatever the AI says of it
        words = _more(words, "I noticed: " + " ".join(row["saw"]))
    return dict({key: row[key] for key in ("right", "lesson", "left") if key in row}, id=row.get("id"), how=how, title=title, words=words)


def matter(note):
    """An AI that could not do it says first what is the matter: that is the heading. The rest is what a person can do."""
    first = re.match(rf"(.{{8,{TITLE}}}?[.!?])(?:\s+(.*))?$", note, re.S)
    return (first[1], first[2] or "") if first else ("I could not do it.", note)


def gave_up(row, events=()):
    """{"right": False} when the AI itself says that it could not, ran out of time, fell silent or got stuck. Nobody is asked then, and without
    this only the good tries would be counted. An AI that says it is done is never believed here."""
    alone = row.get("ended") in ("finished", "out of time", "ended", "stuck") and not row.get("fault") and not row.get("batch")
    return {"right": False} if alone and over(row, events=events)["how"] in ("not", "broke") else {}


def _more(text, more):
    return (text + ("" if text[-1] in ".!?" else ".") + " " if text else "") + more


def unpaid(why):
    """Whether an AI's refusal means that the money is gone. The same number, 429, also stands for too many questions in one minute."""
    low = why.lower()
    return " 402" in low or "credits are depleted" in low or "insufficient" in low and "quota" in low


def failed(row, desk):
    """Why the AI did not answer: one of `THEN`. Whose account it is decides what somebody can do."""
    why = str(row.get("why"))
    code = re.search(r"answered (\d{3})", why)
    if not desk or not code:
        return "internet"
    if unpaid(why):
        return "money"
    if code[1] == "400" and "api key" in why.lower():  # so Google says it
        return "key"
    return {"401": "key", "403": "key", **dict.fromkeys(("429", "500", "502", "503", "504", "529"), "busy")}.get(code[1], "internet")
