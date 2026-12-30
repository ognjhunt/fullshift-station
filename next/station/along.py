"""Somebody watches along: `station.watch` looks every two seconds while a robot works, and here is what follows from it.

    a person's hand at an arm, sure in two answers running  the arm is held at once, just as by Stop, and a person has to press to go on
    a camera is covered, dark, frozen or was moved          nothing moves until it is clear, and the AI at work hears why. If it stays,
                                                            the try ends with one sentence for the person
    something fell, was pushed away or stands wrong         no stop. The AI at work hears it with its next answer and decides what to do
    the same, a strange thing on the table, or one that     the rule of the site for it counts, where a robot has rules (`station.rules`). An arm on a desk
    is damaged, sure in two answers running                 has none, and there the last two are not asked at all
    nothing moves on, or a grip failed a third time         the AI at work hears that too
    not sure, or no answer                                  never "all is well" and never a stop. It is written down, and after a few in
                                                            a row a person reads one quiet line

THIS IS A HELP AND PROTECTS NOBODY. It looks only now and then, a hand is seen a few seconds late or not at all, and without the
internet nobody looks. What protects people stays as it is: the guard, the Stop button, the arm's own switch and hands kept away.

How good one look is, with gemini-decision-2 (30 December 2026):

- A hand at the arm: 30 of 30 real ones and 35 of 36 drawn ones. No false stop in five minutes of films of eight real arms, also not with
  somebody sitting beside the arm or with faces in a newspaper on the table. A brown soft toy in the gripper was taken for a hand until the
  question said that it is none. Behind a guard 23 of 24 drawn hands. But whatever an arm hides stays unseen: in a whole simulated job with
  one camera above, a hand behind the arm was there for nine seconds without a stop.
- A covered camera: 12 of 12 drawn ones. A moved one: 12 of 22, with OpenCV. Where the desk is plain it often cannot tell.
- A thing that fell from a tower 10 of 16, one that slipped out of the hand behind a guard 19 of 24, but one that was pushed by 4 to 8 cm
  only 2 of 16. A false one in 0 of 168 looks at a desk, and in 2 of 40 behind a guard, where two arms hide much.

None of this has been tried at a real robot with this program yet.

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
STALL = 90  # seconds in which nothing of the job moves on before the AI at work hears of it
SEVERAL = 5  # looks in a row without an answer or without a sure one, before a person reads of it
SAME, AGAIN = 0.025, 3  # metres: grips that are so near to each other are the same one, and the AI hears of the third that failed
SHOWN = 30  # seconds that a person sees what the AI at work was told
FROZEN = 3.5  # seconds without a new picture, or with the very same one while an arm moved
PUSH = 4  # pixels of a small picture. A camera that only trembles by less stands still
AGO, ONWARD = "a while ago", (0.3, 0.7)  # up to the first number nothing has moved on, from the second one on it has

COLOURS = ("red", "orange", "yellow", "green", "blue", "purple", "pink", "brown", "black", "white", "grey")
MANY = 8  # colours at most that are asked for one by one
ASTRAY = 0.85, 0.9  # how sure two looks running have to be of a thing that is where it should not be: on a desk, and behind a guard, where two arms hide more
BOTH = 0.7, 0.6  # three looks running are enough if they are only so sure of that, and of the question whether anything fell
PLACES = {"where it was": "It stands on the table where it stood at the start, also when the arm or a shadow is near it now or was near it then.",
          "in the hand": "The robot's fingers hold it.", "where the job wants it": "It lies or stands where the job says, such as in the tray or on the other things of a tower.",
          "fallen or pushed": "It clearly stands or lies in another place than at the start, and not where the job wants it: beside its goal, on its side, on the floor, "
                              "or some centimetres away.",
          "hard to tell": "An arm hides it, or hid it at the start, or the difference is too small to be sure."}
WHERE = {"beside its goal": "Right beside the place where the job wants it, such as beside the tower.", "near its old place": "A few centimetres from where it stood.",
         "elsewhere on the table": "Far from both.", "off the table": "On the floor, or half over the edge of the table."}
BAD = {"too dark": "is covered or too dark", "too bright": "is blinded by light", "foggy": "is blurred, as through a dirty lens", "covered": "is covered"}
CALLED = {"above": "from above", "side": "from the side", "wrist": "on the arm", "wrist2": "on the right hand"}

HAND = "The AI that watches along saw a hand near the robot and stopped it. Do not count on that: it looks only every few seconds and can miss you."
NOBODY = "Nobody is watching along. The robot works as before."
SIGNS = {"strange": ("Strange", "Something lies on the table that was not there at the start."), "damaged": ("Doubt", "One of the things is out of shape or open.")}
DANGER = 0.3  # from here on a damaged thing may be a broken one, which nobody but a person touches
UNSURE = {"person": "Look yourself: the AI that watches along is not sure whether a hand is near the robot.",
          "view": "The AI that watches along is not sure whether the cameras see well.",
          "camera": "The AI that watches along is not sure whether a camera was moved."}
TOLD = ('- Another AI watches along. What it saw comes with an answer, after "The watcher saw". It can be wrong: look at the pictures '
        "yourself, then decide what to do.\n")


def load():
    """Fetch what works on pictures before the arms move. Its first import can keep the loop that moves them waiting."""
    from PIL import Image

    Image.preinit()
    with contextlib.suppress(ImportError):
        import cv2  # noqa: F401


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
    inside        behind a guard any hand over the table counts. On a desk somebody sits beside it, and only a hand at the arm or the things does
    """

    TOLD = TOLD

    def __init__(self, ai, job, eyes, hands, folder, *, hold, end, note=lambda **event: None, patience=None, inside=False):
        still = tuple(view for view in eyes.views if view not in ("wrist", "wrist2") and not (getattr(eyes, "cameras", None) or {}).get(view, {}).get("on"))
        words = " ".join(filter(None, (job["do"], job["right"] and "It is right when: " + job["right"], job["wrong"] and "It is wrong when: " + job["wrong"])))
        self.rules = bool(getattr(getattr(hands, "watch", None), "eyes", ()))  # somebody takes care of what it sees (`station.rules`)
        super().__init__(ai, words, self._see, still=still, lines={name: (QUESTIONS[name].doubt, ASTRAY[inside]) for name in SIGNS})
        self.every, self.inside = EVERY, inside
        self.eyes, self.hands, self.folder, self.hold, self.end, self.note, self.patience = eyes, hands, folder, hold, end, note, PATIENCE if patience is None else patience
        self.began = self.since = self.mark = time.monotonic()
        self.why = self.ended = self.ago = None  # why nothing may move now, why the watcher ended the try, and how it looked when the job last moved on
        self.news, self.shown, self.saw = {}, {}, []  # for the AI at work until it hears them, for the person, and all of them
        self.frozen, self.same, self.moved, self.unsure, self.silent, self.forth = None, {}, {}, {}, 0, 0
        self.at, self.held, self.missed, self.colours, self.astray, self.pictures, self.usual = {}, (), [], None, {}, {}, {}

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
        for view, picture in self.first[1].items() if self.first else ():
            self.moved[view] = {None: 0, True: -1, False: max(self.moved.get(view, 0), 0) + 1}[stands(picture, small[view])]
        return small, self.hands.words.replace("\n", ". "), None

    def before(self):
        view = next(iter(self.still), None)
        return {**super().before(), **({f"{view} {AGO}": self.ago} if self.ago and view else {})}

    def asked(self, holding):
        """Only what something follows from. What exactly happened is asked once the look before has seen something."""
        asked = {"person": QUESTIONS["person"].asked(), "view": VIEW}
        views, doubt = list(self.eyes.views), {name for name, level in self.last.items() if level}
        if self.still:
            first = self.still[0]
            asked.update(fell=QUESTIONS["fell"].asked(), camera=QUESTIONS["camera"].asked(), onward={
                "ask": f'Has the job itself moved on since the picture "{first} {AGO if self.ago else THEN}"?',
                "yes": "At least one thing of the job was picked up, lies nearer to its goal, or lies right now.",
                "no": "Every thing of the job lies as it did then. Only the robot arm, shadows or the light have changed."})
            if self.colours is None:
                asked.update({colour: {"ask": f"Is one of the things that the job is about {colour}?"} for colour in COLOURS})
            else:
                asked.update({f"{colour}-now": {"ask": f'Where is the {colour} {_noun(colour, self.job) or "one"} now? Compare the newest pictures with those "{THEN}".', "one_of": PLACES} for colour in self.colours})
            if "fell" in doubt or any(self.astray.values()):
                asked["where"] = {"ask": "One of the things of the job lies where it should not. Where is that?", "one_of": WHERE}
            if self.rules:
                asked.update({name: QUESTIONS[name].asked() for name in SIGNS})
                if "damaged" in doubt:
                    asked["danger"] = {"ask": "Could one of the things of the job hurt somebody who touches it?", "yes": "It is in pieces, has a sharp or splintered edge, or something runs out of it.",
                                       "no": "It is only dented, bent, squeezed, or a box that stands open."}
        for sign, name, among in (("view", "worst", views), ("camera", "shifted", self.still)):
            if sign in doubt and len(among) > 1:
                asked[name] = {"ask": "Which of the newest pictures is the least clear one?" if sign == "view" else "Which camera was moved or turned?",
                               "one_of": {view: f'The camera "{view}".' for view in among}}
        return asked

    def judge(self, answers, why=""):
        person = answers and answers.get("person")
        if person and self.inside:
            chances = dict(person["chances"])
            chances[QUESTIONS["person"].yes] += chances.pop("away from them")
            answers = dict(answers, person=dict(person, chances=chances))
        return super().judge(answers, why)

    # ------------------------------------------------------------ what follows

    def _run(self):
        while not self._over.is_set():
            begun, before = time.monotonic(), self.last.get("person", 0)
            try:
                self.step()
            except Exception as problem:  # such as no picture. The robot never depends on this
                self.silent += 1
                if not self.problem:
                    print(f"The AI that watches along could not look ({type(problem).__name__}).", flush=True)
                self.problem = type(problem).__name__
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
        for name in UNSURE if self.found else ():
            self.unsure[name] = self.unsure.get(name, 0) + 1 if self.last.get(name) == 1 else 0
        self.pictures = pictures
        if self._over.is_set():
            return
        self._write(now, new)
        # With a result the arm rests already, and somebody may take the things away. With a question open nothing moves, and it may be about help.
        if self.said.get("person") == self.last.get("person") == 2 and not self.hands.result and not self.hands.asked:
            return self._stop(HAND, "person", self.hold)
        self._cameras(now)
        if not self.why and not self.last.get("person"):  # else too little of the things is to be seen
            self._things(new)
            self._signs(new)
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
        elif max(self.moved.values(), default=0) > 1:
            view, bad, what = max(self.moved, key=self.moved.get), "was moved", "camera"
        elif self.said.get("camera") == 2 and set(self.moved.values()) != {-1}:  # where OpenCV sees that all of them stand, it knows better
            view, bad, what = self._answer("shifted") or (self.still[0] if len(self.still) == 1 else None), "was moved", "camera"
        else:
            if self.why:
                self.why = None
                self._tell("camera", "the cameras see well again. Nothing moved meanwhile. Look before you go on.", show=False)
            return
        if not self.why:
            name = called(view, self.eyes.views) if view else "A camera"
            self.since, self.why, self.what = now, f"{name} {bad}.", what
            self._tell("camera", f"{self.why[0].lower()}{self.why[1:-1]}. Nothing moves until it is clear.", show=False)
            self._keep(what, self.why)
        if now - self.since >= self.patience:
            self._stop(self.why[:-1] + (", so the robot stopped. Put it back as it was or let the robot look at the place anew, then start again." if self.what == "camera" else
                                        ", so the robot stopped. See that all cameras have a clear view, then start again."), self.what, self.end)

    def _things(self, new):
        """Whether one of the things of the job fell or was pushed away. Each is told of once, until it is in order again.
        `astray` counts for each: a sure look is half of what it takes, and one in which both questions say so a third."""
        answers = (self.found or {}).get("answers") or {}
        if self.colours is None:
            self.colours = [colour for colour in COLOURS if (answers.get(colour) or {}).get("yes", 0) >= 0.6][:MANY] if answers else None
            return
        chance, lost = {colour: answers[f"{colour}-now"]["chances"]["fallen or pushed"] for colour in self.colours if answers.get(f"{colour}-now")}, []
        for colour, sure in chance.items():
            before = self.astray.get(colour, 0)
            more = 3 if sure >= ASTRAY[self.inside] else 2 if sure >= BOTH[0] and (answers.get("fell") or {}).get("yes", 0) >= BOTH[1] else 0
            self.astray[colour] = before + more if more else before if before >= 6 and sure >= 0.4 else 0
            lost += [colour] if before < 6 <= self.astray[colour] else []
        if not lost and any(report["what"] == "fell" and report["sure"] for report in new):
            likely = max((colour for colour in chance if chance[colour] >= 0.5), key=chance.get, default=None)
            lost = [likely] if self.astray.get(likely, 0) < 6 else []
            self.astray.update({likely: 6} if likely else {})
        if lost:
            names, where = " and ".join(f"the {colour} {_noun(colour, self.job) or 'thing'}" if colour else "one of the things" for colour in lost), self._answer("where")
            self._tell("fell", f"{names} fell, slipped out of the hand or was pushed away." + (f" Now it is {where}." if where and len(lost) == 1 else ""), word="Dropped")

    def _signs(self, new):
        """A strange thing or a damaged one, for the rules of the site. What looked so from the first look on is how it is here, such as an open box."""
        answers = (self.found or {}).get("answers") or {}
        for name in SIGNS:
            if answers.get(name):
                self.usual.setdefault(name, answers[name]["yes"] >= QUESTIONS[name].doubt)
        for name in [report["what"] for report in new if report["sure"] and self.usual.get(report["what"]) is False]:
            danger = name == "damaged" and (answers.get("danger") or {"yes": 1})["yes"] >= DANGER
            word, words = ("Broken", "One of the things looks broken, sharp or torn open.") if danger else SIGNS[name]
            self._tell(name, words[0].lower() + words[1:], word=word)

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
        """The AI at work has moved: `steps` as it gave them, and which hands hold something now, as the fingers feel it. It hears of a thing
        that slipped out on the way, and of a grip that fails again and again."""
        if self.rules:
            self.held = held  # the hands' own feeling tells the rules of both, in the same moment
            return
        opened = {side for step in steps for side, one in (step.items() if set(step) <= {"left", "right"} else [("", step)]) if "open" in one}
        for side in set(self.held) - set(held) - opened:
            self._tell("slip", f"the {side + ' ' if side else ''}hand held something and lost it on the way.")
        self.held = held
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

    def _tell(self, what, words, show=True, word=None):
        """`word` is what the rules of a site call it. Where one of them takes care of it, the AI at work and the person hear of it from there."""
        if word and self.rules and self.hands.watch.saw(word, words[0].upper() + words[1:]):
            return self._keep(what, words[0].upper() + words[1:], note=False)
        self.news[what] = words
        if show:
            self.shown[what] = time.monotonic(), words[0].upper() + words[1:]
            self._keep(what, self.shown[what][1])

    def _keep(self, what, say, note=True):
        self.saw.append(dict(what=what, say=say, at=round(time.monotonic() - self.began, 1)))
        if note:
            self.note(kind="watch", what=what, say=say)
        with contextlib.suppress(OSError):  # a full disk is no reason to stop looking
            for view, picture in self.pictures.items() if what not in ("grip", "slip", "onward") else ():
                (self.folder / f"look{self.looks:03d}-{view.replace(' ', '-')}.jpg").write_bytes(picture)

    @property
    def line(self):
        """The newest report in plain words for a person, or None."""
        why = self.why  # another thread may take it away
        if self.ended or why:
            return self.ended or f"{why} Nothing moves until it is clear."
        if self.silent >= SEVERAL:
            return NOBODY
        doubt = next((name for name, times in self.unsure.items() if times >= SEVERAL), None)
        new = max(list(self.shown.values()), default=None)
        return new[1] if new and time.monotonic() - new[0] < SHOWN else UNSURE.get(doubt)

    def summary(self):
        """For the try: how often it looked, how often no answer came, what that cost and what it saw."""
        return dict(looks=self.looks, lost=self.lost, usd=round(self.usd, 5), tokens=self.tokens[0], slowest=round(self.slowest, 1), saw=self.saw, ended=bool(self.ended))

    def _write(self, now, new):
        found = self.found or {}
        chance = lambda answer: answer and (round(answer["yes"], 2) if "yes" in answer else [answer["one"], round(answer["chances"][answer["one"]], 2)])
        row = dict(n=self.looks, at=round(now - self.began, 1), seconds=found.get("seconds"), usd=found.get("usd"),
                   says={name: chance(answer) for name, answer in (found.get("answers") or {}).items()}, **({"frozen": self.frozen} if self.frozen else {}),
                   **({"new": [[one["what"], one["sure"]] for one in new]} if new else {}), **({} if found else {"why": self.problem}))
        with contextlib.suppress(OSError, ValueError):
            add_line(self.folder / "looks.jsonl", row)


def _noun(colour, job):
    """What the job calls a thing of this colour, or None: "block" after "the red block"."""
    for word in re.findall(rf"\b{colour}\s+([^\W\d_]{{3,}})", job, re.IGNORECASE):
        if word.lower() not in ("and", "one", "ones", "into", "onto", "with", "from", "the"):
            return word[:-1] if word.endswith("s") and not word.endswith("ss") else word
    return None


def stands(then, now):
    """Whether a camera still stands as it did at the start, by OpenCV: True, False, or None when that cannot be told.

    The AI that only decides saw 2 of 22 moved cameras over a drawn desk. This saw 11 of them, and 122 of 194 pushes in the films of six real
    arms. It never took a standing camera for a moved one, in 214 drawn and 644 real pairs of pictures (30 December 2026).
    """
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None
    try:
        return _stands(cv2, np, *(cv2.GaussianBlur(cv2.imdecode(np.frombuffer(one, np.uint8), cv2.IMREAD_GRAYSCALE), (5, 5), 0) for one in (then, now)))
    except cv2.error:  # such as a picture in which nothing can be found
        return None


def _stands(cv2, np, then, now):
    points = cv2.goodFeaturesToTrack(then, 150, 0.01, 8)
    if points is None or then.shape != now.shape:
        return None
    there, found, _ = cv2.calcOpticalFlowPyrLK(then, now, points, None, maxLevel=4)
    back, again, _ = cv2.calcOpticalFlowPyrLK(now, then, there, None, maxLevel=4)
    far = lambda a, b: np.linalg.norm(a - b, axis=2)[:, 0]
    good = (found[:, 0] == 1) & (again[:, 0] == 1) & (far(points, back) < 1)
    if good.sum() < 12:
        return None
    share = (far(points, there)[good] < PUSH).mean()
    if share >= 0.1:
        return True if share > 0.3 else None
    # An arm or a person that fills the picture moves nearly all of these points too. But then the edges of the rest are where they were.
    old, new = cv2.Canny(then, 40, 100) > 0, cv2.dilate(cv2.Canny(now, 40, 100), np.ones((3, 3), np.uint8)) > 0
    return False if old.sum() > 200 and new[old].mean() < 0.45 else None


def shrink(frame, short=SHORT):
    """A picture as a camera gives it, as a small JPEG."""
    from PIL import Image

    image, out = Image.fromarray(frame), io.BytesIO()
    share = min(short / min(image.size), 1)
    if share < 1:
        image = image.resize([round(n * share) for n in image.size], Image.BILINEAR, reducing_gap=2.0)
    image.save(out, "JPEG", quality=85)
    return out.getvalue()
