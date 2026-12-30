"""The robot's own page: say what the job is, watch an AI try it, and put it right in words.

    python -m station.robot --practice                                two simulated arms
    python -m station.robot --practice --arms ur5e --cameras side     other ones, with other cameras (`station.arms`)
    python -m station.robot FOLDER                                    the real arms that FOLDER/cell.json describes

This is the one program that holds both arms. Its page opens in a browser on this computer and nowhere else.
Which AI thinks for the arms is chosen by Fullshift and not here
(`station.brains`). Each try is one job, started by a person who is there. It is for the first tries. Paid and
unattended work goes through Station's approved setup, which this page neither gives nor needs.
"""

import argparse
import calendar
import contextlib
import hashlib
import json
import os
import random
import re
import secrets
import shutil
import signal
import socket
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from types import SimpleNamespace

from . import agent, along, approved, batch, brains, check, decide, front, health, join, knowing, names, plain, rules, setups, workplaces
from .arms import ARMS, LAYOUTS, YAM
from .bell import NAME, Bell, Nobody
from .files import Trouble, add_line, hold, read_json, read_lines, write_json
from .jobfile import MOST, JobFile
from .pair import LEASE, Held, Moved, Pair

WEB = Path(__file__).resolve().parent.parent / "web"
SECONDS, QUIET = 600, 40  # the longest try, and how long an AI may think while the arms stand stretched out
KEEP = 60  # tries with their pictures
LATE = 4  # seconds without a new picture from a camera, after which the page asks for its plug
CHECKER = ".checker.json"  # the AI that only decides, as Fullshift chose it and `decide.make` takes it. Only its owner can read this file
NO_ROOM = "The disk of this computer is full, so a try could not be saved. Call Fullshift."
FULL = 200_000_000  # bytes that a try needs to be saved, with room to spare
UNREADABLE = "The file job.md cannot be read. Open a job file, or write the job again."
COOL = 60  # degrees Celsius to be under before the next try
UPLOAD = 30_000_000
OFFICE = 20  # seconds between two check-ins
SOON = 3  # and between two looks whether the customer has approved a job
SHOWN = ("id", "at", "seconds", "done", "note", "saw", "right", "lesson", "truth", "batch", "went", "look", "but")  # of a try, to the site


class Robot:
    """Two arms, their cameras, the job and its tries."""

    health = refused = None  # an arm on a desk (`station.desk`) has no such check. `refused` is why the last Start was, for the Office
    taken = ()
    bell, hide = Nobody(), staticmethod(lambda thing: thing)  # `station.desk` keeps these
    batch, knowing = batch.Never(), SimpleNamespace(now=None, last=None, failed=False)  # and what a robot has that makes none of its own
    along, noting = None, threading.Lock()  # who watches along during a try
    desk = None  # the rules for when something goes wrong (`station.rules`). An arm on somebody's own desk has none
    places = ()  # where a camera is of which nobody knows yet which one it is
    join = None  # how this computer gets connected to Fullshift. An arm on somebody's own desk has nothing of it

    around = None  # what the robot itself finds out about the place in front of it (`station.around`)

    def __init__(self, folder, arms, eyes, apart, reach, interlock, *, right, brain=None, cell=None, table=0.0, practice=None, around=None):
        self.home, self.arms, self.eyes, self.apart, self.reach = Path(folder), arms, eyes, apart, reach
        self.interlock, self.right, self.table, self.practice, self.cell = interlock, right, table, practice, cell
        self.fixed, self.wiring, self.around = brain, threading.Lock(), around
        if not brain and not practice:
            self.join = join.of_robot(folder)
        self.job, self.lock = approved.opened(self.home), threading.RLock()
        self.now, self.desk = None, rules.Desk(self)
        self.limits = [tuple(map(float, x)) for side in reach.range for x in [*side, (0, 1.0001)]]
        self.sight = {}
        self.pair = self.hands = self.last = self.trouble = self.price = self.still = None
        self.phase, self.stopped, self.through, self.over, self.events = "ready", *(threading.Event() for _ in range(3)), []
        self.front = front.Front(self)
        self.knowing = knowing.Knowing(self)
        self.batch = batch.Batch(self, COOL)
        self.ready()
        self.bell = Bell(self)
        self.batch.tell, self.desk.news = self.bell.batch, self.bell.news  # what goes wrong is told at once
        self.health = health.Health(self)

    # ------------------------------------------------------------ the arms

    def _gone(self):
        """The arms that nobody controls any more, such as both of them once an open guard has cut their power."""
        return [k for k, arm in enumerate(self.arms) if self.cell and getattr(arm, "gone", lambda: False)()]

    def fallen(self):
        """Whether no arm has power any more. They have dropped already then, and only somebody's hands can fold them."""
        return bool(self.cell) and len(self._gone()) >= self.cell["arms"]

    def _lost(self):
        """What the page says about such arms, or an empty text."""
        names = " and ".join(f"the {agent.SIDES[k]} arm" for k in self._gone())
        words = names and names[0].upper() + names[1:] + (" have" if " and " in names else " has") + " no power, no connection or a failed motor."
        if words and " and " not in names and self.phase == "held" and self.cell["arms"] == 2:
            words += " The other arm still holds, and falls when the guard opens. Stay clear of both until they lie still."
        return words + " Shut the guard. That comes back when you start." if words and self.phase == "ready" else words

    def _reconnect(self):
        """Take such arms back. Each hand closes and opens once then, so the guard has to be shut. It takes some seconds,
        and the page goes on meanwhile."""
        if not self.wiring.acquire(blocking=False):
            raise Trouble("The arms are being connected again. Wait ten seconds.")
        try:
            for k in self._gone():
                if self.interlock() is not True:
                    raise Trouble("Shut the guard first. The hands close and open once when the arms get their power back.")
                with contextlib.suppress(Exception):
                    self.arms[k].close()
                try:
                    self.arms[k] = setups.open_arm(self.cell, k)
                except ValueError as problem:
                    raise Trouble(str(problem)) from None
                except Exception as problem:  # whatever the maker's software raises
                    print(f"The {agent.SIDES[k]} arm: {problem}", flush=True)
                    raise Trouble(f"The {agent.SIDES[k]} arm does not answer. Look at its power and its cable, then try again.") from None
        finally:
            self.wiring.release()

    def ready(self):
        """Take the arms over from the hands of a person, or for the first time. They must be in the start pose."""
        if self.phase in ("ready", "hands"):
            self._reconnect()
        with self.lock:
            if self.phase not in ("ready", "hands"):
                raise Trouble("The arms are still busy.")
            if self.pair:
                self.pair.close()
            self.pair, self.trouble, arm = None, None, self.reach.arm
            try:
                self.pair = Pair(*self.arms, cameras=self.eyes.alive, interlock=self.interlock, apart=self.apart, home=arm.start, wrist=arm.hang,
                                 limits=self.limits, step=([arm.step] * arm.row.joints + [0.15]) * 2, max_age=0.8).run()
                self.phase = "ready"
            except ValueError as problem:
                self.phase, self.trouble = "hands", str(problem)

    def _renew(self, attempt):
        """Keep the permit alive while there is a job, also on the way back after somebody ended it."""
        stopped, through = self.stopped, self.through
        while not through.wait(0.4):
            try:
                approved.permit(self, continuing=True)
            except (Trouble, KeyError, OSError, TypeError, ValueError):
                self.pair.stop(attempt)
                return stopped.set()
            if not self.pair.protected():
                self.pair.stop(attempt)  # an arm or the guard no longer answers as it should
            if not self.pair.renew(attempt, LEASE):
                return stopped.set()  # the arms are on hold, so there is nothing left to think about

    def awake(self):
        """Once somebody presses Start, and nothing is missing any more: take arms back that had lost their power, and forget a hold
        in the start pose, as from a guard that was opened right after a try."""
        if self.places:
            raise Trouble("Say first where each camera is.")
        if self.cell and self._unmeasured():
            raise Trouble("First check the sizes of this robot with a ruler.")
        if self.phase == "ready" and (self._gone() or self.pair and self.pair.fault):
            pressed = time.time()  # it goes on while the computer sleeps
            self.ready()
            if time.time() - pressed > 20:  # the page has given up by then, and so has whoever pressed it
                raise Trouble("The arms are connected again. Look at them, then press Start again.")

    def start(self, turn=None, saw=None):
        """One try. A person has seen that the guard is shut and the things lie ready. `turn` says which round of which batch it is, and
        `saw` what the look at the cameras found, if somebody has done that already."""
        try:
            self._start(turn, saw)
            self.refused = None
        except Trouble as why:
            self.refused = str(why)
            raise

    def _may(self, turn):
        """The AI and the job for a try that starts now, or why it may not."""
        self.bell.check()
        try:
            job = self.job.read()
        except (OSError, ValueError):
            raise Trouble(UNREADABLE) from None
        if self.phase != ("between" if turn else "ready") or not self.pair:
            raise Trouble(self.trouble or "The arms are not ready.")
        if not job["do"]:
            raise Trouble("Write down first what it should do.")
        self.desk.check()
        brain = self.fixed or brains.current(self.home)
        if not brain:
            raise Trouble("Fullshift has not connected an AI to this robot yet.")
        approved.permit(self,brain,continuing=bool(turn))
        if self.practice and isinstance(brain, (brains.Movement, brains.Boss)):
            raise Trouble("This kind of AI has only learned from real pictures. Try it on real arms.")
        if self._heat() > COOL:
            raise Trouble(f"The motors are still warm: {self._heat():.0f} degrees. Give them a few minutes.")
        if self.health.before_start():
            raise Trouble(self.health.before_start())
        if shutil.disk_usage(self.home).free < FULL:
            raise Trouble(NO_ROOM)
        self.trouble = None
        return brain, job

    def _start(self, turn, saw=None):
        self.awake()
        moved = None
        if saw is None:
            with self.lock:
                self._may(turn)
                if self.phase == "ready" and self.knowing.wanted():  # it looks around first, and then this starts by itself
                    return self.knowing.begin(self.start)
                self.stopped = threading.Event()
            try:
                saw = self.health.look()  # without the lock: this can take some seconds, and Stop never waits
            except Trouble as problem:
                moved = problem
            self.awake()  # somebody may have pressed something else meanwhile
        with self.lock:
            if not turn and self.stopped.is_set():  # the page says that nothing had moved yet
                self.front.unmoved = True
                return
            brain, job = self._may(turn)
            if moved:
                known = self.phase == "ready" and self.health.shifted and self.cell and self.cell.get("known")
                if not known or known.get("by") == "person" or time.time() - known["at"] < 600:  # what it has just found out itself is no better the next time
                    raise moved
                return self.knowing.begin(self.start)  # it can find that place by itself
            if self.practice and not turn:
                self.practice.reset()
                time.sleep(0.1)
            name, watcher = self._name(), self._watcher()
            try:
                (self.home / "tries" / name).mkdir(parents=True)
            except OSError:
                raise Trouble(NO_ROOM) from None
            self.stopped, self.through = threading.Event(), threading.Event()
            assignment = approved.permit(self,brain,continuing=bool(turn))
            if not self.pair.start("job", name, LEASE):
                why = self.pair.fault or self.pair.reason or "The arms did not start."
                if self.pair.fault:
                    self.ready()  # nothing has moved, so this hold needs nobody's hands
                raise Trouble(why)
            self.phase, self.events, self.sight, self.price = "running", [], {}, brains.price(self.home)
            own = [getattr(one, key, None) for one in (brain, getattr(brain, "chat", None)) for key in ("name", "model")]  # a robot model with a boss has two
            self.hide = names.hider([name for name in own if isinstance(name, str)], json.dumps(job, ensure_ascii=False))
            self.now = dict(id=name, at=time.time(), words=self._words(), ai=brain.name, practice=bool(self.practice),
                            arms=self.reach.arm.name, cameras=list(self.eyes.views), **({"assignment":assignment} if assignment else {}), **(turn or {}))
            threading.Thread(target=self._renew, args=(name,), daemon=True).start()
            threading.Thread(target=self._try, args=(name, brain, job, watcher, saw), name="try", daemon=True).start()

    def _name(self):
        """By the clock, and never before the last one, also when the clock was set back."""
        last = max((f.name for f in (self.home / "tries").glob("*") if NAME.fullmatch(f.name)), default="")
        now = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
        if now <= last[:15]:
            now = time.strftime("%Y%m%d-%H%M%S", time.gmtime(calendar.timegm(time.strptime(last[:15], "%Y%m%d-%H%M%S")) + 1))
        return f"{now}-{secrets.token_hex(2)}"

    def _words(self):
        """What this try was told, and with what. Another job, lesson, photo, arm or camera is another start of the count."""
        parts = [self.job.path.read_bytes()] + [self.job.photo(name).read_bytes() for name in self.job.photos()]
        parts += [self.desk.house.path.read_bytes()] if self.desk and self.desk.house.path.is_file() else []
        if self.reach.arm is not YAM or self.eyes.words != LAYOUTS["wrists"]["words"]:
            parts.append(f"{self.reach.arm.name}: {self.eyes.words}".encode())
        if approved.required(self):
            parts.append(json.dumps(approved.required(self)).encode())
        return hashlib.sha256(b"\0".join(hashlib.sha256(part).digest() for part in parts)).hexdigest()[:12]

    def _watch(self, ai, job, folder, hold, end, **more):
        """Somebody watches along from now on, if Fullshift has chosen an AI for it. The robot works just the same without."""
        self.along = None
        try:
            if ai:
                self.along = self.hands.along = along.Along(ai, job, self.eyes, self.hands, folder, hold=hold, end=end, note=self._note, **more).start()
        except Exception as problem:  # no job depends on this
            print(f"Nobody can watch along ({type(problem).__name__}).", flush=True)
        return self.along

    def _watcher(self):
        """The AI that watches along, or None."""
        try:
            row = read_json(self.home / CHECKER)
            if row:
                along.load()
            return decide.make(row, along.WAIT) if row else None
        except (OSError, ValueError, ImportError) as problem:
            print(f"Nobody can watch along ({type(problem).__name__}).", flush=True)

    def _seen(self, name):
        """Who watches along saw a hand: the same hold as by the button."""
        with self.lock:
            if self.now and self.now["id"] == name:
                self.stop(hand=True)

    def _try(self, name, brain, job, watcher, saw=()):
        begun, result, watched, folder = time.monotonic(), None, None, self.home / "tries" / name
        self.health.begin()
        try:
            self.hands = agent.Hands(self.pair, self.reach, self.eyes, name, self.job, table=self.table, note=self._note, person=True,
                                     watch=self.desk.begin(name, brain), around=self.around)
            full = [side for k, side in enumerate(self.hands.sides) if self.hands._holds(k)]
            for words in [*saw, *(f"The {side} hand still holds something from before." for side in full)]:
                self.hands.saw.append(words)
                if not isinstance(brain, brains.Movement):  # such a model hears nothing, and any word ends its try
                    self.hands.said.put("(not from a person) " + words)
            threading.Thread(target=self._rest, args=(self.hands,), daemon=True).start()
            watched = self._watch(watcher, job, folder, lambda why: self._seen(name), lambda why: self.end(), inside=True,
                                  **(dict(patience=0) if isinstance(brain, brains.Movement) else {}))
            if self.around:  # what stands here comes first, and then whether anything was moved since
                with self.hands.lock:
                    self.around.know(self.hands, brain, self.job.words(), lambda words: self._note(kind="says", text=words), self.stopped)
            result = agent.work(self.hands, brain, right=self.right, simulated=bool(self.practice),
                                stopped=self.stopped, seconds=SECONDS)
        except Moved as problem:  # nothing is wrong with the arms, and they are at rest
            with contextlib.suppress(Held):
                self.pair.done(name)
            result = dict(done=False, note=str(problem), ended="failed", why=str(problem))
            if self.cell:  # it also measures anew where its cameras are, before the next job
                self.cell["known"] = None
                self._keep({"known": None})
        except Exception as problem:  # the arms must not be left to themselves, whatever went wrong here
            self.pair.stop(name, "program")
            result = dict(done=False, note="Something went wrong in this program.", ended="failed", why=f"{type(problem).__name__}: {problem}"[:300])
        if watched:
            watched.close()
        with self.lock:
            if not self.pair.fault and not self.pair.finished:  # still out there, and nobody is left to bring them back
                self.pair.stop(name, "not-home")
            result["note"] = self.hide(result.get("note"))
            seconds = round(time.monotonic() - begun)
            usd = brains.cost(self.price, result, seconds)
            if watched and usd is not None:
                usd = round(usd + watched.usd, 5)
            if watched and watched.ended and result["ended"] == "stopped" and not self.pair.fault:
                self.trouble = result["note"] = watched.ended
            row = dict(self.now, seconds=seconds, fault=self.pair.fault, usd=usd, watch=watched and watched.summary(), **result,
                       **self.desk.over(name, result, None if self.batch.running else brain))  # in a batch the checker looks at every round already
            row.update(plain.gave_up(row, self.events))
            if self.practice:
                row["truth"] = self.practice.judge()
            self.last = row
            with contextlib.suppress(Exception):
                (self.home / "tries" / name / "after.jpg").write_bytes(self.eyes.look()["above"])
            try:
                write_json(self.home / "tries" / name / "try.json", row, private=True)
            except (OSError, ValueError) as problem:  # what happens to the arms does not depend on a disk
                self.trouble = "The last try could not be saved. The disk of this computer may be full. Call Fullshift."
                print(f"This try could not be saved ({type(problem).__name__}).", flush=True)
            self.health.end(row, self.events)
            self.now = self.hands = None
            self.phase = "held" if self.pair.fault else "between" if self.batch.running else "ready"
            if not self.pair.fault:
                self.pair.report()
                threading.Thread(target=self._settle, args=(self.through,), daemon=True).start()
            self._tidy()
            self.bell.tried(name, dict(result, why=self.hide(result.get("why"))))

    def _settle(self, through):
        """A finished job makes way for the next one after two seconds. `through` ends its own permit, and never that of the next one."""
        for _ in range(80):
            if through.wait(.1):
                return
            with self.lock, contextlib.suppress(Exception):
                if self.through is not through:
                    break
                if self.phase in ("ready", "between") and not self.pair.report()["attempt"]:
                    break
        through.set()

    def _rest(self, hands):
        """Arms that stand stretched out heat up. While an AI takes long to think they go back to their start pose."""
        while not hands.closed and not self.pair.fault:
            time.sleep(1)
            if self._heat() >= agent.HOT and not self.stopped.is_set():
                self.stopped.set()  # it was asked to finish, and has not
                hands.saw.append("A motor got too hot, so this try was ended. Let the arms rest until Start works again. If it comes back, call Fullshift.")
                hands.tell("The motors are too hot. This try is over.")
            if time.monotonic() - hands.last > QUIET and hands.lock.acquire(blocking=False):
                try:
                    if not hands.closed and not hands.result and time.monotonic() - hands.last > QUIET and not self.pair.resting():
                        hands.home()
                        hands.said.put("(not from a person) The arms went back to their start pose while you were thinking.")
                    hands.last = time.monotonic()
                except (Held, ValueError):
                    hands.last = time.monotonic()
                finally:
                    hands.lock.release()

    def _heat(self):
        hottest = 0
        for arm in self.arms:
            with contextlib.suppress(Exception):  # one that does not answer must not hide the other one, or end `_rest`
                hottest = max(hottest, arm.heat() or 0)
        return hottest

    def stop(self, hand=False):
        """Hold both arms where they are, at once."""
        with self.lock:
            self.batch.halt("stop")
            self.stopped.set()
            if self.now or self.phase in ("back", "knowing"):
                if hand:  # who watches along saw one
                    self.pair.stop(self.pair.attempt, "hand")
                else:
                    self.pair.stop(self.pair.attempt, "stopped")
                self.phase = self.phase if self.now or self.knowing.now else "held"

    def end(self):
        """End this try without a hold: the arms go back to their start pose."""
        if not self.now and self.phase != "knowing":
            raise Trouble("No try is running.")
        self.batch.halt("ended")
        self.stopped.set()
        if self.hands:
            self.hands.tell("This try is over.")  # ends a movement at its next piece, and an open question

    def back(self, confirmed):
        """After a hold: the arms go back by themselves, slowly, once somebody has looked from outside the shut guard."""
        with self.lock:
            self.bell.check()
            if self.phase != "held":
                raise Trouble("The arms are not on hold.")
            if self._gone():
                raise Trouble(self._lost() + (" Fold both arms by hand." if self.fallen() else " Call Fullshift."))
            if (getattr(self.pair, "cause", None) or {}).get("how") == "jump":  # that arm is not where it says, so no way can be checked
                raise Trouble(self.pair.fault)
            name = self.pair.again(confirmed=confirmed is True)
            if not name:
                raise Trouble(self.pair.reason)
            self.phase, self.stopped, self.through = "back", threading.Event(), threading.Event()
        threading.Thread(target=self._renew, args=(name,), daemon=True).start()

        def go():
            why = code = None
            try:
                hands = agent.Hands(self.pair, self.reach, self.eyes, name, self.job, table=self.table)
                hands.home(slow=True)
                if not self.pair.done(name):
                    raise ValueError("The arms did not reach their start pose.")
            except (Held, ValueError) as problem:
                why, code = str(problem), "not-home"
            except Exception as problem:  # the arms must not be left to themselves, whatever went wrong here
                print(f"The way back failed ({type(problem).__name__}: {problem}).", flush=True)
                why, code = "Something went wrong in this program. Fold the arms by hand, and call Fullshift.", "program"
            self.returned(name, why, code)
        threading.Thread(target=go, name="back", daemon=True).start()

    def returned(self, name, why=None, code=None):
        """The end of a way back or of the check (`station.health`), or with `code` a hold. Whether it was still theirs to say: somebody may
        have pressed Stop and gone on since, and then neither the arms nor the phase are."""
        with self.lock:
            if self.pair is None or self.pair.attempt != name or self.phase not in ("back", "held"):
                return False
            if code == "program":
                self.pair.stop(name, "program")
            elif code:
                self.pair.stop(name, "not-home")
            self.trouble, self.phase = why, "held" if self.pair.fault else "ready"
            if not self.pair.fault:
                threading.Thread(target=self._settle, args=(self.through,), daemon=True).start()
            return True

    def free(self, confirmed):
        """The other way out, by hand: the arms go loose and somebody folds them back."""
        with self.lock:
            if self.phase != "held":
                raise Trouble("The arms are not on hold.")
            self.pair.free(confirmed=confirmed is True)
            self.phase = "hands"

    # ------------------------------------------------------------ setting it up

    def cameras(self, found):
        """A person has looked at the pictures and said where each camera is: {place: name of its picture}. With None they want
        to say it again, because it was wrong or somebody has changed it."""
        with self.lock:
            if self.phase not in ("ready", "hands") or not self.cell or bool(self.places) is (found is None):
                raise Trouble("This cannot be changed now.")
            if found is None:
                self.places = [view for view, one in self.eyes.cameras.items() if str(one["source"]).startswith(("realsense:", "/dev/"))]
                names = {view: f"unsorted{n}" if view in self.places else view for n, view in enumerate(self.eyes.views, 1)}
                return self._rename({new: {"source": self.eyes.cameras[old]["source"]} if new != old else self.eyes.cameras[old] for old, new in names.items()},
                                    {new: old for old, new in names.items()})
            if not isinstance(found, dict) or set(found) != set(self.places) or len({*map(str, found.values())} & {*self._unsorted()}) != len(found):
                raise Trouble("Say for each place which picture comes from there. No two pictures have the same place.")
            self.sort(found)

    def _unsorted(self):
        return [view for view in self.eyes.views if view not in self.cell["cameras"]]

    def sort(self, found):
        """From now on these cameras have their places, also after the next start. What is left when only one place is, is there."""
        with self.lock:
            left, rest = [one for one in self.places if one not in found], [view for view in self._unsorted() if view not in found.values()]
            if len(left) == len(rest) == 1:
                found, left = {**found, left.pop(): rest.pop()}, []
            if not found:
                return
            for place, view in found.items():  # what was measured was the camera before it
                self.cell["cameras"][place] = {**{key: value for key, value in self.cell["cameras"][place].items() if key in ("on", "words")},
                                               "source": self.eyes.cameras[view]["source"]}
            now = {place: found.get(place, place) for place in self.cell["cameras"] if place not in left}
            self.places, self.cell["known"] = left, None  # it looks around again before the next job
            self._keep({"known": None, "cameras": {place: dict(self.cell["cameras"][place], measured=None, lens=None, inside=None) for place in found}})
            self._rename({**self.cell["cameras"], **self.eyes.cameras, **{place: self.cell["cameras"][place] for place in found}},
                         {**now, **({view: view for view in rest} if left else {})})

    def _rename(self, cameras, now):
        if self.pair:
            self.pair.close()  # it asks these cameras for their pictures all the time
        self.eyes.only(cameras, now)
        self.apart.map, self.around = None, around_of(self.apart, self.eyes)  # only now it is known which camera is on a hand
        self.ready()

    def _unmeasured(self):
        """What somebody still has to hold a ruler to. A robot that looks around finds walls and posts by itself."""
        return {key: words for key, words in setups.unmeasured(self.cell).items() if not (self.around and key in ("room", "blocks"))}

    def size(self, key, value):
        """Somebody measured this at the robot. From now on it counts, and every check and plan uses it."""
        with self.lock:
            if self.phase not in ("ready", "hands") or not self.cell or key not in setups.MEASURE:
                raise Trouble("This cannot be changed now.")
            with contextlib.suppress(TypeError, ValueError):  # `_fit` says what is wrong with such a number
                why = gap_of({**self.cell, key: value}).why((*self.reach.arm.home, 1.0) * 2)
                if why:
                    raise Trouble(f"This cannot be right: with it {why} while the arms lie folded. Measure once more.")
            self._fit({key: value, "measured": sorted({*self.cell["measured"], key})})
            self.ready()  # decides itself whether the arms are: they may be loose, or without power

    def _fit(self, change):
        """Other sizes of this robot, for everything that counts with them."""
        from .yam import Reach

        cell = {**self.cell, **change}
        try:
            gap = gap_of(cell)
        except (TypeError, ValueError) as problem:
            raise Trouble(str(problem) if isinstance(problem, ValueError) else "Write numbers, in metres.") from None
        self.apart, self.reach, self.cell = gap, Reach(gap), cell
        self.right, self.table, self.eyes.reach, self.eyes.table = gap.right, gap.room[2][0], self.reach, gap.room[2][0]
        self.around = around_of(gap, self.eyes)  # the arms or cameras stand elsewhere, so the place has to be learned anew
        self._keep(change)

    def measure_again(self):
        """For a batch, when something was moved. None when the robot knows the place again, or one sentence for the person."""
        return self.knowing.again()

    def take(self, found):
        """What the robot found out about itself and its cameras (`station.knowing`)."""
        change = {key: found[key] for key in ("known", "right_foot", "right_turn") if key in found}
        room = self.cell["room"]
        if found["level"] is not None:
            change["room"] = [*room[:2], [found["level"], room[2][1]]]
        self._fit(change)
        for view, one in found["cameras"].items():
            kept = {**self.eyes.cameras[view], **one}
            self.eyes.cameras[view] = {key: value for key, value in kept.items() if value is not None}
        self._keep({"cameras": found["cameras"]})

    def learn(self, view, marks):
        """Where a camera stands, from points that somebody clicked in it and either in a hand's camera or typed in."""
        with self.lock:
            if self.phase != "ready" or not self.still or not self.cell or not isinstance(marks, list) or not 5 <= len(marks) <= 40:
                raise Trouble("Take new pictures first, and click at least five points.")
            pairs = []
            for one in marks:
                if "by" in one:
                    place = self.eyes.spot(one["by"], *one["there"])
                    if place is None:
                        raise Trouble("The hand's camera cannot tell the distance of one of these points. Take duller ones.")
                else:
                    place = (float(one["place"][0]), float(one["place"][1]), self.table)
                pairs.append((tuple(map(float, one["at"])), place))
            worst = self.eyes.learn(view, pairs)
            self._keep({"cameras": {view: {"measured": self.eyes.cameras[view]["measured"], "lens": None}}})
            if not self.eyes.unmeasured():  # a person did what the robot could not
                self.cell["known"] = {"by": "person", "at": time.time(), "cameras": self.knowing.cameras()}
                self._keep({"known": self.cell["known"]})
                self.knowing.keep()
            self.health.measured(view, self.still[view])
            return worst

    def _keep(self, change):
        path = self.home / "cell.json"
        known = read_json(path) or {}
        for name, one in change.pop("cameras", {}).items():
            known["cameras"] = {**(known.get("cameras") or {}), name: {
                key: value for key, value in {**((known.get("cameras") or {}).get(name) or {}), **one}.items() if value is not None}}
        write_json(path, {**known, **change})

    def look_still(self):
        """Pictures to click in. They stay until new ones are taken."""
        if self.phase != "ready":
            raise Trouble("Wait until the arms rest.")
        self.still = self.eyes.look()

    # ------------------------------------------------------------ what happened

    def _note(self, **event):
        """What the page shows while it works, and what stays on disk."""
        folder, pictures = self.home / "tries" / self.now["id"], event.pop("pictures", None) or {}
        event = event if event.get("kind") == "person" else self.hide(event)
        with self.noting:  # the AI at work, the page and who watches along tell of something at the same time
            n = len(self.events) + 1
            event.update(n=n, at=round(time.time() - self.now["at"], 1))
            if pictures:
                event["seen"], self.sight = sorted(pictures), pictures  # the newest that the AI was shown
            self.events.append(event)
        with contextlib.suppress(OSError, ValueError):  # a full disk is no reason to stop the arms half way
            for view, picture in pictures.items():
                (folder / f"{n:03d}-{view}.jpg").write_bytes(picture)
            add_line(folder / "steps.jsonl", event)

    def tell(self, words):
        hands = self.hands
        if not hands or not str(words).strip():
            raise Trouble("Say something while it works.")
        if re.match(r"\W*(please |bitte )?(stop|halt|stopp|anhalten)\b(?! (at|when|after|before|once|bei|wenn|nach|vor)\b)", str(words), re.I):
            self.stop()  # "stop" is never only a word to the AI. One stop too many costs a press of a button
        hands.watch.heard(words)  # only what a person said is an answer, and not what this program puts in between
        hands.tell(words)
        self._note(kind="person", text=" ".join(str(words).split())[:agent.TEXT])

    def tries(self):
        rows = [read_json(f / "try.json") for f in sorted((self.home / "tries").glob("*")) if NAME.fullmatch(f.name)]
        return [row for row in rows if isinstance(row, dict)]

    def judge(self, name, right, lesson=""):
        """What a person says about a try. Only this counts, and that an AI could not do it (`plain.gave_up`), never that it is done."""
        with self.lock:  # a lesson and a yes can come at the same time, and neither may wipe out the other
            path = self.home / "tries" / str(name) / "try.json"
            row = read_json(path) if NAME.fullmatch(str(name)) else None
            lesson = " ".join(str(lesson or "").split())
            if not isinstance(row, dict) or type(right) is not bool and (right is not None or not lesson):  # a lesson counts also without yes or no
                raise Trouble("That try is not here.")
            if lesson:
                self.job.learn(lesson)
            write_json(path, dict(row, **({} if right is None else {"right": right}), **({"lesson": lesson} if lesson else {})))

    def _tidy(self):
        judged = [row["id"] for row in self.tries() if "right" in row][-batch.EARNED:]  # what a batch is allowed by must not go in a long one
        for folder in sorted(f for f in (self.home / "tries").glob("*") if NAME.fullmatch(f.name))[:-KEEP]:
            if folder.name not in judged and not (folder / rules.KEPT).exists():
                shutil.rmtree(folder, ignore_errors=True)

    def state(self):
        with self.lock:
            tries, wrong = self.tries(), None
            try:
                job, words = self.job.read(), self._words() if self.job.path.is_file() else ""
            except (OSError, ValueError):
                job, words = dict(title="", do="", right="", wrong="", lessons=[], photos=[]), ""
                wrong = UNREADABLE
            try:
                ready = bool(self.fixed or brains.current(self.home))
            except (OSError, ValueError):
                ready = False
            same = [t for t in tries if t.get("words") == words and "right" in t]
            return dict(
                phase=self.phase, practice=bool(self.practice), ready=ready, setup=self._setup(), job=job, approved=self._approved(), events=self.events[-40:], ending=(bool(self.now) or self.phase == "knowing") and self.stopped.is_set(),
                linked=bool(self.fixed or self.practice or brains.linked(self.home)), join=self.join and self.join.look(),
                seconds=round(time.time() - self.now["at"]) if self.now else 0, question=self.hide(self.hands.asked) if self.hands else None, answers=self.hide(self.hands.answers) if self.hands and self.hands.asked else None,
                why=wrong or self._why() or None, tries=[{k: v for k, v in t.items() if k in SHOWN} for t in tries[-20:]],
                count=dict(same=len(same), right=sum(t["right"] for t in same), all=sum("right" in t for t in tries),
                           allright=sum(t.get("right") is True for t in tries)),
                views=list(self.eyes.views), late=getattr(self.eyes, "late", lambda most: [])(LATE), warm=self._heat() or None, around=self.around and self.around.state(), watch=self._line(), simple=self.front.state(tries, job),
                knowing=self.knowing.now, known=self.knowing.last, unseen=bool(self.cell) and self.cell.get("known", True) is None, batch=self.batch.state(tries),
                health=self.health and self.health.state(tries), **self.bell.shown(),
                **(self.desk.shown() if self.desk else {}))

    def _why(self):
        """Why the arms stand still or cannot start, for the person at the robot."""
        held, fault, lost = self.phase == "held" and self.health, self.pair and self.pair.fault, self._lost()
        often, cause = held and health.again(self.health.rows), getattr(self.pair, "cause", None)
        if lost and fault and re.match("The (left|right) arm (does not answer|reports a fault)", fault):
            fault = None  # the same in other words
        return self.trouble or " ".join(filter(None, (
            held and self.health.live(), fault, lost, often and often[0].partition(" It was: ")[0], held and " ".join(map(_what, self.health.moved)),
            held and cause and cause["code"] not in ("guard", "stop-button") and self.interlock() is not True
            and "Beside that, the guard is open or the stop is pressed.")))

    def _line(self):
        """The newest thing that the AI which watches along saw, in plain words, or that nobody does. Behind it the newest that this program
        noticed itself. Only while the robot works."""
        watcher, saw = self.along, getattr(self.hands, "saw", None)
        if not self.now or self.phase != "running":
            return None
        line = watcher.line if watcher else along.NOBODY if self.hands else None
        mine = "I noticed: " + _what(saw[-1]) if saw else None
        return " ".join(filter(None, (mine, line) if line == along.NOBODY else (line, mine))) or None

    def _approved(self):
        with contextlib.suppress(OSError, ValueError, KeyError):  # a damaged file here must not hide the rest of the page
            return approved.shown(self)

    def _setup(self):
        if not self.cell:
            return None
        measure = {"cameras": dict(views=self._unsorted(), places={place: knowing.name(place) for place in self.places})} if self.places else {}
        measure.update({key: dict(words=words, value=self.cell[key]) for key, words in self._unmeasured().items()})
        return dict(title=self.cell["title"], measure=measure,
                    cameras=self.eyes.unmeasured() if self.knowing.failed else [], uncut=self.bell.past.uncut(), tellers=[view for view in self.eyes.views if self.eyes.cameras[view].get("on") and self.eyes.tells(view)])

    def listen(self):
        """Check in with Fullshift's Office from time to time. Nothing that comes back moves an arm."""
        self.bell.listen(OFFICE)
        self.desk.listen(self.over)

        def job():
            """Apart from the check-in: a job comes with photos, and a stop must not wait for them."""
            wait = SOON
            while not self.over.wait(wait):
                wait = SOON
                try:
                    approved.take(self)
                except Exception as problem:
                    wait = OFFICE
                    print(f"The approved job did not come ({type(problem).__name__}).", flush=True)
        threading.Thread(target=job, name="job", daemon=True).start()
        if self.join:
            threading.Thread(target=self.join.listen, args=(self.over,), name="join", daemon=True).start()

    def leave(self):
        """Somebody or the computer wants this program to end, and the arms are still out there."""
        if self.hands:
            self.hands.saw.append("The program was asked to end, as when this computer shuts down or updates.")
        self.stopped.set()

    def safe(self):
        """Whether the program may end without an arm falling."""
        return bool(self.practice) or not self.pair or self.phase == "hands" or not self.now and self.pair.resting()

    def quit(self):
        """The arms fall when this program ends, unless they lie in their start pose. They still hold while the Office hears of it."""
        self.batch.halt("program")
        self.over.set()
        self.stopped.set()
        if self.pair and self.pair.attempt and not self.pair.finished:
            self.pair.stop(self.pair.attempt, "ended")
        self.bell.bye()
        self.through.set()
        if self.health and self.health.sums:
            self.health.sums.join(3)  # what it learned of the last try is still being written down
        for thing in (self.pair, self.desk, self.eyes, *self.arms, *self.taken):
            if hasattr(thing, "close"):
                thing.close()


def _what(words):
    """What was noticed, without what to do about it. That is for arms that rest: nobody is sent to a plug or a lens while they are out there."""
    return words.partition(". ")[0].rstrip(".") + "."


# ---------------------------------------------------------------- the page

FILES = {"": ("robot.html", "text/html; charset=utf-8"), "robot.js": ("robot.js", "text/javascript"),
         "join.js": ("join.js", "text/javascript"), "qrcode.js": ("qrcode.js", "text/javascript"), "rules.js": ("rules.js", "text/javascript"),
         "ui.js": ("ui.js", "text/javascript"), "places.js": ("places.js", "text/javascript"), "desk.js": ("desk.js", "text/javascript"), "simple.js": ("simple.js", "text/javascript"),
         "bell.js": ("bell.js", "text/javascript"), "inside.js": ("inside.js", "text/javascript"),
         "simple.css": ("simple.css", "text/css"), "app.css": ("app.css", "text/css"), "robot.css": ("robot.css", "text/css"),
         "mark.svg": ("mark.svg", "image/svg+xml")}
# A window that went to Fullshift's page by itself comes back by itself. Only this one window kept where it was (`web/home.js`): this
# program tells nobody, because any account on this computer can ask it.
BACK = b'const page = sessionStorage.getItem("page"); if (page) location.replace(page);'
FONT = "/fonts/schibsted-grotesk-latin-wght-normal.woff2"


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        """Python asks the network for this computer's name here, which can take half a minute on a Mac. Nobody needs it."""
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        """A page that was closed in the middle of an answer is no news for the program's window."""
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


class Page:
    """Everything lies under one secret word in the address, and only this computer can ask."""

    join = property(lambda self: getattr(self.robot, "join", None))  # who hears that the browser comes back from Fullshift's page

    def __init__(self, robot, port=0):
        self.robot, self.word, self.once = robot, secrets.token_urlsafe(24), {}
        page = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                self._answer(page.get)

            def do_POST(self):
                self._answer(page.post)

            def _answer(self, act):
                port, size = self.server.server_port, self.headers.get("Content-Length", "0")
                here = self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")
                own = self.headers.get("Origin") in (None, f"http://127.0.0.1:{port}", f"http://localhost:{port}")
                start, _, rest = self.path.partition("?")[0].lstrip("/").partition("/")
                if here and self.command == "GET" and self.path == FONT:  # the style sheet asks for it by this address
                    return self._send(200, "font/woff2", (WEB.parent / "assets" / FONT[7:]).read_bytes())
                if here and self.command == "GET" and start == "joined" and page.join:  # from Fullshift's page, which does not know the word
                    page.join.receive(rest)
                    return self._send(200, "text/html; charset=utf-8", join.BACK + b'<script src="/back.js"></script>')
                if here and self.command == "GET" and self.path == "/back.js":
                    return self._send(200, "text/javascript", BACK)
                if here and self.command == "GET" and start == "open":
                    if page.once.pop(rest, 0) < time.monotonic():
                        return self._send(403, "text/plain", b"This address worked once. Open Fullshift Station again.")
                    self.send_response(303)
                    for name, value in {"Location": page.url, "Content-Length": "0", "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}.items():
                        self.send_header(name, value)
                    return self.end_headers()
                if not here or not own or not secrets.compare_digest(start.encode(), page.word.encode()):
                    return self._send(403, "text/plain", b"Open the address that Station printed.")
                if not size.isdigit() or int(size) > UPLOAD:
                    return self._send(413, "text/plain", b"Too large.")
                try:
                    kind, data = act(rest, self.rfile.read(int(size)))
                    self._send(200, kind, data)
                except (Trouble, ValueError) as problem:
                    self._send(400, "application/json", json.dumps({"trouble": str(problem)}).encode())
                except FileNotFoundError:
                    self._send(404, "text/plain", b"Not here.")
                except Exception as problem:  # a button always gets an answer
                    if plain.full(problem):
                        return self._send(400, "application/json", json.dumps({"trouble": plain.FULL}).encode())
                    print(f"{self.path.rpartition('/')[2]}: {type(problem).__name__}: {problem}", flush=True)
                    falls = getattr(page.robot, "desk", None) and not page.robot.safe()  # an arm on a desk has none
                    self._send(500, "application/json", json.dumps({"trouble": "This program had a trouble of its own. " + (
                        "Leave it open, keep the guard shut and stay clear: the arms fall when it ends. Call Fullshift." if falls else
                        "If it does not help, close me and open me again.")}).encode())

            def _send(self, status, kind, data):
                part = re.fullmatch(r"bytes=(\d{1,12})-(\d{0,12})", self.headers.get("Range") or "") if kind == "video/mp4" else None
                if part and int(part[1]) < len(data):  # Safari shows no film that it cannot ask for in pieces
                    first, last = int(part[1]), min(int(part[2] or len(data)), len(data) - 1)
                    status, whole, data = 206, len(data), data[first : last + 1]
                self.send_response(status)
                if status == 206:
                    self.send_header("Content-Range", f"bytes {first}-{last}/{whole}")
                if kind == "video/mp4":
                    self.send_header("Accept-Ranges", "bytes")
                for name, value in {"Content-Type": kind, "Content-Length": str(len(data)), "Cache-Control": "no-store",
                                    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
                                    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
                                    "img-src 'self' blob:; media-src 'self'; connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'"}.items():
                    self.send_header(name, value)
                if status in (403, 413):
                    self.close_connection = True
                    self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_):
                pass

        self.server = Server(("127.0.0.1", port), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/{self.word}/"

    def way_in(self):
        """An address for the browser that works once and within five minutes, and leads to the page. A browser is started with its address
        in the command line, which every account on this computer can read. So the lasting one never stands there."""
        word, now = secrets.token_urlsafe(24), time.monotonic()
        for old in [one for one, until in list(self.once.items()) if until < now]:
            self.once.pop(old, None)
        self.once[word] = now + 300
        return f"http://127.0.0.1:{self.server.server_port}/open/{word}"

    def get(self, path, _):
        robot = self.robot
        if path in FILES:
            name, kind = FILES[path]
            return kind, (WEB / name).read_bytes()
        if path in ("state", "hidden"):  # a page that is covered by another window says so
            robot.away = path == "hidden"
            return "application/json", json.dumps(robot.state()).encode()
        drawn = re.fullmatch(r"arm/([a-z0-9-]+\.svg)", path)
        if drawn and getattr(robot, "pictures", None):  # how this kind of arm is held, switched off and plugged in
            return "image/svg+xml", (robot.pictures / drawn[1]).read_bytes()
        if path == "job.zip":
            return "application/zip", robot.job.pack()
        if path == "log.zip" and robot.desk:
            return "application/zip", robot.desk.pack()
        if re.fullmatch(r"log/\d{5,9}-[A-Za-z0-9_-]+\.jpg", path) and robot.desk:
            return "image/jpeg", robot.desk.picture(path[4:])
        kind, _, name = path.partition("/")
        if kind == "view" and name in robot.eyes.views:
            return "image/jpeg", robot.eyes.peek(name)
        if kind == "place" and robot.around and name.isdigit() and int(name) < len(robot.around.shown):
            return "image/jpeg", robot.around.picture(int(name))
        if kind == "still" and robot.still and name in robot.still:
            return "image/jpeg", robot.still[name]
        if kind == "photo":
            return "image/jpeg", robot.job.photo(name).read_bytes()
        shot = re.fullmatch(r"shot/(\d{1,2})/([a-z][a-z0-9]{0,15})", path)
        if shot and int(shot[1]) < len(getattr(robot, "shots", ())) and shot[2] in robot.shots[int(shot[1])][1]:
            return "image/jpeg", robot.shots[int(shot[1])][1][shot[2]]
        found = re.fullmatch(r"try/(\d{8}-\d{6}-[0-9a-f]{4})/(\d{3}-[a-z0-9]+\.jpg|after\.jpg|(?:before|after)-[a-z0-9]+\.jpg|film\.mp4|steps)", path)
        if found:
            folder = robot.home / "tries" / found[1]
            if found[2] == "steps":
                return "application/json", json.dumps(read_lines(folder / "steps.jsonl")).encode()
            return "video/mp4" if found[2] == "film.mp4" else "image/jpeg", (folder / found[2]).read_bytes()
        raise FileNotFoundError

    def post(self, path, data):
        robot, job = self.robot, self.robot.job
        if path == "join":
            robot.join.press(json.loads(data).get("do"))
            return "application/json", json.dumps(robot.state()).encode()
        seen = getattr(getattr(robot, "desk", None), "pressed", lambda: None)  # whoever goes on has read what the page said of the last try
        busy = robot.phase in ("running", "back", "knowing", "between") or robot.front.now
        if path in ("job", "job/approved", "photo/right", "photo/wrong", "photo/remove", "snap/right", "snap/wrong", "job.zip") and busy:
            raise Trouble("Wait until it has finished.")
        if path.startswith("photo/") and path != "photo/remove":
            job.add_photo(path[6:], data)
        elif path == "job.zip":
            job.unpack(data)
        elif path.startswith(("rules/", "trouble/")) and robot.desk:
            more = robot.desk.post(path, data)
            return "application/json", json.dumps(dict(robot.state(), **more)).encode()
        else:
            body = json.loads(data or b"{}")
            if not isinstance(body, dict):
                raise Trouble("Expected one JSON object.")
            if path == "job":
                job.write(**{key: body[key] for key in (*MOST, "lessons") if key in body})
            elif path == "job/approved":
                approved.choose(robot, body.get("use") is True)
            elif path == "photo/remove":
                job.photo(str(body.get("name"))).unlink()
            elif path in ("snap/right", "snap/wrong"):
                job.add_photo(path[5:], robot.eyes.peek("above" if "above" in robot.eyes.views else robot.eyes.views[0]))
            elif path == "place" and robot.around:
                robot.around.rename(str(body.get("name")), str(body.get("new") or ""))
            elif path == "still":
                robot.look_still()
            elif path == "size":
                robot.size(body.get("key"), body.get("value"))
            elif path == "learn":
                try:
                    worst = robot.learn(body.get("view"), body.get("marks"))
                except (KeyError, TypeError, IndexError):
                    raise Trouble("Click each point in both pictures, or type where it is.") from None
                return "application/json", json.dumps(dict(robot.state(), worst=round(worst * 1000))).encode()
            elif path == "inside":
                robot.bell.past.cut(body.get("view"), body.get("corners"))
            elif path == "judge":
                seen()
                robot.judge(body.get("id"), body.get("right"), body.get("lesson"))
            elif path == "tell":
                robot.tell(body.get("words", ""))
            elif path in ("cameras", "show", "choose") and hasattr(robot, path):  # an arm on a desk (`station.desk`)
                getattr(robot, path)(body.get("given"))
            elif path == "state":  # a page says goodbye. One that was covered must not count as covered any longer
                robot.away = False
            elif path == "alarm":
                robot.bell.press(body.get("kind"))
            elif path == "calm":
                robot.bell.calm(body.get("name"), body.get("over"))
            elif path == "first" and hasattr(robot, "look_around"):  # the first press of all: an arm that finds out by itself where it stands
                robot.look_around(body.get("clear") is True)
            elif path == "first" and (robot.state().get("desk") or {}).get("first") == "empty":  # or its own Start does that while nothing is known
                if body.get("clear") is not True:
                    raise Trouble(front.LOOK)
                robot.start()
            elif path in ("back", "free"):
                getattr(robot, path)(body.get("confirmed"))
            elif path == "start":
                seen()
                robot.front.start(body.get("do"), body.get("clear") is True, body.get("differently") is True)
            elif path in ("stop", "end", "ready"):
                getattr(robot, path)()
            elif path in ("check", "usual") and robot.health:
                getattr(robot.health, path)()
            elif path == "batch":
                seen()
                robot.front.start(None, body.get("clear") is True, False, body.get("on") is True)
            elif path == "batch/enough":
                robot.batch.enough = True
            elif path == "batch/answer" and type(body.get("right")) is bool:
                robot.batch.answer(body["right"])
            elif path == "door" and robot.practice:
                robot.practice.shut = body.get("shut") is True
            else:
                raise FileNotFoundError
        return "application/json", json.dumps(robot.state()).encode()


# ---------------------------------------------------------------- starting

class Line:
    """The guard as one wire: a USB serial plug whose CTS pin is on only while the safety relay is closed.

    A pulled plug or a broken wire reads as open. It only tells Station. The relay itself has to cut the power.
    With `stop`, a spare contact of the stop button brings DTR back to DSR, and an open guard and a pressed stop are told apart.
    """

    def __init__(self, port, stop=False):
        self.name, self.stop, self.again, self.gone = port, stop, 0.0, False
        self.port = self._open()  # a wrong name has to show at the start

    def _open(self):
        import serial

        port = serial.Serial(self.name)
        port.rts = port.dtr = True  # the relay's own contact brings the first one back to CTS
        return port

    def __call__(self):
        port = self.port
        try:
            if port is None and time.monotonic() >= self.again:
                self.again = time.monotonic() + 1
                port = self.port = self._open()
            shut = port is not None and port.cts is True and (not self.stop or port.dsr is True)
            self.gone = port is None
            return shut
        except OSError:  # pulled out. It only gets its old name back once nobody holds the old one
            self.port, self.gone = None, True
            with contextlib.suppress(Exception):
                port.close()
            return False

    def code(self):
        """Which of the two it was, by a word of `station.stops`."""
        port = self.port
        with contextlib.suppress(OSError):
            if self.stop and port and port.dsr is not True:
                return "stop-button"
        return "guard"


def gap_of(cell):
    from .yam import Gap

    return Gap(gap=cell["gap"], right=cell["right_foot"], turn=cell["right_turn"], gripper=cell["gripper"], room=cell["room"],
               blocks=cell["blocks"], arm=ARMS[cell["arm"]], one=cell["arms"] == 1)


def around_of(gap, eyes):
    """What the robot itself finds out about the place, if a camera on a hand measures distances and Open3D is installed."""
    from .around import Around
    from .yam import Reach

    on = {k: view for k, body in enumerate(("left_camera", "right_camera")) for view in eyes.views if eyes.sits(view) == body and eyes.tells(view) and not (gap.one and k)}
    try:
        return Around(gap, Reach(gap), eyes, on) if on else None
    except ValueError as problem:
        print(problem, flush=True)


def real(folder):
    """The robot that stands here. Which setup it is comes from `cell.json`, or else from Fullshift's Office."""
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        os.environ.setdefault("MUJOCO_GL", "egl")  # to draw its own hands (`station.selfsee`) on a computer without a screen
    from . import whichcam
    from .eyes import Eyes
    from .yam import Reach

    path = Path(folder) / "cell.json"
    if not path.is_file():
        brains.ask_office(folder, "ready", [])
        if brains.told(folder) not in setups.SETUPS:
            raise SystemExit(f'Which setup is this? Write {path} with {{"setup": "..."}}: ' + "; ".join(
                f"{name} ({one['title']})" for name, one in setups.SETUPS.items()))
        write_json(path, {"setup": brains.told(folder)})
    arms, eyes, taken = [], None, []
    health.began(folder)
    try:
        if read_json(path) is None:
            raise ValueError(f"The file {path} cannot be read. It ends in the middle or has a slip in it. Call Fullshift.")
        cell = setups.full(read_json(path))
        if brains.told(folder) not in (None, cell["setup"], "own"):
            brains.ask_office(folder, "ready", [])  # it may have been put right meanwhile
        if brains.told(folder) not in (None, cell["setup"], "own"):
            raise ValueError(f"cell.json says {cell['title']}, but Fullshift's Office says that this site has another setup. Call Fullshift.")
        setups.driver_of(cell)  # says so at once when there is none, before anything is opened
        if sys.platform == "linux":
            taken += [_take(port) for port in cell["ports"]]
        cameras, places = setups.find_cameras(cell)
        gap = gap_of(cell)
        try:
            reach, guard = Reach(gap), setups.plug(cell["guard"])() if ":" in cell["guard"] else Line(cell["guard"], cell["stop"] is True)
        except OSError as problem:
            raise ValueError(f"The guard's plug does not open: {problem}") from None
        # The cameras come first: no hand moves for nothing when one is missing, and a new one on a hand shows then where it is.
        eyes = Eyes(cameras, reach, lambda: arms[0].read() + arms[1].read(), gap.room[2][0])
        hands = whichcam.Hands(eyes)
        arms += setups.open_arms(cell, gap, *([hands.during] if places else []))  # the cameras and the page keep using this list when an arm is connected anew
        robot = Robot(folder, arms, eyes, gap, reach, guard, right=gap.right, cell=cell, table=gap.room[2][0], around=around_of(gap, eyes))
        robot.taken = taken
        if places:
            on = {place: k for place in places for k, side in enumerate(("left", "right")[: cell["arms"]]) if cell["cameras"][place].get("on") == side}
            robot.places = places
            robot.sort({place: view for place, view in hands.tell(on).items() if view in cameras and view not in cell["cameras"]})
        return robot
    except BaseException as problem:
        for thing in filter(None, [*arms, eyes, *taken]):
            thing.close()
        if isinstance(problem, (ValueError, ImportError, RuntimeError, AssertionError)):  # the last two are the arms' own software
            raise SystemExit(f"The robot's program did not start. {problem}") from None
        raise


TAKEN = "\0fullshift-arm-" + os.environ.get("FULLSHIFT_PRETEND_BOX", "")  # each pretend box of `examples.virtual_box` has cables of its own


def _take(port):
    """Keep an arm's cable for this one program, whatever folder or user another one is started with. Only Linux knows such a name,
    which ends with its program."""
    try:
        mark = socket.socket(socket.AF_UNIX)
    except (AttributeError, OSError) as problem:
        raise ValueError("This computer cannot reserve the controller. Check its permissions before connecting.") from problem
    try:
        mark.bind(TAKEN + hashlib.sha256(port.encode()).hexdigest()[:32])  # some names of ports are too long for it
    except OSError:
        mark.close()
        raise ValueError(f"Another program on this computer already moves the arm at {port}. End that one first.") from None
    return mark


def practice(folder, seed=None, arms="yam", cameras=None, one=False, n=None, place=None):
    from .practice import Cell
    from .yam import Gap, Reach

    arm, chance = ARMS[arms], random.Random(seed)
    place = place and workplaces.make(place, chance, arm)
    room = (*arm.room[:2], (arm.room[2][0] - (0.25 if place else 0), arm.room[2][1]))  # some of these places go lower than a table
    gap = Gap(gap=0.04, right=arm.right, turn=arm.turn, room=room, blocks=arm.blocks, arm=arm, one=one or arm.alone)
    cameras = cameras or ("wrist" if one and not arm.alone else arm.cameras)
    if gap.one and "wrist2" in LAYOUTS[cameras]["views"]:
        raise ValueError("One arm alone has no right hand for a camera. Choose other cameras.")
    lie = lambda chance: place.things if place and place.things else many(chance, arm.work, n) if n else things(chance, arm.work, arm.size)
    cell = Cell(gap, lie(random.Random(seed)), seed=seed or 0, cameras=cameras, table=arm.room[2][0], place=place)
    cell.again = lambda: lie(random.Random())
    robot = Robot(folder, cell.run().arms, cell, gap, Reach(gap), lambda: cell.shut, right=arm.right, table=arm.room[2][0], practice=cell,
                  around=around_of(gap, cell) if place else None)
    if place and place.job:
        robot.job.write(title="Practice", do=place.job)
    elif n:
        robot.job.write(title="Tidy the table", **BATCH)
    elif not robot.job.path.is_file():
        robot.job.write(title="Three things in the tray", do="Put the red block, the green block and the blue can in the white tray.",
                        right="All three things lie inside the tray.", wrong="Something is left on the table or lies on the rim of the tray.")
    return robot


def things(chance, work=(0, 0), size=0.04):
    """Two blocks, a can and a tray, somewhere else every time. `work` moves all of them, for arms of another size, and
    `size` is how wide they are."""
    ahead, left = work
    spots = [(0.33 + ahead, 0.08 + left), (0.36 + ahead, -0.10 + left), (0.29 + ahead, -0.02 + left)]
    chance.shuffle(spots)
    near = lambda spot: tuple(v + chance.uniform(-0.02, 0.02) for v in spot)
    return {"red block": dict(kind="block", colour="red", at=near(spots[0]), size=size, turn=chance.uniform(-40, 40)),
            "green block": dict(kind="block", colour="green", at=near(spots[1]), size=size, turn=chance.uniform(-40, 40)),
            "blue can": dict(kind="can", colour="blue", at=near(spots[2]), size=size, tall=2 * size),
            "tray": dict(kind="tray", colour="white", at=(0.36 + ahead, -0.32 + left), size=0.24)}


BATCH = dict(do="Put every block and every can that lies on the table into the white tray.",
             round="Take one block or one can from the table and put it into the white tray.", over="No block and no can is left on the table outside of the tray.",
             right="It lies inside the tray, and all the others still lie where they were.", wrong="It lies beside the tray or on its rim, or another thing was pushed off the table.")


def many(chance, work=(0, 0), n=8):
    """A table with up to ten things and a larger tray: one thing for each round of a batch."""
    kinds = [("red", "block"), ("green", "block"), ("blue", "can"), ("yellow", "block"), ("green", "can"),
             ("blue", "block"), ("red", "can"), ("yellow", "can"), ("grey", "block"), ("grey", "can")][:n]
    spots = [(x + work[0], y + work[1]) for x in (0.24, 0.33, 0.42) for y in (0.16, 0.06, -0.04, -0.14)]
    chance.shuffle(spots)
    found = {f"{colour} {kind}": dict(kind=kind, colour=colour, at=tuple(v + chance.uniform(-0.01, 0.01) for v in spot),
                                      **(dict(tall=0.08) if kind == "can" else dict(turn=chance.uniform(-40, 40))))
             for (colour, kind), spot in zip(kinds, spots)}
    return {**found, "tray": dict(kind="tray", colour="white", at=(0.36 + work[0], -0.36 + work[1]), size=0.3)}


def main(words=None):
    parser = argparse.ArgumentParser(prog="python -m station.robot", description=__doc__.split("\n")[0])
    parser.add_argument("folder", nargs="?", help="where the job, its tries and cell.json are")
    parser.add_argument("--practice", action="store_true", help="simulated arms")
    parser.add_argument("--arms", choices=ARMS, help="for --practice: which arms (yam)")
    parser.add_argument("--cameras", choices=LAYOUTS, help="for --practice: which cameras (for two YAMs wrists, which is above and on both hands)")
    parser.add_argument("--place", choices=workplaces.PLACES, help="for --practice: what stands before the arms, in place of the plain table. The robot finds out")
    parser.add_argument("--things", type=int, choices=range(1, 11), help="for --practice: so many things on the table, one for each round of a batch")
    parser.add_argument("--url", help="for Fullshift's own practice: the address of an AI. Its key is read from FULLSHIFT_AI_KEY")
    parser.add_argument("--model", default="", help="for Fullshift's own practice: the name of the model")
    parser.add_argument("--checker", help="for Fullshift's own practice: the model of Google's Decisions API that checks a batch, with the same key")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--no-browser", action="store_true")
    given = parser.parse_args(words)
    if not given.practice and not given.folder:
        parser.error("Name the folder of your robot, or use --practice.")
    if not given.practice and (given.arms or given.cameras or given.things or given.place):
        parser.error("Real arms and cameras are what cell.json says. --arms, --cameras, --things and --place are for --practice.")
    folder = Path(given.folder or Path.home() / ".local/share/fullshift-practice")
    folder.mkdir(parents=True, exist_ok=True)
    try:
        only = hold(folder / ".robot.lock", 0)  # noqa: F841 - two programs must never command the same arms
    except Trouble:
        raise SystemExit("This robot's program is already running. Open its page, or end the other one first.") from None
    if given.practice:
        if given.url:
            brains.keep(folder, dict(name=given.model, kind="chat", url=given.url, model=given.model, key=os.environ.get("FULLSHIFT_AI_KEY", "")))
        if given.checker:
            check.keep(folder, dict(name=given.checker, kind="gemini", url="https://generativelanguage.googleapis.com/v1beta", model=given.checker, key=os.environ.get("FULLSHIFT_AI_KEY", "")))
        try:
            robot = practice(folder, arms=given.arms or "yam", cameras=given.cameras, n=given.things, place=given.place)
        except ValueError as problem:
            raise SystemExit(str(problem)) from None
    else:
        robot = real(folder)
    robot.listen()
    page = Page(robot, given.port)
    print(f"The robot's page: {page.url}\nLeave this window open. Ctrl-C ends it.", flush=True)
    if not robot.practice:
        print("The arms fall when this program ends, unless they lie in their start pose.", flush=True)
    if not given.no_browser:
        webbrowser.open(page.way_in())
    for name in ("SIGHUP", "SIGTERM"):  # a closed window, a computer that shuts down
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.default_int_handler)
    asked = False
    while True:
        try:
            page.server.serve_forever()
        except KeyboardInterrupt:
            if asked or robot.safe():
                break
            asked = True
            with contextlib.suppress(OSError):  # the window may be gone already
                print("The arms would fall now, so they go back to their start pose first. If they are on hold, bring them back "
                      "on the page. Then press Ctrl-C again.", flush=True)
            robot.batch.halt("program")
            robot.leave()
    robot.quit()


if __name__ == "__main__":
    main()
