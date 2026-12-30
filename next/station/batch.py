"""It keeps going: one press starts a row of rounds, and after each of them this program decides whether there is another one.

A round is one try (`robot.start`): a fresh start of the AI that works, with the job and the newest pictures. After it the
checker looks (`station.check`), and `decide` says what follows from what both said. Neither of them can start a batch, clear
a hold or change a limit, and neither is believed alone. Whatever is not clear ends in rest, with the arms in their start pose
and a sentence for a person. A batch that has ended never starts again by itself.

`tell` is the one place where the rest of the world hears of it.
"""

import contextlib
import threading
import time

from . import check, plain
from .decide import NoAnswer
from .files import Trouble, read_json, write_json
from .front import SLEPT, ahead

MINUTES, ROUNDS = 60, 100  # the most from one press to the next
DOLLARS, TOKENS = 5.0, 5_000_000  # and the most it may use. A robot that was told no prices counts tokens
WRONG, LAST = 2, 10  # more than so many not right among the last ones
EARNED = 3  # tries in a row that a person marked right, with this job, these cameras and these arms
COOLED, REST = 50, 30 * 60  # motors rest until they are down to this, in degrees Celsius, and for so many seconds at most
FRESH = 1.0  # seconds. An older picture than this may be from before the round
STILL = 1.0  # seconds between two looks: what moved a moment ago lies still by then
KEEP = 60

WHY = {  # why a batch ended, for the person at the robot
    "all done": "Nothing is left.",
    "nothing there": "There was nothing to do. Put the things out, then start again.",
    "held": "The arms stopped and hold still.",
    "stop": "You pressed Stop.",
    "ended": "You ended the last round.",
    "enough": "You asked it to stop after that round.",
    "guard": "The guard was opened.",
    "slept": "The computer slept. Keep its lid open, then go on.",
    "program": "The program ended in the middle of the batch. Look at the last thing it did.",
    "broken": "Something went wrong in this program. Please call Fullshift.",
    "lost": "The robot's AI did not answer. Check the internet connection of this computer, then go on. If that does not help, call Fullshift.",
    "unchecked": "Nobody could check the last round. Look at it yourself, and check the internet connection of this computer. If it happens again, call Fullshift.",
    "silent": "No new picture came from a camera. Look at its plug.",
    "person": "A hand or an arm of a person was in the picture. See that nobody can reach the arms.",
    "view": "The pictures are not clear. It is too dark or too bright, or something covers a camera.",
    "camera": "The camera above was moved.",
    "strange": "Something lies on the table that does not belong there. Take it away.",
    "fell": "Something fell down, or lies where I cannot get it.",
    "twice": "It did not work twice in a row.",
    "trouble": "Something went wrong. Look at it first, then go on.",
    "is it right": "Is this right?",
    "is it over": "It is not clear whether anything is left. Look at the table.",
    "too many": f"More than {WRONG} of the last {LAST} were not right.",
    "hot": "The motors do not cool down. Please call Fullshift.",
    "minutes": f"It has worked for {MINUTES} minutes. Look at everything once, then go on.",
    "rounds": f"It has done {ROUNDS} rounds. Look at everything once, then go on.",
    "money": "It has worked as much as it may without a person. Look at everything once, then go on.",
}
GOOD = ("all done", "nothing there")


# ---------------------------------------------------------------- what follows from a round

def decide(turn, looks, before=(), limit=None, enough=False):
    """What comes next: (what, how the round went, why).

    `turn` is how the round ended: {"end", "done", "left"}, the last two as the AI that worked says it (True, False or None for no word).
        "wrong": whether something went wrong on the way and was dealt with by a rule (`station.rules`). Such a round never counts as right.
        "end": "finished", "short" (it ran out of time, fell silent, or its motors got hot), or one of WHY, which ends the batch at once.
        None before the first round.
    `looks` are what the checker said since then, one or two: {name: True, False or None}, or None when it did not answer.
    `before` is how the rounds since the last press went, `limit` one of WHY when a limit is reached, `enough` when a person asked it to stop.

    "look" once more, "go on" with the next round, "again" the same thing with a fresh start, "ask" the person about this one, or
    "end", all well if `why` is in GOOD. How the round went: "right", "wrong", "unsure", or "nothing" when there was nothing to do.
    """
    look, last = looks[-1] if looks else None, len(looks) > 1
    if turn and turn["end"] not in ("finished", "short"):
        return "end", "wrong" if turn["end"] == "trouble" else "unsure", turn["end"]
    went, bad = _went(turn, looks) if look else "unsure", bool(turn and turn.get("wrong"))
    if bad and went == "right":  # the thing is where it belongs, but not on the straight way
        went = "wrong"

    # Whether the cell is in order comes first: with a hand in the picture nothing else counts.
    if not look:
        return ("end", went, "unchecked") if last else ("look", went, None)
    if look["person"]:
        return "end", went, "person"
    for sign in check.SIGNS:
        if look.get(sign, False) is not False:
            went = "unsure" if sign == "fell" and went == "right" else went  # it did its own thing right, and lost another one
            return ("end", went, sign) if last else ("look", went, None)

    if not turn:  # whoever pressed Start says that there is something to do, and the AI that works sees whether it is so
        return "go on", None, None
    if went == "wrong" and not bad:  # the AI itself says that it did not work
        if turn["left"] is False and look["left"] is False:  # it found nothing to do. Then the round before was the last one, or something is gone
            return ("end", "nothing", "is it over" if before else "nothing there") if last else ("look", went, None)
        if before and before[-1] == "wrong":
            return "end", went, "twice"
        if [*before, went][-LAST:].count("wrong") > WRONG:
            return "end", went, "too many"
        if enough or limit:
            return "end", went, "enough" if enough else limit
        return "again", went, None
    if went == "unsure":
        return ("ask", went, "is it right") if last else ("look", went, None)

    if bad:
        if before and before[-1] == "wrong":
            return "end", went, "twice"
        if [*before, went][-LAST:].count("wrong") > WRONG:
            return "end", went, "too many"

    # Done, or put aside. Another round only if both see something left, and the end only if neither does.
    says = {turn["left"], look["left"]} if turn["left"] is not None else {one and one["left"] for one in looks} if last else {None}
    if last:
        says.add(None if look["over"] is None else not look["over"])
    if says == {False}:
        return "end", went, "all done"
    if says != {True}:
        return ("end", went, "is it over") if last else ("look", went, None)
    if enough or limit:
        return "end", went, "enough" if enough else limit
    return "go on", went, None


def _aside(row):
    """Whether what went wrong lies out of the way now, so that the next rounds can go on beside it. Something strange is for a person."""
    return row["state"] == "settled" and (row["how"] == "set aside" and row["word"] != "Strange" or row["how"] == "left" and row["word"] == "Dropped")


def _went(turn, looks):
    """Right only if the AI that worked and the checker both say so. A second look has to say it both ways round."""
    if not turn or turn["done"] is False:
        return "wrong"
    good = looks[-1]["right"] is True and (len(looks) < 2 or looks[-1]["wrong"] is False)
    return "right" if good and (turn["done"] or len(looks) > 1) else "unsure"


# ---------------------------------------------------------------- the row of rounds

class Ended(Exception):
    """The batch is over: one of WHY, and better words than the usual ones where there are some."""


class Never:
    """For a robot that a person starts for every single try, such as a small arm on a desk with nobody's guard around it."""

    running = enough = rounds = False
    aside = ()

    def missing(self, tries=None):
        return "This robot does one try at a time."

    def halt(self, why):
        pass

    def state(self, tries):
        return None  # then the page does not speak of batches either

    report = lambda self: None

    def start(self, on=False):
        raise Trouble(self.missing())

    answer = start


class Batch:
    """The batch of one robot. `running` is true from the press to the end, also between two rounds."""

    rounds = True

    def __init__(self, robot, warm):
        self.robot, self.home, self.warm = robot, robot.home / "batches", warm
        self.running = self.enough = False
        self.doing = self.broke = self.before = self.after = None
        self.began, self.pressed, self.first, self.newest, self.off = 0.0, 0.0, 0, {}, threading.Event()
        self.home.mkdir(parents=True, exist_ok=True)
        self.row = None
        with contextlib.suppress(OSError, ValueError, IndexError):  # a damaged file is no reason not to start
            row = read_json(sorted(self.home.glob("*.json"))[-1])
            self.row = row if {"id", "at", "words", "seconds", "rounds", "events", "state", "why", "say"} <= set(row or ()) else None
        if self.row and self.row["state"] == "running":
            self._over("program", None)

    # ------------------------------------------------------------ what a person presses

    def start(self, on=False):
        """One press. `on` goes on with the last batch and its count. The person has seen that nobody can reach the arms."""
        robot = self.robot
        robot.awake()
        with robot.lock:
            from . import approved
            approved.permit(robot)
            robot.bell.check()
            if getattr(robot, "desk", None):
                robot.desk.check()  # as before every single try
            on = on and self._may_go_on()
            if robot.phase != "ready" or not robot.pair:
                raise Trouble(robot.trouble or "The arms are not ready.")
            trouble = "First say whether the last one is right." if self.row and self.row["state"] == "asks" else \
                None if on else self.missing()
            if trouble:
                raise Trouble(trouble)
            if robot.interlock() is not True:
                raise Trouble("Shut the guard first.")
            if not on:
                self.row = dict(id=robot._name(), at=time.time(), words=robot._words(), title=robot.job.read()["title"], practice=bool(robot.practice),
                                seconds=0, rounds=[], events=[], aside=[])
                if robot.practice:
                    robot.practice.reset()
            self.row.update(state="running", why=None, say=None, detail=None)
            self.running, self.enough, self.broke, self.off, robot.phase = True, False, None, threading.Event(), "between"
            self.began, self.pressed, self.first, self.doing = time.monotonic(), ahead(), len(self.row["rounds"]), "looks"
            self._save()
        threading.Thread(target=self._watch, args=(self.off,), name="batch-guard", daemon=True).start()
        threading.Thread(target=self._work, name="batch", daemon=True).start()

    def halt(self, why):
        """Somebody ended it, or opened the guard. No round begins after this."""
        with self.robot.lock:
            if self.running and not self.broke:
                self.broke = why
                self.off.set()

    def answer(self, right):
        """What a person says about the round that is not clear. It counts, and one more press goes on."""
        with self.robot.lock:
            if not self.row or self.row["state"] != "asks":
                raise Trouble("There is no question open.")
            one = self.row["rounds"][-1]
            self.robot.judge(one["id"], right)
            one["went"] = "right" if right and not one.get("trouble") else "wrong"
            self.row.update(state="stopped", why="answered", say="Thank you." if right else "Thank you. Put it right, or take it away.")
            self._save()

    def missing(self, tries=None):
        """What a new batch still needs, or None."""
        robot, n = self.robot, self.earned(tries)
        if n is None:
            return "To let it keep going, write down what one round is and when it is over."
        if n < EARNED:
            return f"After {EARNED} tries in a row that you marked right it can keep going by itself. {f'{n} so far' if n else 'None yet'}."
        if not (getattr(robot, "simulation_check", None) if getattr(robot, "practice", None) else None) and not check.current(robot.home):
            return "Fullshift still has to connect the check of its work."

    def earned(self, tries=None):
        """How many tries in a row a person marked right with this job, up to `EARNED`. None for a job that does not go in rounds."""
        robot = self.robot
        try:
            job, words = robot.job.read(), robot._words()
        except (OSError, ValueError):  # there is none yet, or nobody can read it
            return None
        if not job["round"] or not job["over"]:
            return None
        judged = [t["right"] for t in (robot.tries() if tries is None else tries) if t.get("words") == words and "right" in t][-EARNED:]
        return judged[::-1].index(False) if False in judged else len(judged)

    def _may_go_on(self):
        with contextlib.suppress(OSError, ValueError):
            return bool(self.row) and self.row["state"] == "stopped" and self.row["words"] == self.robot._words()
        return False

    # ------------------------------------------------------------ the rounds

    def _watch(self, off):
        """Between two rounds nobody else looks at the guard. Whoever opened it, also for a moment, was at the arms."""
        while not off.wait(0.05):
            if self.robot.interlock() is not True:
                self.halt("guard")

    def _work(self):
        why, say = "broken", None
        try:
            self.checker = check.current(self.robot.home)
            fresh = True
            while True:
                if fresh:  # before the first round, and after a long rest
                    self._judge(None)
                fresh = self._cool()
                if not fresh:
                    self._judge(self._round())
        except Ended as end:
            why, say = end.args
        except Trouble as problem:  # the robot refuses the next round and says why
            why, say = "refused", str(problem)
        except Exception as problem:
            print(f"The batch: {type(problem).__name__}: {problem}", flush=True)
        self._over(why, say)

    def _round(self):
        """One try, from its start until the arms rest again, and how it ended."""
        robot, until = self.robot, time.monotonic() + 5
        while robot.pair.attempt and time.monotonic() < until:  # the last one makes way after two seconds
            time.sleep(0.02)
        saw = robot.health.look()  # before the lock, because Stop never waits for it
        with robot.lock:
            self._go()
            if self.enough or robot.interlock() is not True:
                raise Ended("enough" if self.enough else "guard", None)
            robot.start(dict(batch=self.row["id"], round=len(self.row["rounds"]) + 1), saw)
            self.doing, one = "works", dict(id=robot.now["id"], went=None)
            self.row["rounds"].append(one)
            self._save()
        while robot.now:
            time.sleep(0.01)
        last = robot.last
        one.update(seconds=last["seconds"], usd=last["usd"], tokens=sum(last.get("tokens") or ()))
        wrong = [row for row in last.get("troubles") or () if row["how"] not in ("noted", "not so")]
        end = "held" if robot.phase == "held" else self.broke or {"finished": "finished", "failed": "lost"}.get(last["ended"], "short")
        aside = [row for row in wrong if _aside(row)]
        self.row["aside"] = [*self.aside, *(dict(id=row["id"], word=row["word"], note=row.get("note") or "something", at=row.get("at"), **{"try": one["id"]}) for row in aside)]
        one.update({"trouble": [row["word"] for row in wrong]} if wrong else {})
        if end not in ("held", "lost") and not self.broke and any(row["state"] == "person" or row["how"] in ("left", "set aside") for row in wrong if row not in aside):
            end = "trouble"
        if end == "lost":
            self.row["detail"] = last.get("why")
        return dict(end=end, done=last["done"], left=last.get("left"), wrong=bool(wrong))

    def _judge(self, turn):
        """Let the checker look, twice at most, and do what `decide` says. It comes back when there is to be a round."""
        one, looks = self.row["rounds"][-1] if turn else {}, []
        went = [row["went"] for row in self.row["rounds"][self.first :]][: -1 if turn else None]
        self.doing = "looks"
        what, how, why = decide(turn, [], went)
        while what == "look":
            self._go()
            says = self._look(one, turn and self.before, looks)
            what, how, why = decide(turn, [*(found["says"] for found in looks[:-1]), says], went, self._limit(), self.enough)
        self.before, one["went"] = self.after, how  # not before: the page would count it while it is still looked at
        if turn:
            self._keep(one, looks)
        if what in ("ask", "end"):
            if why == "nothing there" and self.first:
                why = "all done"  # a person looked and pressed go on, and that was the last one
            signs = [why] if why == "person" else [sign for sign in check.SIGNS if why in check.SIGNS and says.get(sign, False) is not False]
            raise Ended(why, self.robot.pair.fault if why == "held" else self._wrong() if why == "trouble" else " ".join(WHY[sign] for sign in signs))  # whoever comes hears of all of it
        self._go()

    def _wrong(self):
        """What the last round left for a person, in plain words."""
        aside = [row["id"] for row in self.aside]  # the page says of these where they lie
        rows = [dict(row, state="settled") for row in self.robot.desk.rows if row["id"] not in aside and row["try"] == self.row["rounds"][-1]["id"] and row["how"] not in ("noted", "not so") and row["word"] not in plain.OWN]
        return " ".join(dict.fromkeys(map(plain.wrong, rows))) + " Take it away or put it right, then go on."

    def _look(self, one, before, looks):
        """One look at the cell: with the cameras that stand still, and the second time with all of them. What the checker says, or None."""
        eyes, again = self.robot.eyes, bool(looks)
        if again:
            self.off.wait(STILL)
        moved = self._moved()
        pictures, (taken, newest) = eyes.look(), eyes.alive()
        if time.monotonic() - taken > FRESH or any(self.newest.get(view) == picture for view, picture in newest.items()):
            raise Ended("silent", None)
        self.newest = newest
        still = self._still()
        self.after, shown = pictures[still[0]], pictures if again else {view: pictures[view] for view in still}
        try:
            during = self.robot.sight.get(still[0]) if before else None  # the folded arms hide a part of the table, and a stretched one another part
            inspect = getattr(self.robot, "simulation_check", check.look) if self.robot.practice else check.look
            found = inspect(self.checker, dict(self.robot.job.read(), aside=[row["note"] for row in self.aside]), shown, before or None, again, during)
        except NoAnswer as problem:
            print(f"The checker: {problem} {problem.words}", flush=True)
            found, self.row["detail"] = dict(says=None, usd=None), str(problem)
        if moved and found["says"]:
            found["says"]["camera"] = False  # it was, and the robot knows
        looks.append(found)
        if one.get("id"):
            with contextlib.suppress(OSError):  # a full disk is no reason to stop
                for view, picture in shown.items():
                    (self.robot.home / "tries" / one["id"] / f"{900 + len(looks)}-{view}.jpg").write_bytes(picture)
        return found["says"]

    def _still(self):
        """The cameras that do not move with a hand. The first of them is the one whose pictures are compared."""
        eyes = self.robot.eyes
        return [view for view in eyes.views if not eyes.cameras[view].get("on")] or list(eyes.views)

    def _moved(self):
        """Whether a camera or the table is no longer where it was. Then the robot measures itself again, and only if it cannot the batch ends."""
        trouble = getattr(self.robot.eyes, "moved", lambda: None)()
        if trouble and hasattr(self.robot, "measure_again"):
            self.doing, trouble = "measures", self.robot.measure_again()  # None when it knows its table again
            self.doing = "looks"
            if not trouble:
                return True
        if trouble:
            raise Ended("camera", trouble)
        return False

    def _cool(self):
        """Warm motors rest first. Whether they had to: the table may look different by then."""
        if self.robot._heat() <= self.warm:
            return False
        self.doing, begun = "rests", time.monotonic()
        self._tell(self._event("rests", "The motors are warm. They rest a while, then it goes on by itself."))
        while self.robot._heat() > COOLED:
            self._go()
            if time.monotonic() - begun > REST:
                raise Ended("hot", None)
            self.off.wait(STILL)
        return True

    def _go(self):
        if ahead() - self.pressed > SLEPT:  # nobody may be there any more
            self.halt("slept")
        if self.broke:
            raise Ended(self.broke, None)

    def _limit(self):
        rounds = self.row["rounds"][self.first :]
        spent, used = (sum(row.get(key) or 0 for row in rounds) for key in ("usd", "tokens"))
        return ("minutes" if time.monotonic() - self.began > MINUTES * 60 else "rounds" if len(rounds) >= ROUNDS
                else "money" if spent > DOLLARS or used > TOKENS else None)

    # ------------------------------------------------------------ what is kept, shown and told

    def _over(self, why, say):
        robot = self.robot
        with robot.lock:
            for one in self.row["rounds"]:
                one["went"] = one["went"] or "unsure"
            if self.running:
                self.row["seconds"] += round(time.monotonic() - self.began)
            self.row.update(state="asks" if why == "is it right" else "over" if why in GOOD else "stopped", why=why, say=say or WHY[why])
            event = self._event(self.row["state"], self.row["say"])
            self.off.set()
            if robot.phase == "between":
                robot.phase = "ready"
            self.running, self.doing = False, None
        self._tell(event)

    @property
    def aside(self):
        """What the rounds of this batch put out of the way, because something had gone wrong with it: [{"id", "word", "note", "at", "try"}]."""
        return (self.row or {}).get("aside") or []

    def _event(self, what, say):
        event = dict(kind="batch", id=self.row["id"], at=time.time(), what=what, why=self.row["why"], say=say, **self.count())
        self.row["events"].append(event)
        self._save()
        return event

    def _tell(self, event):
        try:
            self.tell(event)
        except Exception as problem:  # the arms never depend on who hears of it
            print(f"Nobody was told ({type(problem).__name__}).", flush=True)

    def tell(self, event):
        """The one place for whoever rings a phone. `what` is "over" (all well), "stopped" or "asks" (a person has to come), or "rests"."""
        print(f"The batch: {event['say']} {event['right']} right, {event['wrong']} not right, {event['unsure']} not sure.", flush=True)

    def _keep(self, one, looks):
        """What the checker said belongs to the try as well."""
        path, spent = self.robot.home / "tries" / one["id"] / "try.json", [found["usd"] for found in looks]
        one["usd"] = None if one["usd"] is None or None in spent else one["usd"] + sum(spent)
        with contextlib.suppress(OSError, ValueError):
            write_json(path, dict(read_json(path) or {}, went=one["went"], checks=looks), private=True)
        self._save()

    def _save(self):
        try:
            write_json(self.home / f"{self.row['id']}.json", self.row, private=True)
            for old in sorted(self.home.glob("*.json"))[:-KEEP]:
                old.unlink()
        except (OSError, ValueError) as problem:
            print(f"This batch could not be saved ({type(problem).__name__}).", flush=True)

    def count(self):
        went = [one["went"] for one in self.row["rounds"]] if self.row else []
        return {how: went.count(how) for how in ("right", "wrong", "unsure")}

    def _spent(self):
        return self.row["seconds"] + (time.monotonic() - self.began if self.running else 0)

    def state(self, tries):
        """What the page shows. It holds no price and no name of an AI."""
        row = self.row or {}
        asks, last = row.get("state") == "asks", (row.get("rounds") or [None])[-1]
        shots = [f"902-{view}.jpg" for view in self._still()] if asks else ()
        return dict(id=row.get("id"), running=self.running, doing=self.doing, ending=bool(self.broke or self.enough) and self.running, state=row.get("state"), why=row.get("why"),
                    say=" ".join(filter(None, (row.get("say"), plain.aside(self.aside)))) or None, round=len(row.get("rounds") or ()), minutes=round(self._spent() / 60) if row else 0, **self.count(),
                    asks=dict(id=last["id"], pictures=[shot for shot in shots if (self.robot.home / "tries" / last["id"] / shot).is_file()]) if asks else None,
                    missing=None if self.running else self.missing(tries), earned=None if self.running else self.earned(tries), of=EARNED, checked=bool(check.current(self.robot.home) or getattr(self.robot,"simulation_check",None)), on=not self.running and self._may_go_on())

    def report(self):
        """The last batch, for Fullshift's Office. `detail` is what an AI's computer said when it did not work: for Fullshift only, never for the page."""
        row = self.row
        return row and dict({key: row[key] for key in ("id", "at", "state", "why", "say")}, detail=(row.get("detail") or "")[:200] or None, rounds=len(row["rounds"]), seconds=round(self._spent()), **self.count())
