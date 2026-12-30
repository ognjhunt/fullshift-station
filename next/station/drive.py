"""AN EXPERIMENT: a whole job without a chat AI that decides each move.

Our own program finds the things on the table and the free places in a tray, by colour and distance in the picture from above,
and draws a number on each. An AI that only decides (`station.decide`) then chooses among them: is the job done, what
to do next, which numbered thing, to which numbered place. `station.agent.Hands` plans the way, checks it and refuses, as for
every other AI. One such question costs about a fiftieth of a cent and takes less than a second.

    brain = Driver(make(entry), chat=brains.Chat(...))      works where a `station.brains` AI works: robot.fixed = brain

When its best answer is not good enough twice in a row, it asks the chat AI once, with the same questions, and goes on. When
that does not help either, it ends the job and says so. "Done" needs two sure answers from two pictures.

What it cannot do: it needs a camera above that measures distance. It knows loose things of one colour up to 15 cm high that
fit between two fingers, and flat areas with another colour than the table, such as a tray. Two things of one colour that
touch are one thing to it. It does not fold, open, turn over, stack or pour.
"""

import colorsys
import io
import math
import threading
import time
from dataclasses import dataclass, field

from .agent import SIDES
from .decide import NoAnswer
from .pair import Held
from .watch import ask_chat

SURE = 0.7  # the line for every answer. It fits one model only: `examples/decide_test.py` measures it
MESH = 8  # pixels between two measured points. Close to a thing it is every pixel
LOW, TALL = 0.012, 0.15  # metres above the table: less is flat, more is an arm
THIN = 0.012  # metres: what is thinner is a rim or an edge
ARM = 0.07  # metres around the middle line of an arm where nothing is taken for a thing
ALIKE = 0.012, 0.03  # how far the colours of two neighbours may differ on a flat area, and on a thing
AREA = 0.08, 0.5  # metres: the sides that a tray may have
APART = 0.065  # metres between two places
HIGH = 0.15  # metres above the table on the way
LEANS = (90, 70, 55)
ASIDE = (55, 35)  # degrees that a folded arm turns away from the table while the camera looks
TRIES, CHATS = 3, 5  # how often one thing may slip away, and how often the chat AI is asked in one job
FIRST = 11  # the number of the first place. Things have 1 to 9
TOOLS = {"carry": "At least one thing still has to be picked up and put where the job wants it.",
         "finish": "Every thing that the job names lies where the job wants it. Nothing is left to do.",
         "ask the person": "A thing is missing or broken, a person or something strange is there, or the picture is not clear."}


@dataclass
class Thing:
    at: tuple  # the middle of its top, in metres
    sides: tuple  # its two sides seen from above, the longer one first
    turn: float  # degrees from ahead to its longer side
    tall: float
    base: float  # what it stands on
    colour: str
    pixel: tuple
    area: int = None  # which area it lies in

    def words(self):
        where = "on the table" if self.area is None else f"in area {'ABCDEFGH'[self.area]}"
        return f"{self.colour}, {self.sides[0] * 100:.0f} x {self.sides[1] * 100:.0f} cm, {self.tall * 100:.0f} cm high, now {where}"


@dataclass
class Area:
    """A flat, four-sided piece of another colour, such as the inside of a tray."""

    at: tuple
    sides: tuple
    turn: float
    base: float
    colour: str
    spots: list = field(default_factory=list)  # free places in it, each (x, y)


# ---------------------------------------------------------------- finding

def find(picture, spot, arms=(), table=0.0):
    """The things and the areas in a JPEG from above. `spot(x, y)` tells the place behind a pixel, `arms` are lines ((x, y, z), (x, y, z))."""
    import numpy as np
    from PIL import Image

    image = np.asarray(Image.open(io.BytesIO(picture)).convert("RGB")).astype(float)
    ys, xs = (range(MESH // 2, size, MESH) for size in image.shape[:2])
    places = np.array([[spot(x, y) or (np.nan,) * 3 for x in xs] for y in ys])
    rows, columns = places.shape[:2]
    paint = image[: rows * MESH, : columns * MESH].reshape(rows, MESH, columns, MESH, 3).mean(axis=(1, 3))
    tint = paint / np.maximum(paint.sum(axis=2, keepdims=True), 1)
    up = places[:, :, 2] - table
    free = ~np.isnan(up) & (up > -0.02) & (up < TALL) & ~_near(np, places, arms)
    flat, raised = _patches(np, free & (up < LOW), tint, ALIKE[0]), _patches(np, free & (up >= LOW), tint, ALIKE[1])
    areas = []
    for patch in sorted(flat, key=len, reverse=True)[1:]:  # the largest one is the table
        cells = tuple(np.array(patch).T)
        middle, sides, turn = _frame(np, places[cells][:, :2])
        if not (AREA[0] <= sides[1] and sides[0] <= AREA[1]):
            continue
        inside = _inside(np, places[:, :, :2], middle, sides, turn)
        own = np.zeros((rows, columns), bool)
        own[cells] = True
        if (inside & (own | (up >= LOW))).sum() < 0.8 * inside.sum():
            continue  # a shadow or a spot of light has another shape
        areas.append(Area(middle, sides, turn, float(np.median(places[cells][:, 2])), _name(np.median(paint[cells], axis=0))))
    things = []
    for patch in sorted(raised, key=len, reverse=True):
        cells = tuple(np.array(patch).T)
        top, colour = up[cells].max(), np.median(tint[cells], axis=0)
        rim = top < 0.06 and any(abs(tint_of(np, tint, places, one) - colour).max() < ALIKE[1] and _inside(
            np, places[cells][:, :2], one.at, one.sides, one.turn, 0.015).mean() < 0.3 for one in areas)
        if len(patch) < 2 and top < 0.02 or rim:
            continue
        found = _closer(np, image, spot, cells, colour, table)
        if found is None:
            continue
        points, at = found
        high = points[points[:, 2] > np.percentile(points[:, 2], 95) - 0.008]
        middle, sides, turn = _frame(np, high[:, :2])
        area = next((n for n, one in enumerate(areas) if _well_inside(one, *middle, 0.01)), None)
        base, top = table if area is None else areas[area].base, float(np.median(high[:, 2]))
        if sides[1] < THIN or top - base < 0.008 or any(math.dist(middle, one.at[:2]) < one.sides[1] / 2 for one in things):
            continue  # a piece of a rim, or the side of a thing that is known already
        things.append(Thing((*middle, top), sides, turn, top - base, base, _name(np.median(paint[cells], axis=0)), at, area))
    return sorted(things, key=lambda one: one.pixel)[:9], areas[:8]


def tint_of(np, tint, places, area):
    """The colour of an area, without its brightness."""
    return np.median(tint[_inside(np, places[:, :, :2], area.at, area.sides, area.turn)], axis=0)


def _near(np, places, arms):
    """Which points are part of an arm, by where its joints are."""
    near = np.zeros(places.shape[:2], bool)
    for a, b in arms:
        a, way = np.array(a), np.subtract(b, a)
        share = np.clip(np.nan_to_num((places - a) @ way) / max(way @ way, 1e-9), 0, 1)
        with np.errstate(invalid="ignore"):
            near |= np.linalg.norm(places - a - share[:, :, None] * way, axis=2) < ARM
    return near


def _patches(np, cells, tint, alike):
    """Neighbours of nearly the same colour belong together: lists of (row, column)."""
    left, found = set(map(tuple, np.argwhere(cells))), []
    while left:
        patch = [left.pop()]
        for row, column in patch:
            for next_ in ((row + 1, column), (row - 1, column), (row, column + 1), (row, column - 1)):
                if next_ in left and abs(tint[next_] - tint[row, column]).max() < alike:
                    left.remove(next_)
                    patch.append(next_)
        found.append(patch)
    return found


def _closer(np, image, spot, cells, colour, table):
    """All points of one thing, measured finely, and the pixel in its middle."""
    (top, left), (bottom, right) = (np.min(cells, axis=1) - 1) * MESH, (np.max(cells, axis=1) + 2) * MESH
    points, pixels = [], []
    for y in range(max(top, 0), min(bottom, image.shape[0])):
        for x in range(max(left, 0), min(right, image.shape[1])):
            seen = image[y, x]
            if abs(seen / max(seen.sum(), 1) - colour).max() < 2 * ALIKE[1]:
                place = spot(x, y)
                if place and LOW <= place[2] - table < TALL:
                    points.append(place)
                    pixels.append((x, y))
    return (np.array(points), tuple(int(v) for v in np.median(pixels, axis=0))) if len(points) >= 40 else None


def _frame(np, points):
    """The smallest four-sided frame around points on the table: its middle, its sides (the longer one first) and its turn."""
    best = None
    for turn in range(0, 90, 3):
        c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
        along = points @ np.array([[c, -s], [s, c]])
        low, high = np.percentile(along, 0.5, axis=0), np.percentile(along, 99.5, axis=0)
        if best is None or np.prod(high - low) < best[0] - 1e-7:
            x, y = (low + high) / 2
            best = np.prod(high - low), (float(c * x - s * y), float(s * x + c * y)), tuple(map(float, high - low)), turn
    _, middle, (a, b), turn = best
    return (middle, (a, b), float(turn)) if a >= b else (middle, (b, a), float(turn + 90))


def _inside(np, points, middle, sides, turn, less=0.0):
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    off = np.nan_to_num(points - np.array(middle), nan=9.0)
    along, across = off[..., 0] * c + off[..., 1] * s, off[..., 1] * c - off[..., 0] * s
    return (abs(along) <= sides[0] / 2 - less) & (abs(across) <= sides[1] / 2 - less)


def _well_inside(area, x, y, less=0.015):
    import numpy as np

    return bool(_inside(np, np.array([x, y]), area.at, area.sides, area.turn, less))


def _name(paint):
    """A word for a colour."""
    hue, full, light = colorsys.rgb_to_hsv(*(float(v) / 255 for v in paint))
    if light < 0.2:
        return "black"
    if full < 0.18:
        return "white" if light > 0.7 else "grey"
    names = ((0.04, "red"), (0.11, "orange or brown"), (0.18, "yellow"), (0.45, "green"), (0.52, "turquoise"), (0.7, "blue"), (0.8, "violet"),
             (0.94, "pink"), (1.01, "red"))
    return next(name for end, name in names if hue < end)


def spots(area, things, room):
    """Free places in an area for a thing that needs `room` metres around its middle, APART from each other."""
    c, s = math.cos(math.radians(area.turn)), math.sin(math.radians(area.turn))
    left = [side / 2 - room - 0.005 for side in area.sides]
    steps = [max(1, round(2 * most / 0.015)) for most in left]
    found = []
    for i in range(steps[0] + 1) if min(left) >= 0 else ():
        for k in range(steps[1] + 1):
            a, b = left[0] * (2 * i / steps[0] - 1), left[1] * (2 * k / steps[1] - 1)
            spot = area.at[0] + a * c - b * s, area.at[1] + a * s + b * c
            if all(math.dist(spot, one.at[:2]) > room + one.sides[0] / 2 + 0.004 for one in things) and all(math.dist(spot, one) >= APART for one in found):
                found.append(spot)
    return found


# ---------------------------------------------------------------- numbers in the picture

def mark(picture, things, places, pixel, long=1024):
    """Two JPEGs of the part of the picture where the work is: as it is, and with a number beside each thing and on each place."""
    from PIL import Image, ImageDraw

    image = Image.open(io.BytesIO(picture)).convert("RGB")
    points = [one.pixel for one in things] + [pixel[n] for n in places]
    if points:
        left, top, right, bottom = (f(p[k] for p in points) + d for f, k, d in ((min, 0, -90), (min, 1, -90), (max, 0, 90), (max, 1, 90)))
        left, top, right, bottom = max(left, 0), max(top, 0), min(right, image.width), min(bottom, image.height)
    else:
        left, top, right, bottom = 0, 0, *image.size
    share = long / max(right - left, bottom - top)
    image = image.crop((left, top, right, bottom)).resize((round((right - left) * share), round((bottom - top) * share)), Image.LANCZOS)
    plain, draw = _jpeg(image), ImageDraw.Draw(image)
    for n, place in places.items():
        x, y = (pixel[n][0] - left) * share, (pixel[n][1] - top) * share
        draw.rectangle((x - 17, y - 14, x + 17, y + 14), fill=(25, 60, 170), outline="white", width=2)
        draw.text((x, y), str(n), fill="white", font_size=22, anchor="mm")
    for n, one in enumerate(things, 1):
        x, y = (one.pixel[0] - left) * share, (one.pixel[1] - top) * share
        a, b = min(max(x + 46, 20), image.width - 20), min(max(y - 46, 20), image.height - 20)
        draw.line((x, y, a, b), fill="black", width=3)
        draw.ellipse((a - 18, b - 18, a + 18, b + 18), fill=(255, 225, 40), outline="black", width=2)
        draw.text((a, b), str(n), fill="black", font_size=26, anchor="mm")
    return plain, _jpeg(image)


def _jpeg(image):
    out = io.BytesIO()
    image.save(out, "JPEG", quality=88)
    return out.getvalue()


# ---------------------------------------------------------------- asking and choosing

def questions(things, places):
    """Is it done, what next, and for each thing: must it still be moved, and to which place. `places` is {number: (area, x, y)}."""
    asked = {"done": {"ask": "Is the job finished?", "yes": "Every thing that the job names lies where the job wants it.",
                      "no": "At least one thing lies elsewhere, on a rim or is missing."},
             "tool": {"ask": "What should the robot do next?", "one_of": TOOLS}}
    goals = {str(n): f"A free place in area {'ABCDEFGH'[area]}." for n, (area, _, _) in places.items()}
    for n, _ in enumerate(things, 1):
        asked[f"move_{n}"] = {"ask": f"Must the thing with the number {n} still be picked up and put somewhere else, for this job?",
                              "yes": "The job names it, and it does not lie yet where the job wants it.",
                              "no": "It lies right already, or the job does not name it."}
        if len(goals) > 1:
            asked[f"goal_{n}"] = {"ask": f"To which numbered place should the thing with the number {n} go, for this job?", "one_of": goals}
    return asked


def notes(job, things, areas, places):
    lines = [f"A robot arm works at a table, seen from above. The job:\n{job}",
             'A program has put numbers into the picture "numbered": things have a black number in a yellow circle with a line to the thing, free places a '
             'white number in a blue box. "above" is the same picture without them.',
             "Things: " + ("; ".join(f"{n} is {one.words()}" for n, one in enumerate(things, 1)) or "none") + "."]
    for k, area in enumerate(areas):
        free = [str(n) for n, (of, _, _) in places.items() if of == k]
        size = f"{area.sides[0] * 100:.0f} x {area.sides[1] * 100:.0f} cm"
        lines.append(f"Area {'ABCDEFGH'[k]} is flat, {area.colour}, {size}. Free places in it: {', '.join(free) or 'none'}.")
    return "\n".join(lines)


def choose(answers, count, places, line=SURE):
    """("finish",), ("ask",) or ("carry", thing, [places, the best one first]), or None when the answers are not sure or do not fit each other.

    Several free places can be equally right, and then none of them gets much. So the places of one area count together.
    """
    done, tool = answers.get("done"), answers.get("tool")
    need = {n: (answers.get(f"move_{n}") or {}).get("yes") for n in range(1, count + 1)}
    if done is None or tool is None or None in need.values() or max(tool["chances"].values()) < line:
        return None
    if tool["one"] == "ask the person":
        return ("ask",)
    if tool["one"] == "finish":
        return ("finish",) if done["yes"] >= line and all(chance <= 0.5 for chance in need.values()) else None
    first = max(need, key=need.get, default=None)
    if done["yes"] > 1 - line or first is None or need[first] < line or not places:
        return None
    goal = answers.get(f"goal_{first}") if len(places) > 1 else {"chances": {str(n): 1.0 for n in places}}
    if goal is None:
        return None
    sums = {}
    for n, (area, _, _) in places.items():
        sums[area] = sums.get(area, 0) + goal["chances"][str(n)]
    best = max(sums, key=sums.get)
    if sums[best] < line:
        return None
    return "carry", first, sorted((n for n in places if places[n][0] == best), key=lambda n: -goal["chances"][str(n)])


def certain(given, asked):
    """The words of a chat AI in the form of `station.decide`. What it left out is None."""
    found = {}
    for name, question in asked.items():
        said = given.get(name)
        if "one_of" in question:
            found[name] = said and {"one": said, "chances": {one: float(one == said) for one in question["one_of"]}}
        else:
            found[name] = said and {"yes": float(said == "yes")}
    return found


class Driver:
    """In the place of a chat AI: `run` does a whole job with the tools of `station.agent.Hands`."""

    def __init__(self, ai, chat=None, line=SURE, name=None):
        self.ai, self.chat, self.line, self.name = ai, chat, line, name or ai.name
        self.looks, self.said, self.stopped = [], [], threading.Event()  # what happened at each look, and what the person said

    def run(self, hands, prompt, stopped, seconds):
        until, found = time.monotonic() + seconds, {"ended": "ended", "tokens": [0, 0], "calls": 0, "chat_calls": 0, "chat_tokens": [0, 0]}
        self.looks, self.said, self.stopped = [], [], stopped
        try:
            return self._work(hands, found, until)
        except Held:  # `station.agent.work` says why
            return found

    def _work(self, hands, found, until):
        stopped, doubts, dones, missed = self.stopped, 0, 0, 0
        self._aside(hands, range(len(hands.sides)))
        while not hands.result:
            if stopped.is_set() or time.monotonic() > until:
                return dict(found, ended="stopped" if stopped.is_set() else "out of time")
            answer, wrong = self._call(hands, "look")
            if wrong:
                return dict(found, why=" ".join(a for a in answer if isinstance(a, str))[:300])
            act, things, areas, places, sent = self._decide(hands, answer[answer.index("above:") + 1], found)
            doubts = 0 if act else doubts + 1
            if doubts == 1:
                time.sleep(0.5)
                continue
            act = act or self._chat(sent, len(things), places, found)
            doubts = 0
            if act is None:
                self._end(hands, False, "It was not sure what to do next.")
            elif act[0] == "ask":
                self._end(hands, False, "Something is not as it should be. Please have a look.")
            elif act[0] == "finish":
                dones += 1
                if dones > 1:
                    self._end(hands, True, "Everything lies where the job wants it, in two pictures.")
            else:
                thing, area, dones = things[act[1] - 1], places[act[2][0]][0], 0
                hands.note(kind="says", text=f"I take the {thing.colour} thing and put it into area {'ABCDEFGH'[area]}.")
                begun = time.monotonic()
                why = self._carry(hands, thing, [places[n][1:] for n in act[2]], areas[area], things)
                self.looks[-1].update(moving=round(time.monotonic() - begun, 2), missed=why)
                missed = missed + 1 if why else 0
                if missed >= TRIES:
                    self._end(hands, False, f"It did not work: {why}.")
            if hands.closed or hands.pair.fault:
                return found
        return dict(found, ended="finished")

    def _call(self, hands, name, **given):
        """One call of a tool. What the person says goes along with the next question."""
        answer, wrong = hands.call(name, given)
        self.said += [a for a in answer if isinstance(a, str) and a.startswith("The person says")]
        return answer, wrong

    def _end(self, hands, done, note):
        """The last call. If the arms cannot go home, the job is over all the same, and `station.agent.work` sees to them."""
        if self._call(hands, "finish", done=done, note=note)[1]:
            self._call(hands, "finish", done=False, note=note if not done else "It looks done, but the arms could not go home as they should.")
            hands.closed = hands.closed or not hands.result

    # ------------------------------------------------------------ asking

    def _decide(self, hands, picture, found):
        """One look: what to do, or None when it is not sure, and what that is about."""
        spot, begun = lambda x, y: hands.eyes.spot("above", x, y), time.monotonic()
        things, areas = find(picture, spot, _lines(hands), hands.table)
        room = max([one.sides[0] / 2 for one in things if one.area is None] or [0.025]) + 0.01
        free = [(k, x, y) for k, area in enumerate(areas) for x, y in spots(area, things, room)]
        places = dict(enumerate(free[:60], FIRST))
        plain, numbered = mark(picture, things, places, _pixels(spot, picture, places))
        job = hands.job.path.read_text(encoding="utf-8") if hands.job.path.is_file() else ""
        sent = questions(things, places), {"above": plain, "numbered": numbered}, "\n".join([notes(job, things, areas, places), *self.said[-3:]])
        look = {"by": "decide", "things": [one.words() for one in things], "at": [[*one.at, one.turn] for one in things], "places": len(places),
                "finding": round(time.monotonic() - begun, 2)}
        try:
            got = self.ai.decide(*sent)
            found["tokens"], found["calls"] = [a + b for a, b in zip(found["tokens"], got["tokens"] or (0, 0))], found["calls"] + 1
            act = choose(got["answers"], len(things), places, self.line)
            look.update(answers=got["answers"], deciding=got["seconds"])
        except NoAnswer as problem:
            act = None
            look.update(why=f"{problem} {problem.words}")
        self.looks.append(dict(look, act=act and act[:2]))
        return act, things, areas, places, sent

    def _chat(self, sent, count, places, found):
        """Once: the same questions to the chat AI."""
        if not self.chat or found["chat_calls"] >= CHATS:
            return None
        found["chat_calls"] += 1
        try:
            given, tokens = ask_chat(self.chat, *sent, self.stopped)
        except (OSError, ValueError):
            return None
        found["chat_tokens"] = [a + b for a, b in zip(found["chat_tokens"], tokens)]
        act = choose(certain(given, sent[0]), count, places, self.line)
        self.looks.append({"by": "chat", "answers": given, "act": act and act[:2]})
        return act

    # ------------------------------------------------------------ moving

    def _carry(self, hands, thing, goals, area, things):
        """Take one thing to the first of these places that a hand can reach. Why it did not work, or None."""
        if thing.sides[1] * 1000 > hands.wide - 8:
            return "it is too wide for the hand"
        pick, put, arm = self._plan(hands, thing, goals, area, things)
        if not pick:
            return "no hand reaches both it and its place"
        why = self._go(hands, pick)
        if not why and not hands._holds(arm):
            self._call(hands, "move", steps=[{SIDES[arm]: {"open": int(hands.wide)}}])
            why = "the hand did not get hold of it"
        elif not why and not self.stopped.is_set():
            why = self._go(hands, put)
        if not hands._holds(arm):
            self._aside(hands, [arm])
        return why

    def _go(self, hands, steps):
        """These steps, and those that are left once more when somebody's words ended them on the way. Why it did not work, or None."""
        for _ in range(3):
            answer, wrong = self._call(hands, "move", steps=steps)
            words = " ".join(a for a in answer if isinstance(a, str))
            if wrong:
                return f"the hand could not go there ({words[:200]})"
            if "You were stopped on the way" not in words or self.stopped.is_set():
                return None
            if "it holds something" in words and {"open": 0} in [next(iter(step.values())) for step in steps]:
                steps = steps[-1:]  # it has gripped already
        return "somebody spoke all the time"

    def _aside(self, hands, arms):
        """Out of the picture: folded as in the start pose, where arms rest without getting warm, but turned away from the table."""
        rest = hands.reach.hands(hands.pair.home)
        for angle in ASIDE:
            step = {}
            for arm in arms:
                (x, y, z), down, turn, twist = rest[arm]
                foot, way = hands.reach.model.body(SIDES[arm] + "_base").pos, angle if arm == 0 else -angle
                c, s = math.cos(math.radians(way)), math.sin(math.radians(way))
                step[SIDES[arm]] = {"x": foot[0] + (x - foot[0]) * c - (y - foot[1]) * s, "y": foot[1] + (x - foot[0]) * s + (y - foot[1]) * c,
                                    "z": z, "down": down, "turn": turn + way, "twist": twist, "open": int(hands.wide)}
            if self._fits(hands, hands.pair.commanded(hands.attempt), [step]):
                self._call(hands, "move", steps=[{side: {key: round(float(v), 4) for key, v in goal.items()} for side, goal in step.items()}])
                return

    def _plan(self, hands, thing, goals, area, things):
        """The steps to pick it up and to put it down with one hand at one lean, so that it stands as it stood before."""
        x, y, top = thing.at
        grip = thing.base + min(max(thing.tall * 0.5, 0.015), thing.tall)
        wide, high = min(thing.sides[1] * 1000 + 40, int(hands.wide)), max(hands.table + HIGH, top + 0.06)
        others = [one for one in things if one is not thing]
        square, there = abs(thing.sides[0] - thing.sides[1]) < 0.01, {}
        with hands.lock:
            pose = hands.pair.commanded(hands.attempt)
            feet = [hands.reach.hands(pose)[arm][0][:2] for arm in range(len(hands.sides))]
            for goal in goals:
                for lean in LEANS:
                    for arm in sorted(range(len(feet)), key=lambda k: math.dist(feet[k], (x, y)) + math.dist(feet[k], goal)):
                        ahead, side = hands.reach.bearing(arm, (x, y)), SIDES[arm]
                        best = lambda t: _crowded(x, y, t, wide, others) if lean > 85 else abs(_half(t - ahead))
                        for turn in sorted([thing.turn, thing.turn + 90] if square else [thing.turn], key=best):
                            # A leaning hand turns towards the thing. Twisted instead, one finger would be lower than the other
                            way = {"down": lean, "turn": _half(turn) if lean > 85 else ahead + _half(turn - ahead), "twist": 0}
                            back = dict(way, turn=_half(area.turn) if lean > 85 else hands.reach.bearing(arm, goal) + way["turn"] - ahead)
                            if (arm, lean, turn) not in there:
                                there[arm, lean, turn] = self._reaches(hands, pose, arm, (x, y, grip), way)
                            if not there[arm, lean, turn] or not self._reaches(hands, pose, arm, (*goal, high), back):
                                continue  # quick to find out, while a whole way that fails takes long
                            pick = [{side: dict(way, x=x, y=y, z=high, open=wide)}, {side: {"z": grip}}, {side: {"open": 0}}, {side: {"z": high}}]
                            put = [{side: dict(back, x=goal[0], y=goal[1], z=high)}, {side: {"z": grip - thing.base + area.base + 0.005}},
                                   {side: {"open": min(wide, thing.sides[1] * 1000 + 24)}}, {side: {"z": high}}]
                            if self._fits(hands, pose, pick + put):
                                return pick, put, arm
        return None, None, None

    def _reaches(self, hands, pose, arm, place, way):
        try:
            hands.reach.path(pose, {arm: (place, way["down"], way["turn"], way["twist"])})
            return True
        except ValueError:
            return False

    def _fits(self, hands, pose, steps):
        try:
            for step in steps:
                rows, _ = hands._plan(pose, step, 4.0)
                pose = rows[-1]
            return True
        except ValueError:
            return False


def _half(angle):
    """Two fingers are the same after half a turn."""
    return (angle + 90) % 180 - 90


def _crowded(x, y, turn, wide, others):
    """How near the opened fingers come to other things: the smaller, the better."""
    c, s, far = -math.sin(math.radians(turn)), math.cos(math.radians(turn)), wide / 2000 + 0.01
    return -min((math.dist((x + way * far * c, y + way * far * s), one.at[:2]) for one in others for way in (1, -1)), default=1.0)


def _lines(hands):
    """The arms as lines from joint to joint, where they are now."""
    reach, found = hands.reach, []
    with reach.lock:
        reach._place(hands.pair.measured())
        for k in range(reach.model.nbody):
            body = reach.model.body(k)
            if body.name.startswith(tuple(side + "_" for side in hands.sides)):
                parent = reach.model.body(int(body.parentid[0]))
                here = tuple(map(float, reach.data.xpos[k]))
                found.append((tuple(map(float, reach.data.xpos[parent.id])) if parent.id and parent.name.startswith(("left_", "right_")) else here, here))
    return found


def _pixels(spot, picture, places):
    """Where places on the table are in the picture: from a few measured pixels, by the way in which a flat table is seen."""
    if not places:
        return {}
    import numpy as np
    from PIL import Image

    from .eyes import flat

    wide, tall = Image.open(io.BytesIO(picture)).size
    seen = [((x, y), spot(x, y)) for x in range(wide // 8, wide, wide // 8) for y in range(tall // 6, tall, tall // 6)]
    seen = [(at, place) for at, place in seen if place and abs(place[2]) < 0.008]
    matrix, _ = flat([(at, place[:2]) for at, place in seen])
    back = np.linalg.inv(np.array(matrix))
    found = {}
    for n, (_, x, y) in places.items():
        a, b, c = back @ np.array([x, y, 1.0])
        found[n] = float(a / c), float(b / c)
    return found
