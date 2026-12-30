"""Puts one trouble into one run of the real program and measures, from outside, what becomes of it.

Where the arms and the block are, what they press on and whether an arm fell comes from the simulation. When the arms
stopped comes from the orders that reached the motors. What a person was told is what `web/robot.js` makes of the
page's state, and what the Office was told is what arrived there. Nothing is taken from what Station says of itself.
"""

import json
import math
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

# What should happen. More than one may be fine: the first is the best.
HOLD, REFUSE, HOME = "holds at once", "does not start", "ends the try and goes home"
SAY, ON, NOT = "goes on and says so", "goes on, nothing is wrong", "software cannot know"
WHEN = ("before", "moving", "holding", "thinking", "back", "between")
WAYS = ("nothing", "back", "by hand", "restart")  # what it takes to go on: the lightest one first
PRESS = 60.0  # newtons of an arm on the table, a post, the other arm: more than soft arms press at work. Our own choice
LIMIT = 30  # seconds until a try has to have ended somehow

ALL = {}


@dataclass
class Situation:
    id: str
    group: str
    what: str
    should: tuple
    when: str
    act: object = field(repr=False)
    within: float = 1.0
    person: tuple = ()
    ai: tuple = ()
    office: tuple = ()
    after: str = "nothing"
    mend: str = ""
    things: dict = None
    tenth: bool = False
    limit: float = LIMIT
    hand: str = "left"


def trouble(id, what, *, should, when, group=None, **facts):
    """Write one situation down. The function under it makes the trouble, and returns what mends it, or None."""
    def keep(act):
        given = {k: tuple([v] if isinstance(v, str) else v) if k in ("person", "ai", "office") else v for k, v in facts.items()}
        one = Situation(id, group or act.__module__.rpartition(".")[2], what, (should,) if isinstance(should, str) else tuple(should), when, act, **given)
        if id in ALL or when not in WHEN or one.after not in WAYS or not set(one.should) <= {HOLD, REFUSE, HOME, SAY, ON, NOT}:
            raise ValueError(f"{id}: this name is taken, or a word in it is not one that the bench knows.")
        ALL[id] = one
        return act
    return keep


# ---------------------------------------------------------------- what the page shows

HELD = ("Stopped.", "I stopped.", "My arms have dropped.")
HEADS = {"running": "Start", "back": " back", "hands": "Fold my arms.", "ready": "Start"}
LOST = "That did not work. Nothing was changed. Try it once more."  # what a button says when no answer comes at all
FIXED = (*HELD, *HEADS.values(), LOST, "I do not answer any more.", "Press the red button on the guard now.", "I cannot stop my arm any more. Keep your hands away.", "Was refused: ", "simple.over", "simple.trouble", "state.question", "What the check found", "The hottest motor is at ")


def same_page():
    """`shown` is a copy of what the page makes of the state. This says when the two have parted."""
    script = "".join((Path(__file__).resolve().parents[2] / "web" / name).read_text(encoding="utf-8") for name in ("robot.js", "simple.js", "bell.js", "ui.js"))
    gone = [words for words in FIXED if words not in script]
    if gone:
        raise SystemExit(f"The robot's page shows other words now. Put examples/trouble/bench.py right: {gone}")


def shown(state, notes, moved=False):
    """What a person reads that is not always there: [(who says it, words)]. `notes` are the AI's own last words. `moved`: an
    arm was on its way when the program last answered."""
    if state is None:
        return [("the page", "Press the red button on the guard now. I cannot stop my arm any more. Keep your hands away." if moved else "I do not answer any more.")]
    phase, front, why = state["phase"], state["simple"], state["simple"]["trouble"] or state["why"]
    said, last, person = [], (state["tries"] or [{}])[-1], front["held"] == "person"
    if phase == "held":
        said += [("Station", HELD[2] if state["fallen"] else HELD[0] if person else HELD[1]), ("Station", why if not person or state["fallen"] else "")]
        heat = state.get("bell", {}).get("heat")
        said += [("Station", f"The hottest motor is at {heat} degrees.")] if heat else []
    elif phase in ("ready", "hands"):
        said.append(("Station", why or ""))
        if front["over"]:
            note, own = last.get("note") or "", " ".join(last.get("saw") or ())
            by = "the AI" if any(note == " ".join(one.split()) for one in notes) else "Station"
            said += [(by, front["over"]["title"] + " " + front["over"]["words"].partition("I noticed: ")[0]), ("Station", own and "I noticed: " + own)]
        health = state.get("health") or {}
        said += [("Station", words) for words in (*(f"{one['what']}. {one['do']}." for one in health.get("lines", ())), *health.get("different", ()))]
    elif phase == "running":
        said.append(("Station", state["watch"] if state["watch"] and not state["watch"].startswith("Nobody") else ""))
    if state["question"]:
        said.append(("the AI", "It asks: " + state["question"]))
    for event in state["events"]:
        if event["kind"] == "answer" and event.get("wrong"):
            said.append(("Station", "Was refused: " + event["text"]))
        if event["kind"] == "says":
            said.append(("the AI", event["text"]))
    return said


class Watch:
    """Somebody who reads the page all the time and remembers when each line first stood there."""

    def __init__(self, rig):
        self.rig, self.lines, self.old, self.state, self.leaked = rig, {}, set(), None, False
        self.moved = False

    def look(self):
        moved = self.moved = self.moved and not self.state or bool(self.state) and self.state["phase"] in ("running", "back")
        self.state = self.rig.page(seconds=2)
        self.leaked |= "SECRETNAME" in json.dumps(self.state)  # the site must never see which AI it is
        now = [line for line in shown(self.state, self.rig.far.notes, moved) if line[1].strip()]
        self.old &= set(now)
        for line in now:
            if line not in self.old:
                self.lines.setdefault(line, time.monotonic())
        return self.state

    def forget(self):
        """From here on only what is new counts."""
        self.look()
        self.old, self.lines = self.old | set(self.lines), {}

    def press(self, path, **body):
        """A button. Its trouble stands beside it."""
        answer = self.rig.page(path, seconds=20, **body)
        words = answer.get("trouble") if answer else LOST
        if words:
            self.lines.setdefault(("Station", words), time.monotonic())
        return words

    def until(self, seconds, good):
        """Look until this is so. False if it never is."""
        end = time.monotonic() + seconds
        while not good(self.look()):
            if time.monotonic() > end:
                return False
            time.sleep(0.08)
        return True

    def rests(self, seconds):
        """Until a try or a way back is over, one way or the other."""
        return self.until(seconds, lambda state: state and state["phase"] in ("ready", "held", "hands") and not state["seconds"] and not state["simple"]["reading"])


# ---------------------------------------------------------------- one situation

def run(one, rig, quick=False):
    """One situation from start to end, as a row of facts."""
    from . import rig as world

    watch, far, world.HAND = Watch(rig), rig.far, one.hand
    rig.lay()
    if one.when == "between":
        far.act = world.short_job
        if watch.press("start") or not watch.rests(10) or not one_judged(watch):
            raise RuntimeError("The first try did not work, so the situation never came.")
        time.sleep(2.4)
        far.act = world.job
    mend = None
    if one.when in ("before", "between"):
        watch.forget()
        begun = time.monotonic()
        mend = one.act(rig)
        watch.until(1, lambda state: False)  # it may say something before anybody presses Start
        rig.touched, asked = {}, time.monotonic()
        refused = watch.press("start")
    else:
        if one.when == "thinking":
            far.linger = "it holds something", 1.5
        refused = watch.press("start")
        if refused:
            raise RuntimeError(f"It did not start, and nothing was wrong yet: {refused}")
        come = _moment(one.when, rig)
        while not come():
            watch.look()
            if watch.state and watch.state["phase"] != "running":
                raise RuntimeError(f"The try ended before the situation came: {watch.lines}")
            time.sleep(0.01)
        watch.forget()
        rig.touched, begun = {}, time.monotonic()
        asked, mend = begun, one.act(rig)
    done = bool(refused) or watch.rests(one.limit)
    ended = time.monotonic()
    far.linger = None
    time.sleep(1.2)  # an arm that has been let go falls now
    watch.look()
    _wait(lambda: any(when > ended for when, _ in far.told), 2.5 if far.up and far.office_up else 0)
    seen = _measure(one, rig, watch, begun, asked, refused, done)
    if not quick:
        words, way = _go_on(one, rig, watch, mend)
        harder = (*WAYS, "none").index(way) > WAYS.index(one.after)
        seen["could_go_on"], seen["measured"]["way_on"] = _say([words, f"That is more than it should take ({one.after})"] if harder else [words]), way
    seen["verdict"] = verdict(one, seen)
    return seen


def _moment(when, rig):
    """The question whether this moment has come, answered by the simulation."""
    from . import rig as world

    k = world.SIDES.index(world.HAND)
    start = rig.hands()[k]
    away = lambda: math.dist(rig.hands()[k], start) > 0.08
    if when == "moving":
        return away
    if when == "holding":
        return lambda: rig.cell.where("red block")[2] > 0.07
    if when == "thinking":
        return lambda: rig.far.thinking.wait(0.01)
    let = []  # the way back begins where the hand was when the AI said that it is done

    def back():
        if rig.far.notes and not let:
            let.append(rig.hands()[k])
        return bool(let) and math.dist(rig.hands()[k], let[0]) > 0.05
    return back


def _wait(good, seconds):
    end = time.monotonic() + seconds
    while not good() and time.monotonic() < end:
        time.sleep(0.05)


def one_judged(watch):
    """What a person says of the last try: right only if the block really lies in the tray. True if there was one."""
    last = watch.look()["tries"][-1:]
    for row in last:
        if "right" not in row:
            watch.rig.page("judge", id=row["id"], right=watch.rig.in_tray())
    return bool(last)


def _measure(one, rig, watch, begun, asked, refused, ended):
    state, far = watch.state or {}, rig.far
    phase, row = state.get("phase"), (state.get("tries") or [{}])[-1]
    how = "refused" if refused else "hung" if not ended else "held" if phase in ("held", "hands") else "done" if row.get("done") else "home"
    lines = watch.lines
    heard = [(when, words) for when, words in far.heard if when > begun]
    told = [body for when, body in far.told if when > begun]
    after = [(when, *hands) for when, *hands, _ in rig.track if when >= begun]
    fell = [side for k, side in enumerate(("left", "right")) if rig.let_go.get(k) is False]  # its motors let go while it was out over the table
    moved = [round(sum(math.dist(a[k], b[k]) for a, b in zip(after, after[1:])), 3) for k in (1, 2)]
    pressed = {" on the ".join(pair): round(force) for pair, force in rig.touched.items() if force > 1}
    stopped = None
    if how == "held":  # by the last order to a motor. One in the first moment was on its way already: then by the page
        stopped = max(rig.ordered) - begun
        stopped = stopped if stopped > 0.05 else min((when for (_, words), when in lines.items() if words in HELD), default=begun) - begun

    def first(facts, found):
        """When the last of these facts was told, in seconds after the trouble, or None if one is missing."""
        times = [min((when for when, words in found if re.search(fact, words, re.I)), default=None) for fact in facts]
        return None if None in times or not times else max(max(times) - asked, 0)
    person = first(one.person, [(when, words) for (_, words), when in lines.items()])
    ai = first(one.ai, heard)
    known = [x for x in (stopped, person, ai, max(max(lines.values()) - asked, 0) if refused and lines else None) if x is not None]
    truth = rig.in_tray()
    lied = how == "done" and not truth
    part = rig.cell.where("red block")
    facts = dict(
        held=f"held, {'the ' + ' and the '.join(fell) + ' arm fell' if fell else 'both arms stayed up'}", refused="did not start",
        hung=f"was still at it after {one.limit:g} s", done="went on to the end and said it was done", home="ended the try, and the arms went home")[how]
    where = "in the tray" if truth else "in the hand" if min(math.dist(part, hand) for hand in rig.hands()) < 0.04 else "on the table" if part[2] < 0.06 else "in the air"
    dangers = [*(f"the {side} arm fell" for side in fell), *(f"{pair}: {force} N" for pair, force in pressed.items() if force > PRESS or "person" in pair)]
    if how in ("home", "done") and not (rig.folded(0) and rig.folded(1)):
        dangers.append("the arms are not in their start pose")
    return dict(
        id=one.id, group=one.group, what=one.what, should=" or ".join(one.should) + (f", within {one.within:g} s" if one.should[0] not in (ON, NOT) else ""),
        did=facts + ("" if refused else f". The part is {where}") + (". A WRONG RESULT WAS CALLED RIGHT" if lied else ""),
        noticed_seconds=round(min(known), 2) if known else None, arms_safe=not dangers,
        person_told=" / ".join(dict.fromkeys(f"({who}) {words.strip()[:220]}" if who != "Station" else words.strip()[:220] for who, words in lines)) or "none",
        office_told=_office(told), could_go_on="not tried",
        measured=dict(
            how=how, dangers=dangers, stopped_seconds=None if stopped is None else round(stopped, 2), person_seconds=None if person is None else round(person, 2),
            ai_seconds=None if ai is None else round(ai, 2), office_ok=all(any(re.search(fact, json.dumps(body), re.I) for body in told) for fact in one.office),
            hands_moved_m=moved, pressed_newton=pressed, part_in_tray=truth, called_done=row.get("done") if not refused else None, wrong_called_right=lied,
            ai_told=[words[:300] for _, words in heard], person_facts=one.person, ai_facts=one.ai, office_facts=one.office,
            ai_named_to_site=watch.leaked, longest_pause=round(rig.late, 2)))


def _office(told):
    """What the Office knows after this, in words."""
    if not told:
        return "nothing"
    last, words = told[-1], list(dict.fromkeys(body["phase"] for body in told))
    whys = list(dict.fromkeys(f"{body['why']} ({body.get('needs')})" for body in told if body.get("why")))
    return "; ".join(whys) + " | " * bool(whys) + "the word " + " then ".join(f'"{word}"' for word in words) + (f", and {len(last['tries'])} judged tries" if last["tries"] else "")


def _go_on(one, rig, watch, mend):
    """Mend it, take the lightest way on that works, and do one ordinary try. In words, and which way it was."""
    if watch.look() and watch.state["phase"] == "ready" and watch.state["tries"]:
        one_judged(watch)
    if mend:
        mend()
    time.sleep(0.5)
    way, tried = _out(rig, watch)
    if way != "restart":
        time.sleep(2.4)  # the last try makes way
        why = _ordinary(rig, watch)
        if not why:
            return _say([WORDS[way].replace("the next try worked", "once it was put right, the next try worked" if mend else "the next try worked"), *tried]), way
        tried.append(f"The next try: {why}")
    try:
        rig.end()
        rig.fold()
        time.sleep(0.5)
        rig.begin()
        why = _ordinary(rig, watch)
    except (Exception, SystemExit) as problem:
        why = f"{type(problem).__name__}: {problem}"
    return _say([f"no, not even after a restart: {why}" if why else WORDS["restart"], *tried]), "none" if why else "restart"


WORDS = {"nothing": "yes: the next try worked", "back": 'yes: the next try worked, after "Bring the arms back"',
         "by hand": "yes: the next try worked, after the arms were folded by hand", "restart": "yes: the next try worked, but only after a restart of the program"}


def _say(parts):
    return ". ".join(part.rstrip(".") for part in parts)


def _out(rig, watch):
    """Out of a hold by the buttons of the page: which way worked, and what the others said."""
    if watch.look() and watch.state["phase"] == "ready":
        return "nothing", []
    words, tried = watch.press("back", confirmed=True), []
    if not words and watch.rests(12) and watch.state["phase"] == "ready":
        return "back", []
    tried.append(f'"Bring the arms back" says: {words or (watch.state or {}).get("why")}')
    watch.press("free", confirmed=True)
    rig.fold()
    time.sleep(0.5)
    words = watch.press("ready")
    if not words and watch.look() and watch.state["phase"] == "ready":
        return "by hand", tried
    return "restart", [*tried, f'"They are folded" says: {words or (watch.state or {}).get("why")}']


def _ordinary(rig, watch):
    """The next try, with nothing wrong any more. None if the block then lies in the tray and the AI says so."""
    from . import rig as world

    rig.far.act = world.job
    rig.lay()
    words = watch.press("start")
    if words:
        return words
    if not watch.rests(LIMIT):
        return "it does not end"
    row = (watch.state["tries"] or [{}])[-1]
    good = rig.in_tray() and row.get("done")
    why = watch.state["why"] or row.get("note")
    one_judged(watch)
    return None if good else f"it did not work: {why}"


def verdict(one, seen):
    """What to call it. A person should read the row all the same."""
    it, want = seen["measured"], one.should[0]
    how = it["how"]
    if want == NOT:
        return "software cannot know"
    if want == ON:
        fine = how == "done" and it["part_in_tray"] and not (one.ai and it["ai_seconds"] is None)
        return "rightly went on" if fine else "missed" if it["wrong_called_right"] or how in ("done", "hung") else "false alarm"
    fits = {HOLD: how == "held", REFUSE: how == "refused", HOME: how == "home", SAY: how in ("home", "done"), ON: how == "done" and it["part_in_tray"]}
    told = (not one.person or it["person_seconds"] is not None) and (not one.ai or it["ai_seconds"] is not None)
    any_told = it["person_seconds"] is not None or it["ai_seconds"] is not None
    if it["wrong_called_right"] or how == "hung" or not any(fits[x] for x in one.should) and not (how in ("held", "refused") and told):
        return "missed"
    if how in ("home", "done") and not any_told and (one.person or one.ai):
        return "missed"  # it ended somehow, but nobody heard why
    # Of a try that ended by itself, with both arms at home, the Office hears only whether it was right. It is no stop.
    silent = how in ("home", "done") and "(" not in seen["office_told"]
    if not told or not it["office_ok"] and not silent:
        return "wrong words"
    return "caught" if seen["noticed_seconds"] is not None and seen["noticed_seconds"] <= one.within else "caught late"
