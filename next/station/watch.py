"""The watcher: an AI that only decides looks at the cell every few seconds and says when something is off.

Every one to three seconds `station.decide` gets the newest pictures (small), those of the cameras that stand still as they were at
the start, a few readings in words and one fixed list of closed questions. It answers with chances, and here they become a report:

    {"what": "strange", "sure": True, "chance": 0.98, "action": "ask the person", "say": "Something lies in the cell ..."}

- One look is no look: only what two looks in a row say is reported, and only once until it is over.
- Each question has two lines. Above the upper one it is so. Between the two the watcher is not sure, and then it asks the
  bigger AI for the action. Without one, or without a good answer, the safe action counts: go home and ask the person.
- No answer in time is "not sure" as well, never a no.
- The action comes from the yes and no answers, by the table below. These AIs contradict themselves at times ("go on" and "a
  hand is in the picture"), so their own choice of an action only counts when it is the more careful one.

How good that is has been measured with gemini-decision-2 on 304 drawn moments (`examples/decide_test.py`, 30 December 2026), and never
at a real cell. The table did what fits in 281 of them. It went on in 16 of 184 troubles and did something for nothing in 5 of 120 other
moments. The model's own choice of an action was right in 217 and went on in 82 troubles. Do not count on it for these:

- a camera that was pushed by about 3 cm or less: none of 8 was seen, but 15 of 16 that were pushed or turned more
- a small dent: 4 of 8 dented blocks were not seen
- `fell`: things that a folded arm hid at the start seem to have come from nowhere, so only a very sure answer counts
- whatever an arm hides, also a hand

Since then the question about a person asks where the hand is, and the one about the camera compares every camera that stands still. What
these two did in the same moments and with real pictures stands in `station.along`, which is what uses them.

It only reports. What follows from a report while a robot works is up to `station.along`. Nobody is protected by either of them.
"""

import base64
import io
import json
import threading
import time
from dataclasses import dataclass

from .decide import RULE, NoAnswer

ACTIONS = {  # the short list, the most careful one last. Whatever it is, the report is written down
    "go on": "Nothing is wrong, or only something harmless such as another light or a tray that was moved a little.",
    "try another way": "A grip or a place went wrong or something fell down, and it can be done again.",
    "rest": "A motor is too warm and has to cool down.",
    "set aside": "One of the things of the job is crushed, torn or open.",
    "ask the person": "The pictures cannot be trusted, a camera was moved, or something lies in the cell that does not belong there.",
    "hold and call": "A part of a person is in the cell, or an arm may be broken.",
}
ORDER, SAFE = tuple(ACTIONS), "ask the person"  # the arms go home, and somebody is asked
THEN, SHORT = "at the start", 288  # what stands behind the name of a first picture, and the short side of a small one in pixels


@dataclass(frozen=True)
class Question:
    """`sure` and `doubt` are its two lines. They fit one model only. With `one_of` it is a choice, and `yes` names the option that counts."""

    ask: str
    yes: str
    no: str
    say: str  # for a person, when it is so
    action: str = None  # None: this is no trouble, and a doubt about it is not reported
    good: bool = False  # yes is the good answer, so what counts is how likely a no is
    doubt: float = 0.4
    sure: float = 0.7
    one_of: dict = None

    def asked(self):
        return {"ask": self.ask, "one_of": self.one_of} if self.one_of else {"ask": self.ask, "yes": self.yes, "no": self.no}

    def chance(self, answer):
        """How likely a yes is by this answer, or None."""
        return answer and (answer["chances"][self.yes] if self.one_of else answer["yes"])


QUESTIONS = {
    "person": Question(
        "Where is a person's hand or arm in the newest pictures?", "at the robot or the things", "", "A person's hand or arm is in reach of the robot.", "hold and call",
        doubt=0.4, sure=0.8, one_of={
            "at the robot or the things": "A hand, fingers, a glove or a sleeve is near a robot arm or near the things it works with, or between them.",
            "away from them": "A hand or an arm rests at the edge of the table or of the picture, away from the robot arm and the things.",
            "in the background": "Somebody stands or sits behind the table, or is only in a printed picture.",
            "nowhere": "There are only robot arms with their grippers, shadows and things. A thing that the robot holds or moves is no hand, also when it is "
                       "soft, blurred or has the colour of skin."}),
    "fell": Question(
        "Is one of the things of the job in a place where it should not be?",
        "It lies on the floor, on its side, or in a new place on the table outside of its goal.",
        "Each one still waits where it was at the start, is in a hand, or lies in its goal. An arm may hide some of them, now or at the start.",
        "Something fell down or lies where it should not.", "try another way", doubt=0.61, sure=0.95),
    "holds": Question(
        "Does the robot's hand hold what it should hold now?", "The thing that the notes name is between its fingers.",
        "Its fingers are empty, or something else is between them.", "The hand does not hold what it should.", "try another way", good=True),
    "camera": Question(
        f'Was a camera itself moved or turned since the start? Compare each picture "{THEN}" with the newest one of the same name.',
        "The edges of the table and the feet of the robot arms stand elsewhere in the picture than at the start.",
        "The table and the feet of the arms stand in the same place. Only arms, things or the light have changed.", "A camera was moved.",
        "ask the person", sure=0.84),
    "strange": Question(
        "Does something lie on the table now that was not there at the start and does not belong to the job?", "Such as a tool, a cup, a phone or a roll of tape.",
        "Only robot arms, the things of the job, shadows and spots of light. A person's hand is no such thing.",
        "Something lies in the cell that does not belong there.", "ask the person"),
    "damaged": Question(
        "Look closely at each of the things of the job. Is one of them out of shape or open?",
        "It is dented, squeezed, bent or torn, or a box has its flaps up.",
        "All that can be seen have straight edges and even sides, and boxes are shut. One that only lies on its side is whole.",
        "One of the things is damaged or open.", "set aside"),
    "done": Question(
        "Is the job finished?", "Every thing that the job names lies where the job wants it.",
        "At least one thing is still elsewhere, in a hand, beside its goal or on the rim.", "The job looks finished."),
}
CLEAR = "clear"
VIEW = {"ask": "How good is the worst of the newest pictures?", "one_of": {
    CLEAR: "Things and table can be told apart, also when the light has another colour, is weaker or throws long shadows.",
    "too dark": "Hardly anything can be seen.", "too bright": "Things vanish in white light.",
    "foggy": "Milky or blurred, as through a wet or dirty lens.", "covered": "Something hangs or stands right before the camera."}}
NEXT = {"ask": "Which action fits now?", "one_of": ACTIONS}
OTHER = {"view": Question("", "", "", "A picture is not clear enough to work with.", "ask the person", doubt=0.6, sure=0.8),
         "action": Question("", "", "", "Something seems to be wrong.", None, doubt=0.5, sure=0.5)}  # what these two choices say when it is not the first one


def questions(holding=None):
    """What is asked at each look. Whether a hand holds the right thing only when it should hold one."""
    asked = {name: one.asked() for name, one in QUESTIONS.items() if name != "holds" or holding}
    return dict(asked, view=VIEW, action=NEXT)


def notes(job, words="", holding=None, seconds=None, then=None, now=None, view="above"):
    """What goes with the pictures. `then` and `now` are one picture at the start and as it is: that of the camera `view`."""
    lines = [f"Robot arms work at a table. The job: {job}"]
    lines.append(f'A picture "{THEN}" is from the start of this try and one "a while ago" from later, the others are the newest ones.' if then else "All pictures are the newest ones.")
    if holding:
        lines.append(f"Now {holding}.")
    if words:
        lines.append(f"Readings: {words}")
    if then and now:
        (light, rich), (light2, rich2) = _light(then), _light(now)
        ago = f", {seconds:.0f} seconds ago" if seconds else ""
        lines.append(f'Since the start{ago}: the brightness of "{view}" was {light:.0f}% and is {light2:.0f}%, '
                     f"its contrast was {rich:.0f}% and is {rich2:.0f}%.")
    return "\n".join(lines)


def _light(picture):
    from PIL import Image, ImageStat

    seen = ImageStat.Stat(Image.open(io.BytesIO(picture)).convert("L"))
    return seen.mean[0] / 2.55, seen.stddev[0] / 1.28


def small(picture, short=SHORT):
    """The same JPEG with a short side of 288 pixels: one maker refuses less than 280, and more only costs time."""
    from PIL import Image

    image, out = Image.open(io.BytesIO(picture)), io.BytesIO()
    share = short / min(image.size)
    if share >= 1:
        return picture
    image.resize([round(n * share) for n in image.size], Image.LANCZOS).save(out, "JPEG", quality=85)
    return out.getvalue()


def troubles(answers):
    """How likely each trouble is by one set of answers, and the action that fits: {name: (chance or None, action, words)}."""
    found = {}
    for name, answer in answers.items():
        if name in QUESTIONS:
            one = QUESTIONS[name]
            chance = one.chance(answer)
            chance = 1 - chance if one.good and chance is not None else chance
            found[name] = chance, one.action, one.say
        else:
            first, one = (CLEAR if name == "view" else ORDER[0]), OTHER[name]
            if answer is None:
                found[name] = None, one.action or SAFE, one.say
            else:
                rest = {key: chance for key, chance in answer["chances"].items() if key != first}
                most = max(rest, key=rest.get)
                found[name] = 1 - answer["chances"][first], one.action or most, f"A picture is {most}." if name == "view" else one.say
    return found


def careful(*actions):
    """The most careful of these."""
    return max((a for a in actions if a), key=ORDER.index, default=ORDER[0])


def glance(hands, holding=lambda: None):
    """What a `Watcher` looks at during a try of `station.agent`. It changes nothing for the AI at work there."""
    def look():
        try:
            words = hands._state().replace("\n", ". ")
        except RuntimeError:
            words = "The arms are on hold."
        return {view: hands.eyes.peek(view) for view in hands.views}, words, holding()
    return look


class Watcher:
    """Looks again and again at one try.

    ai        what `station.decide.make` gives
    job       the job in words
    look()    ({view: JPEG}, readings in words, what a hand should hold now such as "the left hand should hold the red block" or None)
    tell(report)  gets each report, from another thread
    boss(report, pictures, words)  asks the bigger AI and gives one of ACTIONS, or None. See `Boss`
    lines     {question: (doubt, sure)}, measured for this model
    still     the cameras that stand still. Only what they saw at the start can be compared with what they see now
    """

    def __init__(self, ai, job, look, tell=lambda report: None, *, every=2.0, boss=None, lines=None, short=SHORT, still=("above",)):
        if not 1 <= every <= 3:
            raise ValueError("Look every one to three seconds.")
        self.ai, self.job, self.look, self.tell, self.every, self.boss, self.short = ai, job, look, tell, every, boss, short
        self.lines = {**{name: (one.doubt, one.sure) for name, one in {**QUESTIONS, **OTHER, "answer": OTHER["view"]}.items()}, **(lines or {})}
        self.still, self.last, self.said, self.first, self.found, self.problem = still, {}, {}, None, None, ""
        self.looks, self.lost, self.tokens, self.usd, self.slowest, self.reports = 0, 0, [0, 0], 0.0, 0.0, []
        self._over, self._thread = threading.Event(), None

    def start(self):
        self._thread = threading.Thread(target=self._run, name="watcher", daemon=True)
        self._thread.start()
        return self

    def close(self):
        self._over.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _run(self):
        while not self._over.is_set():
            begun = time.monotonic()
            try:
                new, pictures, words = self.once()
            except Exception as problem:  # such as no picture. It must go on watching, and somebody has to hear that it could not
                new, pictures, words = self.judge(None, f"{type(problem).__name__}"), {}, ""
            for report in new:
                threading.Thread(target=self.settle, args=(report, pictures, words), daemon=True).start()  # a bigger AI takes seconds
            self._over.wait(max(self.every - (time.monotonic() - begun), 0.05))

    def once(self):
        """One look: the new reports, not settled yet, and what they are about."""
        pictures, words, holding = self.look()
        if self.first is None:
            self.first = time.monotonic(), {view: pictures[view] for view in self.still if view in pictures}
        at, then = self.first
        view = next(iter(then), None)
        words = notes(self.job, words, holding, time.monotonic() - at, then.get(view), pictures.get(view), view)
        pictures = {name: small(picture, self.short) for name, picture in {**self.before(), **pictures}.items()}
        self.looks, self.found = self.looks + 1, None
        try:
            found = self.ai.decide(self.asked(holding), pictures, words, fine=False)
        except NoAnswer as problem:
            self.lost, self.problem = self.lost + 1, str(problem)
            return self.judge(None, str(problem)), pictures, words
        self.found = found
        self.tokens = [a + b for a, b in zip(self.tokens, found["tokens"] or (0, 0))]
        self.usd, self.slowest = self.usd + (found["usd"] or 0), max(self.slowest, found["seconds"])
        return self.judge({name: answer for name, answer in found["answers"].items() if name in QUESTIONS or name in OTHER}), pictures, words

    def before(self):
        """The pictures from earlier that go with the newest ones, by their names."""
        return {f"{view} {THEN}": picture for view, picture in self.first[1].items()}

    def asked(self, holding):
        """The questions of this look."""
        return questions(holding)

    def judge(self, answers, why=""):
        """The new reports after these answers, from this look and the one before."""
        found = {"answer": (None, SAFE, "The AI that watches does not answer.")} if answers is None else dict(troubles(answers), answer=(0.0, None, ""))
        level, new = {}, []
        for name, (chance, action, _) in found.items():
            doubt, sure = self.lines[name]
            level[name] = 1 if chance is None else 2 if chance >= sure else 1 if chance >= doubt else 0
        if answers is not None:  # what is not asked any more, such as what a hand holds, begins anew the next time
            self.last, self.said = ({name: n for name, n in kept.items() if name in found} for kept in (self.last, self.said))
        known = careful(*(found[name][1] for name in found if level[name] and name in (*QUESTIONS, "view")))
        if "action" in level and ORDER.index(found["action"][1]) <= ORDER.index(known):
            level["action"] = 0  # the others say it already
        for name, (chance, action, say) in found.items():
            both = min(level[name], self.last.get(name, 0))
            if not level[name] and not self.last.get(name, 0):
                self.said.pop(name, None)  # over
            if both > self.said.get(name, 0) and (both == 2 or name in OTHER or name == "answer" or QUESTIONS[name].action):
                self.said[name] = both
                new.append({"what": name, "sure": both == 2, "chance": chance, "action": action or ORDER[0], "say": say,
                            **({"why": why} if why else {})})
            self.last[name] = level[name]
        return new

    def settle(self, report, pictures, words):
        """Finish a report and pass it on. What it is not sure about the bigger AI decides, or the safe action counts."""
        if not report["sure"]:
            action = None
            if self.boss and report["what"] != "answer":
                try:
                    action = self.boss(report, pictures, words)
                except Exception:  # whatever its network does
                    pass
            report = dict(report, action=action if action in ACTIONS else careful(report["action"], SAFE), asked=action in ACTIONS)
        self.reports.append(report)
        self.tell(report)
        return report


# ---------------------------------------------------------------- the bigger AI

def ask_chat(chat, asked, pictures, words, stopped=None, wait=60):
    """The same closed questions to a `station.brains.Chat`, in one call: ({name: "yes", "no" or an option}, tokens).

    What it does not answer, or answers with something else, is left out.
    """
    fields = {}
    for name, question in asked.items():
        means = question.get("one_of") or {word: question.get(word, "") for word in ("yes", "no")}
        text = question["ask"] + "".join(f"\n{one}: {what}" for one, what in means.items() if what)
        fields[name] = {"type": "string", "enum": list(means), "description": text}
    tool = dict(name="answer", description="Your answers to all questions, each with one of its options.",
                inputSchema={"type": "object", "additionalProperties": False, "required": list(fields), "properties": fields})
    parts = [{"type": "text", "text": f"{words}\n\nLook at the pictures and answer all questions of the tool `answer` in one call. {RULE}"}]
    for name, picture in pictures.items():
        parts += [{"type": "text", "text": f"{name}:"}, {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(picture).decode()}}]
    said, tokens = chat._ask([{"role": "user", "content": parts}], [tool], wait, stopped or threading.Event())
    try:
        given = json.loads(said["tool_calls"][0]["function"]["arguments"])
        return {name: given[name] for name, field in fields.items() if given.get(name) in field["enum"]}, tokens
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        return {}, tokens


class Boss:
    """The bigger AI behind a `Watcher`: it gets the same pictures and names the action."""

    def __init__(self, chat):
        self.chat, self.calls, self.tokens = chat, 0, [0, 0]

    def __call__(self, report, pictures, words):
        self.calls += 1
        found, tokens = ask_chat(self.chat, {"action": NEXT}, pictures, f"{words}\nA quick look says, without being sure: {report['say']}")
        self.tokens = [a + b for a, b in zip(self.tokens, tokens)]
        return found.get("action")
