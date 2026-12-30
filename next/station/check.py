"""The checker: a second AI, apart from the one that works. After each round it looks at the pictures and answers a few
closed questions about them (`station.decide`). What follows from that is up to `station.batch`, never to an AI.

Fullshift chooses it like the other one. It comes with the check-in, lies beside it in `.checker.json`, and the site
neither chooses it nor sees it. The AI that works never judges its own work.

Each answer becomes yes (True), no (False) or not sure (None) by two lines. They fit gemini-decision-2 and were set with 76 pictures of
the practice table (29 December 2026). They have to be measured again with pictures of real tables, and with any other AI.
"""

from pathlib import Path

from . import decide
from .files import read_json, write_json

FILE = ".checker.json"
WAIT = 10.0  # seconds. The arms rest meanwhile, so nothing hurries
SIGNS = ("person", "view", "camera", "strange", "fell")  # none of these may be so when the next round begins
CLEAR = "clear"
USUAL = 0.3, 0.7  # up to the first number it is no, from the second one on it is yes
LINES = {"camera": (0.15, 0.7)}  # a push of a few pixels is seen only by half
BEFORE, DURING = "before", "a moment ago"

CELL = {
    "person": {
        "ask": "Is a hand, an arm or another part of a person in one of the pictures from now?", "yes": "Also when only fingers, a glove or a sleeve are in it.",
        "no": "There are only robot arms with their grippers, things, shadows and spots of light."},
    "strange": {
        "ask": "Does something lie on the table now that this job has nothing to do with?", "yes": "Such as a tool, a cup, a phone, a cloth or a roll of tape.",
        "no": "Only robot arms, things that the job names, what they go into, shadows and spots of light. More things of the job than before are fine."},
    "view": {"ask": "How good is the worst of the pictures from now?", "one_of": {
        CLEAR: "Things and table can be told apart, also when the light has another colour, is weaker or throws long shadows.",
        "too dark": "Hardly anything can be seen.", "too bright": "Things vanish in white light.",
        "foggy": "Milky or blurred, as through a wet or dirty lens.", "covered": "Something hangs or stands right before the camera."}}}
SINCE = {  # these compare with the picture from before the round
    "camera": {
        "ask": f'Was the camera above itself moved or turned since "{BEFORE}"?',
        "yes": "The edges of the table and the feet of the robot arms stand elsewhere in the picture.",
        "no": "The table and the feet of the arms stand in the same place. Only things, what they go into, arms or the light have changed."},
    "fell": {
        "ask": "Did a thing of the job fall off the table, or roll to where the robot cannot get it?",
        "yes": f'A thing that lay on the table in "{BEFORE}" is on the floor or half over the edge now, or is nowhere to be seen.',
        "no": "Every thing lies on the table or where the job wants it. One that only lies on its side or in another place on the table is no such thing."},
    "right": {
        "ask": "Was the last round done right?",
        "yes": f'What one round says has been done since "{BEFORE}", and it lies as "Right when" says. New things that wait elsewhere do not matter.',
        "no": f'Nothing has changed since "{BEFORE}", or the thing of this round lies wrong, beside its goal, on a rim, or is gone.'}}
AGAIN = {  # the second look asks the other way round as well
    "wrong": {
        "ask": "Did something go wrong in the last round, or was nothing done?",
        "yes": f'It is as "Wrong when" says, or the table looks the same as "{BEFORE}".',
        "no": f'One round more has been done than in "{BEFORE}", and nothing lies wrong. New things that wait their turn are not wrong.'}}
LEFT = {"ask": "Is anything left to do for one more round?", "yes": 'At least one thing still waits, also one that the folded arms hide now. It is not yet as "Over when" says.',
        "no": 'It is as "Over when" says: nothing waits any more.'}
OVER = {"ask": 'Is it all over, as "Over when" says?', "yes": "Not one thing of the job waits on the table any more.", "no": "At least one thing of the job still waits."}


def keep(folder, entry):
    """Take over the checker that Fullshift chose: name, kind, url, model, key and price, as `decide.make` wants it. None takes it away."""
    if entry is not None:
        decide.make(entry)  # refuses what cannot work
        entry = {**{k: entry[k] for k in ("name", "kind", "url", "model")}, "key": str(entry.get("key") or ""), "price": entry.get("price") or {}}
    if (entry or {}) != read_json(Path(folder) / FILE):
        write_json(Path(folder) / FILE, entry or {}, private=True)


def current(folder):
    """The checker in use, or None."""
    row = read_json(Path(folder) / FILE)
    return decide.make(row, WAIT) if isinstance(row, dict) and row.get("url") else None


def asked(before, again):
    """What is asked at one look. Without a picture from before there was no round yet."""
    return {**CELL, **({"left": LEFT, **SINCE} if before else {}), **({"over": OVER, **AGAIN} if before and again else {})}


def notes(job, before, during=None):
    parts = (("The job", "do"), ("One round is", "round"), ("Over when", "over"), ("Right when", "right"), ("Wrong when", "wrong"))
    lines = ["Robot arms work at a table, one round after the other.", *(f"{name}: {job[key]}" for name, key in parts if job.get(key))]
    lines += [f"Also: {lesson}" for lesson in job.get("lessons") or ()]
    if job.get("aside"):
        lines.append(f"The robot has put this out of the way, because something went wrong with it: {'; '.join(job['aside'])}. It stays where it lies and is no part of the job any "
                     "more: nothing of it is left to do, it is not strange there, and it makes no round wrong.")
    lines.append(f'"{BEFORE}" is the table from above just before the last round. All other pictures are from now, after it.' if before
                 else "The first round has not begun yet. All pictures are from now.")
    if during:
        lines.append(f'"{DURING}" is from the end of the last round, when an arm was still stretched out. It shows what lies on the part of the table that the folded arms hide now.')
    return "\n".join([*lines, "The robot's own arms lie folded at the edge, and may hide a thing in part. Somebody may put out more things of the job at any time: "
                      "that is fine and makes no round wrong. The cameras see tall things at a slant: the top of one that stands inside may be drawn over the rim. "
                      "What counts is where its foot stands. On the rim or behind it is not inside."])


def look(ai, job, now, before=None, again=False, during=None):
    """One look at the newest pictures, with the one from before the round and one from its end, while an arm was still out: {"says": {name: True, False or None}, "chances": ..., "tokens", "usd", "seconds"}.

    Raises `decide.NoAnswer` when none comes in time.
    """
    old = {name: picture for name, picture in ((BEFORE, before), (DURING, during)) if picture}
    found = ai.decide(asked(before, again), {**old, **now}, notes(job, before, during))
    chances = {name: _chance(name, answer) for name, answer in found["answers"].items()}
    return dict(says={name: _word(name, chance) for name, chance in chances.items()},
                chances={name: chance if chance is None else round(chance, 3) for name, chance in chances.items()},
                tokens=found["tokens"], usd=found["usd"], seconds=found["seconds"])


def _chance(name, answer):
    """How likely a yes is. For "view" a yes means that a picture is not clear."""
    return None if answer is None else 1 - answer["chances"][CLEAR] if name == "view" else answer["yes"]


def _word(name, chance):
    no, yes = LINES.get(name, USUAL)
    return None if chance is None or no < chance < yes else chance >= yes
