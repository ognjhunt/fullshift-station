"""Somebody watches along: `station.watch` looks every two seconds while a robot works, and here is what follows from it.

    a person's hand at an arm, sure in two answers running  the arm is held at once, just as by Stop, and a person has to press to go on
    a camera is covered, dark, frozen or was moved          nothing moves until it is clear, and the AI at work hears why. If it stays,
                                                            the try ends with one sentence for the person
    something fell, was pushed away or stands wrong         no stop. The AI at work hears it with its next answer and decides what to do
    nothing moves on, or a grip failed a third time         the AI at work hears that too
    not sure, or no answer                                  never "all is well" and never a stop. It is written down, and after a few in
                                                            a row a person reads one quiet line

THIS IS A HELP AND PROTECTS NOBODY. It looks only now and then, a hand is seen a few seconds late or not at all, and without the
internet nobody looks. What protects people stays as it is: the guard, the Stop button, the arm's own switch and hands kept away.

It never asks an arm or a cable for anything and never waits for the AI at work, so neither of them gets slower by it. One
question is on its way at a time. Every look is kept in `looks.jsonl` beside the try, with its answers and what it cost.
"""

import contextlib
import io
import math
import re
import time
import zlib

from .files import add_line
from .watch import CLEAR, QUESTIONS, SHORT, THEN, VIEW, Watcher

EVERY, WAIT = 2.0, 4.0  # seconds from one look to the next, and the longest that an answer may take
PATIENCE = 30  # seconds that a camera may be without a clear picture before the try ends
STALL = 75  # seconds in which nothing of the job moves on before the AI at work hears of it
SEVERAL = 5  # looks in a row without an answer or without a sure one, before a person reads of it
SAME, AGAIN = 0.025, 3  # metres: grips that are so near to each other are the same one, and the AI hears of the third that failed
SHOWN = 30  # seconds that a person sees what the AI at work was told
FROZEN = 3.5  # seconds without a new picture, or with the very same one while an arm moved
AGO, ONWARD = "a while ago", (0.3, 0.7)  # up to the first number nothing has moved on, from the second one on it has

COLOURS = ("red", "orange", "yellow", "green", "blue", "purple", "pink", "brown", "black", "white", "grey")
WHICH = {"ask": "One of the things of the job fell, was pushed away or stands wrong. Which one? Choose its colour.",
         "one_of": {**{colour: f"The {colour} one." for colour in COLOURS}, "nobody can tell": "It has another colour, or it is not to be seen."}}
HOW = {"ask": "What happened to that thing?", "one_of": {
    "fell down": "It came down from where it stood, such as from a tower, a stack or the edge of the table.",
    "slipped out of the hand": "The robot's hand had it and lost it on the way.",
    "was pushed away": "It was not gripped, and stands on the table elsewhere than before.",
    "fell over": "It lies on its side or leans, near to where it stood.",
    "was put down in a wrong place": "The hand let go of it beside its goal or on the rim of it."}}
FIELDS = {field: f"In the {field} of the picture." for field in ("upper left", "upper middle", "upper right", "left", "middle", "right", "lower left", "lower middle", "lower right")}
BAD = {"too dark": "is too dark to work with", "too bright": "is blinded by light", "foggy": "is blurred, as through a dirty lens", "covered": "is covered"}
CALLED = {"above": "from above", "side": "from the side", "wrist": "on the arm", "wrist2": "on the right hand"}

HAND = ("The AI that watches along saw somebody's hand or arm near the robot, so the robot stopped. Do not count on it: it looks only every "
        "few seconds and can miss you.")
NOBODY = "Nobody is watching along. The robot works as before."
UNSURE = {"person": "Look yourself: the AI that watches along is not sure whether a hand is near the robot.",
          "view": "The AI that watches along is not sure whether the cameras see well.",
          "camera": "The AI that watches along is not sure whether a camera was moved."}
TOLD = ('- Another AI watches along. What it saw comes with an answer, after "The watcher saw". It can be wrong: look at the pictures '
        "yourself, then decide what to do.\n")


def called(view, views):
    """A camera as a person calls it."""
    where = "on the left hand" if view == "wrist" and "wrist2" in views else CALLED.get(view)
    return f"The camera {where}" if where else f"The camera “{view}”"


class Along(Watcher):
    """The watcher of one try. `TOLD` is what the AI at work is told of it.

    eyes, hands   of `station.robot` or `station.desk`
    folder        of the try
    hold(why)     stops the arms where they are, as the Stop button does
    end(why)      ends the try because the cameras cannot see
    note          keeps an event of the try
    patience      seconds until `end`. 0 for an AI that hears nothing on its way
    """

    TOLD = TOLD

    def __init__(self, ai, job, eyes, hands, folder, *, hold, end, note=lambda **event: None, patience=None):
        still = tuple(view for view in eyes.views if view not in ("wrist", "wrist2") and not (getattr(eyes, "cameras", None) or {}).get(view, {}).get("on"))
        words = " ".join(filter(None, (job["do"], job["right"] and "It is right when: " + job["right"], job["wrong"] and "It is wrong when: " + job["wrong"])))
        super().__init__(ai, words, self._see, still=still)
        self.every = EVERY
        self.eyes, self.hands, self.folder, self.hold, self.end, self.note, self.patience = eyes, hands, folder, hold, end, note, PATIENCE if patience is None else patience
        self.began = self.since = self.mark = time.monotonic()
        self.why = self.ended = self.ago = None  # why nothing may move now, why the watcher ended the try, and how it looked when the job last moved on
        self.news, self.shown, self.saw = {}, {}, []  # for the AI at work until it hears them, for the person, and all of them
        self.frozen, self.same, self.unsure, self.silent, self.forth = None, {}, {}, 0, 0
        self.at, self.missed = {}, []

    # ------------------------------------------------------------ looking

    def _see(self):
        """The newest pictures, small, and what the arm said last. It is not asked again: its cable belongs to the AI at work."""
        eyes, small, found, now = self.eyes, {}, [], time.monotonic()
        frames = eyes.frames() if hasattr(eyes, "frames") else {}
        for view in eyes.views:
            frame = frames.get(view)
            small[view] = eyes.peek(view) if frame is None else shrink(frame)
            mark, went = zlib.crc32(small[view] if frame is None else frame.tobytes()), self.hands.went
            before = self.same.get(view)
            self.same[view] = before if before and before[0] == mark else (mark, went, now)
            # A real picture always has some noise. One that is the same to the last bit while an arm made a whole step is an old one.
            if now - self.same[view][2] >= FROZEN and went - self.same[view][1] > 1:
                found.append(view)
        late = eyes.late(FROZEN) if hasattr(eyes, "late") else []
        self.frozen = next(iter(found + late), None)
        return small, self.hands.words.replace("\n", ". "), None

    def before(self):
        view = next(iter(self.still), None)
        return {**super().before(), **({f"{view} {AGO}": self.ago} if self.ago and view else {})}

    def asked(self, holding):
        """Only what something follows from. What exactly happened is asked once the look before has seen something."""
        asked = {"person": _yes_no("person"), "view": VIEW}
        views, doubt = list(self.eyes.views), {name for name, level in self.last.items() if level}
        if self.still:
            first = self.still[0]
            asked.update(fell=_yes_no("fell"), camera=_yes_no("camera"), onward={
                "ask": f'Has the job itself moved on since the picture "{first} {AGO if self.ago else THEN}"?',
                "yes": "At least one thing of the job was picked up, lies nearer to its goal, or lies right now.",
                "no": "Every thing of the job lies as it did then. Only the robot arm, shadows or the light have changed."})
            if "fell" in doubt:
                asked.update(which=WHICH, how=HOW, field={"ask": f'Where in the newest picture "{first}" does that thing lie now?', "one_of": FIELDS})
        for sign, name, among in (("view", "worst", views), ("camera", "shifted", self.still)):
            if sign in doubt and len(among) > 1:
                asked[name] = {"ask": "Which of the newest pictures is the least clear one?" if sign == "view" else "Which camera was moved or turned?",
                               "one_of": {view: f'The camera "{view}".' for view in among}}
        return asked

    # ------------------------------------------------------------ what follows

    def _run(self):
        while not self._over.is_set():
            begun, before = time.monotonic(), self.last.get("person", 0)
            try:
                self.step()
            except Exception as problem:  # such as no picture. The robot never depends on this
                self.silent += 1
                print(f"The AI that watches along could not look ({type(problem).__name__}).", flush=True)
            at_once = not before and self.last.get("person", 0)  # perhaps a hand: the second look does not wait
            self._over.wait(0.05 if at_once else max(self.every - (time.monotonic() - begun), 0.05))

    def close(self):
        """Nothing follows from an answer that is still on its way, so nobody waits for it."""
        self._over.set()

    def step(self):
        """One look, and what follows from it."""
        new, pictures, _ = self.once()
        now = time.monotonic()
        self.silent = 0 if self.found else self.silent + 1
        for name in UNSURE:
            self.unsure[name] = self.unsure.get(name, 0) + 1 if self.found and self.last.get(name) == 1 else 0
        self._write(now, new, pictures)
        if self._over.is_set():
            return
        # With a result the arm rests already, and somebody may take the things away. With a question open nothing moves, and it may be about help.
        if self.said.get("person") == self.last.get("person") == 2 and not self.hands.result and not self.hands.asked:
            return self._stop(HAND, "person", self.hold)
        self._cameras(now)
        if any(report["what"] == "fell" and report["sure"] for report in new):
            self._tell("fell", self._mishap())
            if not self.last.get("camera"):  # from here on it looks for the next thing that falls
                self.first = now, {view: pictures[view] for view in self.still}
        self._onward(now, pictures)

    def _answer(self, name, least=0.5):
        """The choice that the last look made, if it was half sure at least."""
        answer = ((self.found or {}).get("answers") or {}).get(name)
        return answer["one"] if answer and answer["chances"][answer["one"]] >= least else None

    def _stop(self, why, what, act):
        self.ended = why
        self.close()
        self._keep(what, why)
        act(why)

    def _cameras(self, now):
        """Nothing moves while a camera cannot see. `hands` ask for `why` before they move."""
        view, what = self.frozen, "frozen"
        if view:
            bad = "shows an old picture"
        elif self.said.get("view") == 2:
            view, what = self._answer("worst") or (self.eyes.views[0] if len(self.eyes.views) == 1 else None), "view"
            chances = (((self.found or {}).get("answers") or {}).get("view") or {}).get("chances") or {}
            bad = BAD.get(max((one for one in chances if one != CLEAR), key=chances.get, default=None), "does not see clearly")
        elif self.said.get("camera") == 2:
            view, bad, what = self._answer("shifted") or (self.still[0] if len(self.still) == 1 else None), "was moved", "camera"
        else:
            if self.why:
                self.why = None
                self._tell("camera", "the cameras see well again. Nothing moved meanwhile. Look before you go on.", show=False)
            return
        if not self.why:
            name = called(view, self.eyes.views) if view else "A camera"
            self.since, self.why = now, f"{name} {bad}."
            self._tell("camera", f"{self.why[0].lower()}{self.why[1:-1]}. Nothing moves until it is clear.", show=False)
            self._keep(what, self.why)
        if now - self.since >= self.patience:
            self._stop(self.why[:-1] + (", so the robot stopped. Put it back as it was or let the robot look at the place anew, then start again." if what == "camera" else
                                        ", so the robot stopped. See that all cameras have a clear view, then start again."), what, self.end)

    def _mishap(self):
        """What happened, in one sentence made of the choices."""
        colour, how, field = self._answer("which"), self._answer("how", 0.4), self._answer("field", 0.4)
        colour = colour if colour in COLOURS else None
        name = f"the {colour} {_noun(colour, self.job)}" if colour else "one of the things"
        return f"{name} {how or 'fell, was pushed away or stands wrong'}" + (f'. Now it is in the {field} of the picture "{self.still[0]}".' if field else ".")

    def _onward(self, now, pictures):
        """Whether the job gets anywhere. A thing that was picked up counts, an arm that only moves does not."""
        answer = ((self.found or {}).get("answers") or {}).get("onward")
        if self.why or self.hands.asked:
            self.mark = now  # it waits for somebody
        if not answer:
            return
        self.forth = self.forth + 1 if answer["yes"] >= ONWARD[1] else 0
        if self.forth > 1:
            self.forth, self.mark, self.ago = 0, now, pictures[self.still[0]]
        elif now - self.mark >= STALL and answer["yes"] <= ONWARD[0]:
            self._tell("onward", f"nothing of the job has moved on for {now - self.mark:.0f} seconds. Look anew and change something, or finish and say why.")
            self.mark = now

    def gripped(self, steps, held):
        """The AI at work has moved: `steps` as it gave them, and which hands hold something now. Hears of a grip that fails again and again."""
        for step in steps:
            for side, one in step.items() if set(step) <= {"left", "right"} else [("", step)]:
                at = self.at.setdefault(side, {})
                if "open" in one:
                    at["closed"] = one["open"] < at.get("open", 0)
                at.update(one)
        for side, at in self.at.items():
            closed, place = at.pop("closed", False), (at.get("x"), at.get("y"))
            if side in held:
                self.missed = [one for one in self.missed if one[0] != side]
            elif closed and None not in place:
                self.missed.append((side, place))
                if sum(one == side and math.dist(there, place) < SAME for one, there in self.missed) >= AGAIN:
                    self._tell("grip", f"the hand closed on nothing {AGAIN} times at about x {place[0]:.2f}, y {place[1]:.2f}. Do not try the same again: "
                               "find out where the thing really is, or grip it in another way.")
                    self.missed = [one for one in self.missed if one[0] != side]

    # ------------------------------------------------------------ telling and keeping

    def heard(self):
        """What the AI at work has not heard yet, as one text, or None."""
        news = " ".join(words[0].upper() + words[1:] for words in [self.news.pop(name) for name in list(self.news)])
        return f"The watcher saw: {news[0].lower()}{news[1:]}" if news else None

    def _tell(self, what, words, show=True):
        self.news[what] = words
        if show:
            self.shown[what] = time.monotonic(), words[0].upper() + words[1:]
            self._keep(what, self.shown[what][1])

    def _keep(self, what, say):
        self.saw.append(dict(what=what, say=say, at=round(time.monotonic() - self.began, 1)))
        self.note(kind="watch", what=what, say=say)

    @property
    def line(self):
        """The newest report in plain words for a person, or None."""
        if self.ended or self.why:
            return self.ended or self.why + " Nothing moves until it is clear."
        if self.silent >= SEVERAL:
            return NOBODY
        doubt = next((name for name, times in self.unsure.items() if times >= SEVERAL), None)
        new = max(list(self.shown.values()), default=None)
        return new[1] if new and time.monotonic() - new[0] < SHOWN else UNSURE.get(doubt)

    def summary(self):
        """For the try: how often it looked, how often no answer came, what that cost and what it saw."""
        return dict(looks=self.looks, lost=self.lost, usd=round(self.usd, 5), tokens=self.tokens[0], slowest=round(self.slowest, 1), saw=self.saw, ended=bool(self.ended))

    def _write(self, now, new, pictures):
        found = self.found or {}
        chance = lambda answer: answer and (round(answer["yes"], 2) if "yes" in answer else [answer["one"], round(answer["chances"][answer["one"]], 2)])
        row = dict(n=self.looks, at=round(now - self.began, 1), seconds=found.get("seconds"), usd=found.get("usd"),
                   says={name: chance(answer) for name, answer in (found.get("answers") or {}).items()}, **({"frozen": self.frozen} if self.frozen else {}),
                   **({"new": [[one["what"], one["sure"]] for one in new]} if new else {}), **({} if found else {"why": self.problem}))
        with contextlib.suppress(OSError, ValueError):  # a full disk is no reason to stop looking
            add_line(self.folder / "looks.jsonl", row)
            for view, picture in pictures.items() if any(one["sure"] and one["what"] in QUESTIONS or one["what"] == "view" for one in new) else ():
                (self.folder / f"look{self.looks:03d}-{view.replace(' ', '-')}.jpg").write_bytes(picture)


def _yes_no(name):
    one = QUESTIONS[name]
    return {"ask": one.ask, "yes": one.yes, "no": one.no}


def _noun(colour, job):
    """What the job calls a thing of this colour: "block" after "the red block"."""
    for word in re.findall(rf"\b{colour}\s+([^\W\d_]{{3,}})", job, re.IGNORECASE):
        if word.lower() not in ("and", "one", "ones", "into", "onto", "with", "from", "the"):
            return word[:-1] if word.endswith("s") and not word.endswith("ss") else word
    return "thing"


def shrink(frame, short=SHORT):
    """A picture as a camera gives it, as a small JPEG."""
    from PIL import Image

    image, out = Image.fromarray(frame), io.BytesIO()
    share = min(short / min(image.size), 1)
    if share < 1:
        image = image.resize([round(n * share) for n in image.size], Image.BILINEAR, reducing_gap=2.0)
    image.save(out, "JPEG", quality=85)
    return out.getvalue()
