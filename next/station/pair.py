"""Movement for two arms, only while Station keeps renewing its permit.

For the one trusted process that already holds both arms. Nothing here opens a bus, zeroes, homes or powers an
arm. The order is always left, then right: the joints in radians and the gripper from 0 (closed) to 1 (open). An arm
has five, six or seven joints, both the same, and `home` says how many.

Each arm is a small object of its maker's module, such as `station.yam.Yam`:

    read()      its joints and the gripper, as measured now
    send(pose)  the next setpoint. The arm keeps holding the last one by itself
    lag         how far each of its joints may trail its setpoint in normal work
    stuck       how far each may stay behind without moving, with the heaviest part, before it presses on something
    quick       True if `read` is new at every beat. Then a reading that jumps is a motor that has slipped (may be left out)
    free()      carry its own weight and give way to a hand, without letting go
    state()     "responding" for a real arm in order, "simulation" for a simulated one, else what is wrong

Any doubt ends in a hold: both arms stay where they are, under power. The way out is `again`, for somebody who
has looked from outside the closed guard, or `free`, by hand. It is never the end of the program: an arm without
brakes falls when its program ends, just as when its power is cut. An arm whose own
control has failed falls too, and only the other one can be held. This is not a safety controller. The guard
around the cell and its stop button protect people, whatever happens in here.
"""

import math
import threading
import time

from . import stops, workcell
from .arms import Row
from .manufacturer import SLACK
from .timing import digest

LEASE = 1.8  # the longest permit Station gives at once
BEAT = 0.01
LEAP = 0.12  # radians that a reading may change at once, beside 4 a second. At work an arm turns by 2.4 a second at most
EYES = {"above": "above", "wrist": "on the left hand", "wrist2": "on the right hand"}


class Held(RuntimeError):
    """The arms are on hold. The message says why."""


class Moved(ValueError):
    """The robot no longer knows its place, and its arms are back in their start pose. The message says what a person should look at."""


def between(a, b, share):
    return tuple(x + (y - x) * share for x, y in zip(a, b))


class Pair:
    """The guard that `station.intelligence.PolicyRun` asks for, for two arms.

    cameras()    the newest picture of each view: (when the oldest of them was taken, time.monotonic; {view: JPEG
                 bytes}). The time of the picture itself, never the time of this call: a camera that sticks
                 would look alive. The same picture twice is taken for one that stuck.
    interlock()  True only while the guard is closed and the stop is released. It must answer at once.
    apart(pose, share)  True only while the arms are far enough from each other and from the edges of the cell, such
                 as `station.yam.Gap`.
    step         the most a value may change from one setpoint to the next. With the rate it is the top speed.
    A job is over when an arm has left the start pose and both are back in it for `rest` seconds, or, after
    `worded`, only when `done` says so.
    """

    def __init__(self, left, right, *, cameras, interlock, apart, home, limits, step, max_age,
                 near=0.25, rest=1.0, wrist=0.0, clock=time.monotonic):
        self.arms = (left, right)
        self.lag = tuple(x for arm in self.arms for x in (*arm.lag, math.inf))  # a gripper trails what it holds
        self.stuck = tuple(x for arm in self.arms for x in (*arm.stuck, math.inf))
        self.home, self.limits, self.step = tuple(home), tuple(map(tuple, limits)), tuple(step)
        self.row = row = Row(len(self.home) // 2 - 1)
        if (
            left is right
            or getattr(left, "arm", left) is getattr(right, "arm", right)
            or not all(callable(x) for x in (cameras, interlock, apart))
            or not 5 <= row.joints <= 7
            or not workcell.vector(self.home, row.size)
            or not workcell.vector(self.step, row.size)
            or len(self.limits) != row.size
            or not all(workcell.vector(v, 2) and v[0] < v[1] for v in self.limits)
            or not all(lo <= x <= hi and d > 0 for x, (lo, hi), d in zip(self.home, self.limits, self.step))
            or len(self.lag) != row.size
            or len(self.stuck) != row.size
            or not all(0 < self.stuck[k] <= self.lag[k] <= 1 for k in row.every)
            or not all(workcell.number(x) for x in (near, rest, max_age, wrist))
            or not (0 < near <= 0.5 and 0 <= wrist <= 0.15 and 0.5 <= rest <= 10 and 0 < max_age <= 0.8)
        ):
            raise ValueError("Check both arms and their measured limits.")
        self.cameras, self.interlock, self.apart, self.clock = cameras, interlock, apart, clock
        self.near, self.rest, self.max_age, self.wrist = near, rest, max_age, wrist  # `wrist`: how much further a loose fourth joint may hang
        self.lock = threading.RLock()
        self.fault = self.cause = self.reason = self.doubt = self.attempt = self.rows = self.finished = None
        self.until = self.played = self.sequence = self.hz = self.returns = 0
        self.gone, self.back, self.asking, self.worded, self.used = False, None, False, False, set()
        self.sent, self.changed, self.kept, self.freed = False, [0, 0], [None, None], False
        self.target = self._read()
        self.beaten = clock()
        self.last, self.quick = None, [getattr(arm, "quick", False) for arm in self.arms]  # `last` is the reading before this one
        self.still, self.seen = {k: (self.beaten, self.target[k]) for k in row.every}, {}
        if not self._at_home(self.target):
            raise ValueError("Put both arms in the start pose by hand first.")
        self._stop, self._thread = threading.Event(), None
        # Part of what is approved: another distance check or start pose is another setup.
        self.settings = digest("two-arms-1", self.home, [(self.lag[k], self.stuck[k]) for k in row.every], near, rest,
                               getattr(apart, "settings", None), *([wrist] if wrist else []))

    # ------------------------------------------------------------ the arms

    def _read(self):
        pose = []
        for arm in self.arms:
            joints = arm.read()
            if not workcell.vector(joints, self.row.joints + 1):
                raise ValueError(f"Each arm needs {self.row.joints} joints and a gripper.")
            pose += joints
        return tuple(pose)

    def _send(self, pose):
        now = self.clock()
        for k, (arm, part) in enumerate(zip(self.arms, self.row.arms)):
            if not self.sent or pose[part] != self.target[part]:
                self.changed[k] = now
            arm.send(list(pose[part]))
        self.target, self.sent = tuple(pose), True

    def _blame(self, code, **facts):
        """Why the arms are on hold, by a word of `station.stops`: `fault` is the sentence, `cause` the facts. The first one is kept."""
        if not self.fault:
            self._refuse(code, **facts)
            self.fault, self.cause = self.reason, dict(self.doubt, at=time.time())

    def _whose(self, code, facts):
        """Which arm is not in order, before something is said to stand in its way. Else what was given."""
        for name, arm in zip(("left", "right"), self.arms):
            try:
                arm.read()
                state = arm.state()
            except Exception:
                state = None
            if state not in ("responding", "simulation"):
                return ("arm-fault", dict(how=state, arm=name)) if state in ("fault", "limits") else ("arm-silent", dict(how="named", arm=name))
        return code, facts

    def _opened(self):
        """The guard may open just after a turn of the loop has asked for it. Then an arm falls silent first."""
        try:
            return self.interlock() is not True
        except Exception:
            return False

    def _where(self, k):
        """The arm and the joint of one of the values."""
        arm, joint = divmod(k, len(self.home) // 2)
        return dict(arm=("left", "right")[arm], joint=joint + 1, joints=len(self.home) // 2 - 1)

    def _hold(self, code, **facts):
        """Stop both arms where they are. The first reason is kept. Returns whether both took it.

        An arm on the move stops at its measured pose. One that already rests keeps its setpoint: the little
        by which it trails is what carries the part it holds, and without that it sinks by centimetres.
        """
        self._blame(code, **facts)
        self.rows, self.until = None, 0
        if self.freed or not self.sent:
            return True  # a person has them in their hands, or they were never moved
        held = True
        for k, (arm, part) in enumerate(zip(self.arms, self.row.arms)):
            try:  # one arm that fails must not keep the other one moving
                if self.kept[k] is None:
                    here, last = list(arm.read()), self.target[part]
                    if not workcell.vector(here, len(last)):
                        raise ValueError
                    # On its stops an arm reads a hair outside its range, and no way back may begin there.
                    here = [min(max(x, lo), hi) if abs(min(max(x, lo), hi) - x) <= SLACK else x for x, (lo, hi) in zip(here, self.limits[7 * k :])]
                    rests = self.clock() - self.changed[k] >= 0.5
                    # Further behind than this it is held up by something, and must not go on pressing.
                    if rests and all(abs(a - b) <= s * 2 / 3 for a, b, s in zip(here[:-1], last, self.stuck[part])):
                        here = list(last)
                    here[-1] = last[-1]  # never let go of what it holds
                    # What an arm is sent is never outside its range, also when it rests a hair outside, or no way back would begin there.
                    here = [min(max(x, lo), hi) if lo - SLACK <= x <= hi + SLACK else x for x, (lo, hi) in zip(here, self.limits[part])]
                    self.kept[k] = here
                arm.send(list(self.kept[k]))
            except Exception:
                held = False
        self.target = tuple(x for k in (0, 1) for x in self.kept[k] or self.target[self.row.arms[k]])
        return held

    def again(self, *, confirmed):
        """The way out of a hold that needs no hand inside: the arms may move again, to go back to the start pose.

        Only for somebody who has read why they stopped and has seen from outside that nothing is caught and
        nobody is near. Everything is checked as before, and any trouble is a hold again. Returns the name of
        the attempt that whoever plans the way back has to use, or None.
        """
        if confirmed is not True:
            raise ValueError("Somebody at the arms has to confirm this.")
        with self.lock:
            if not self.fault or self.freed or not self.sent:
                raise ValueError("The arms are not on hold.")
            try:
                pose = self._read()
                if self.interlock() is not True:
                    return self._refuse("guard") or None
                if any(arm.state() not in ("responding", "simulation") for arm in self.arms) or self.clock() - self.beaten >= 0.3:
                    return self._refuse("arm-silent", how="arm") or None
                if self.apart(pose, 0.5) is not True:
                    return self._refuse("too-close", how="back") or None
                if any(abs(pose[k] - self.target[k]) > self.lag[k] for k in self.row.every):
                    return self._refuse("no-follow", how="still") or None
            except Exception:
                return self._refuse("arm-silent") or None
            self.reason, self.fault, self.kept, self.rows, self.finished = None, None, [None, None], None, None
            self.cause = self.doubt = None
            self.returns += 1
            self.attempt = f"back-{self.returns}"
            self.gone, self.back, self.asking, self.sequence, self.seen = True, None, True, 0, {}
            self.still, self.last = {k: (self.clock(), pose[k]) for k in self.row.every}, None
            self.renew(self.attempt, LEASE)
            return self.attempt

    def free(self, *, confirmed):
        """The way out of a hold by hand: the arms carry themselves and a person guides them back to the start pose.

        Only for somebody who stands at the arms, has read why they stopped and has taken out what the grippers
        hold, as those go loose too. Then make a new `Pair` and a new run with the same arms.
        """
        if confirmed is not True:
            raise ValueError("Somebody at the arms has to confirm this.")
        with self.lock:
            self._blame("freed")
            self.rows, self.until, self.freed = None, 0, True
            for arm in self.arms:
                arm.free()
        self.close()

    def _at_home(self, pose):
        return all(abs(pose[k] - self.home[k]) <= self.near + self.wrist * (k in self.row.wrists) for k in self.row.every)

    def _clear(self, rows, last=None):
        """Whether the whole way through these setpoints keeps the arms apart, not only its corners."""
        last = last or self.target
        for row in rows:
            parts = max(1, math.ceil(max(abs(row[k] - last[k]) for k in self.row.every) / 0.05))
            if not all(self.apart(between(last, row, n / parts), 1.0) is True for n in range(1, parts + 1)):
                return False
            last = row
        return True

    # ------------------------------------------------------------ the loop

    def run(self):
        """Start the loop that moves the arms. It asks for nothing by itself."""
        if self._thread:
            raise ValueError("This pair is running already.")
        self._thread = threading.Thread(target=self._loop, name="two-arms", daemon=True)
        self._thread.start()
        return self

    def _loop(self):
        while not self._stop.wait(BEAT):
            self.beat()

    def beat(self):
        """One turn: check everything, then move a little. Late turns slow the arms and never make them jump."""
        with self.lock:
            now = self.clock()
            passed, self.beaten = now - self.beaten, now
            if self.fault or not self.attempt or self.finished:
                return
            try:
                if passed > 0.5:
                    return self._hold("interrupted")
                if self.interlock() is not True:
                    return self._hold("guard")
                if now >= self.until:
                    return self._hold("interrupted", how="permit")
                pose = self._read()
                leap = next((k for k in self.row.every if self.last and self.quick[2 * k // self.row.size] and abs(pose[k] - self.last[k]) > LEAP + 4 * passed), None)
                self.last = pose
                if leap is not None:
                    return self._hold("arm-fault", how="jump", **self._where(leap))
                late = next((k for k in self.row.every if abs(pose[k] - self.target[k]) > self.lag[k]), None)
                late = self._stuck(pose, now) if late is None else late
                if late is not None:
                    return self._hold("no-follow", **self._where(late))
                if self.apart(pose, 0.5) is not True:
                    return self._hold("too-close", how="came")
                if self.rows:
                    self.played += min(passed, 3 * BEAT) * self.hz
                    k = int(self.played)
                    if k >= len(self.rows) - 1:
                        self._send(self.rows[-1])
                        self.rows = None
                    else:
                        self._send(between(self.rows[k], self.rows[k + 1], self.played - k))
                if not self._at_home(pose) or not self._at_home(self.target):  # one that is on its way out counts
                    self.gone, self.back = True, None
                elif self.gone and not self.worded:
                    self.back = self.back or now
                    # Never while the model still owes an answer: Station would take it for a lost one.
                    if now - self.back >= self.rest and not self.asking:
                        self.rows, self.finished = None, now
            except Exception:
                self._hold("arm-silent")

    def _stuck(self, pose, now):
        """Which joint stays behind and no longer moves, or None. It presses on something, long before it is `lag` behind."""
        for k in self.row.every:
            since, where = self.still[k]
            if abs(pose[k] - self.target[k]) <= self.stuck[k] or abs(pose[k] - where) >= 0.01:
                self.still[k] = now, pose[k]
            elif now - since >= 0.5:
                return k
        return None

    def close(self):
        """End the loop. The arms keep holding for as long as the program that holds them runs."""
        with self.lock:
            if self.attempt and not self.finished:
                self._hold("ended")
        self._stop.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=2)

    # ------------------------------------------------------------ what Station's executor asks

    def _refuse(self, code, **facts):
        """Station only hears no, and then stops the pair. This keeps the reason for the person who asks."""
        if code in ("arm-silent", "no-follow", "arm-fault", "interrupted") and self._opened():  # an open guard cuts the arms' power, and somebody is there
            code, facts = "guard", {}
        if code == "guard":  # with a second wire the stop button is told apart from the guard
            code = getattr(self.interlock, "code", lambda: code)()
            if code == "guard" and getattr(self.interlock, "gone", False):
                facts = dict(how="gone")
        elif code in ("arm-silent", "no-follow") or facts.get("how") == "jump":
            code, facts = self._whose(code, facts)
        self.reason, self.doubt = stops.sentence(code, **facts), dict(facts, code=code)
        return False

    def protected(self):
        with self.lock:
            if self.fault:
                return False
            try:
                if self.interlock() is not True:
                    self._hold("guard")
                    return False
                if self.clock() - self.beaten >= 0.3:
                    return self._refuse("interrupted", how="loop")
                return all(arm.state() in ("responding", "simulation") for arm in self.arms) or self._refuse("arm-silent")
            except Exception:
                return self._refuse("arm-silent")

    def start(self, label, attempt, seconds):
        with self.lock:
            if self.fault or self.attempt or attempt in self.used or not workcell.label(attempt):
                return False
            pose = self._read()
            if not self._at_home(pose):
                return self._refuse("not-home", how="start")
            if self.apart(pose, 1.0) is not True:
                return self._refuse("too-close", how="start")
            if not self.protected():
                return False
            if self.sent:  # it holds already, and may hold something
                if any(abs(pose[k] - self.target[k]) > self.near for k in self.row.every):
                    return self._refuse("not-home", how="left")
                pose = self.target
            # An arm that rests on its stop reads a hair outside its range. What it is sent never is.
            inside = tuple(min(max(x, lo), hi) for x, (lo, hi) in zip(pose, self.limits))
            if any(abs(inside[k] - pose[k]) > SLACK for k in self.row.every):
                return self._refuse("arm-fault", how="range")
            self._send(inside)
            self.used.add(attempt)
            self.reason = self.doubt = None
            self.attempt, self.finished, self.rows = attempt, None, None
            self.gone, self.back, self.asking, self.worded, self.sequence = False, None, False, False, 0
            self.still, self.last = {k: (self.clock(), inside[k]) for k in self.row.every}, None
            return self.renew(attempt, seconds)

    def renew(self, attempt, seconds):
        with self.lock:
            if self.fault or attempt != self.attempt or not workcell.number(seconds) or not 0 < seconds <= LEASE:
                return False
            self.until = self.clock() + seconds
            return True

    def stop(self, attempt, code=None):
        """`code` is why, for a caller who knows it. Else it is what was refused last."""
        with self.lock:
            if code or not self.doubt:
                self._refuse(code or "interrupted", how=None if code else "withdrawn")
            return self._hold(**self.doubt)

    # ------------------------------------------------------------ what the AI connection asks

    def _current(self, attempt):
        if self.fault:
            raise Held(self.fault)
        if not attempt or attempt != self.attempt:
            raise Held("That job is not running.")

    def needs_chunk(self, attempt):
        with self.lock:
            self._current(attempt)
            self.asking = not self.finished and not self.rows
            return self.asking

    def commanded(self, attempt):
        with self.lock:
            self._current(attempt)
            return self.target

    def ends(self, attempt):
        """The last setpoint that the arms have been given, played or not. What follows starts there."""
        with self.lock:
            self._current(attempt)
            return self.rows[-1] if self.rows else self.target

    def observe(self, attempt):
        taken, images = self.cameras()
        with self.lock:
            self._current(attempt)
            same = [view for view, picture in images.items() if self.seen.get(view) == picture]
            if same:  # unplugged, or it sends the same picture again and again
                self._hold("camera-stuck", how="plug", camera=same[0], cameras=" and the one ".join(EYES.get(view, f'"{view}"') for view in same))
                raise Held(self.fault)
            self.seen = dict(images)
            # Passed on as it came: a time by another clock has to fail Station's check of its age.
            return taken, self._read(), images

    def measured(self):
        """Where both arms are now."""
        with self.lock:
            try:
                return self._read()
            except Exception:  # the loop finds it out a moment later, and this is why whoever asks will fail
                if self.attempt and not self.finished and not self.fault:
                    self._hold("arm-silent")
                raise

    def resting(self):
        """Whether both arms lie in the start pose, where they do not have to carry themselves."""
        with self.lock:
            return self._at_home(self.target)

    def left(self, attempt):
        """Seconds of movement that are still to come."""
        with self.lock:
            self._current(attempt)
            return (len(self.rows) - 1 - self.played) / self.hz if self.rows else 0

    def by_word(self, attempt, worded=True):
        """This job ends when somebody says so, and not when the arms happen to pass their start pose."""
        with self.lock:
            self._current(attempt)
            self.worded = worded

    def done(self, attempt):
        """The word that ends such a job. True once both arms are back in the start pose."""
        with self.lock:
            self._current(attempt)
            if not self.finished and (self.rows or not self._at_home(self._read())):
                return False
            self.finished = self.finished or self.clock()
            return True

    def submit(self, attempt, sequence, captured, hz, rows, *, follow=False):
        """Take one stretch of setpoints, or hold. Checked again here, whatever was checked before.

        With `follow` it may be given while the one before it is still running, and goes on from its end.
        """
        rows = tuple(map(tuple, rows))
        with self.lock:
            self._current(attempt)
            under_way = self.rows if follow and hz == self.hz else None
            last, sound = under_way[-1] if under_way else self.target, bool(rows)
            for row in rows:
                sound = sound and workcell.vector(row, self.row.size) and all(
                    lo <= x <= hi and abs(x - was) <= most + 1e-6
                    for x, was, (lo, hi), most in zip(row, last, self.limits, self.step)
                )
                last = row
            now = self.clock()
            if (
                not sound
                or self.finished
                or (self.rows and not under_way)
                or sequence != self.sequence
                or type(hz) is not int
                or not 1 <= hz <= 100
                or len(rows) > 2 * hz
                or not 0 <= now - captured <= self.max_age
                or now >= self.until
            ):
                late = getattr(getattr(self.cameras, "__self__", None), "oldest", None)
                if now - captured > self.max_age and late:
                    self._hold("camera-stuck", how="late", camera=late)
                elif now - captured > self.max_age:
                    self._hold("camera-stuck", how="old")
                else:
                    self._hold("refused-move")
                return False
            if not self._clear(rows, under_way and under_way[-1]):
                self._hold("too-close", how="next")
                return False
            if under_way:
                self.rows = under_way + rows
            else:
                self.rows, self.played, self.hz = (self.target,) + rows, 0, hz
            self.asking = False
            self.sequence += 1
            return True

    # ------------------------------------------------------------ what Station's job reader asks

    def report(self, keep=False):
        """The part of `workcell.Runner.tick` that the arms know. The program adds its identity and tool.

        A finished job makes way for the next after two seconds. `keep` it for the installation trial, where a
        person looks at the result first.
        """
        with self.lock:
            if self.finished and not self.fault and not keep and self.clock() - self.finished >= 2:
                self.attempt = self.finished = None  # long enough for Station to have read it
            phase = ("failed" if self.fault else "completed" if self.finished
                     else "running" if self.attempt else "ready")
            pose = self._read()
            return dict(
                phase=phase,
                attempt=self.attempt,
                at=time.time(),
                simulated=any(arm.state() == "simulation" for arm in self.arms),
                joints=[pose[k] for k in self.row.every],
                jointUnit="rad",
            )
