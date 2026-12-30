"""Time that passes only when nobody has anything left to do, so that a simulated robot also runs right on a busy computer.

    from examples.trouble import clock
    clock.start()        # before anything of Station, the maker's software or `rig` is imported

From then on `time.time`, `time.monotonic`, `time.sleep` and everything of `threading` that waits go by a clock of our own. When
every thread waits, that clock jumps to the next moment at which one of them has to go on. A movement of ten seconds then takes
as long as its sums take: on an idle computer less than ten seconds, on an overloaded one more, and what happens in it is the
same. No thread is ever late, so this can never show what a slow computer does to the robot.

Real sockets still work: a thread that waits for an answer counts as busy, so no time passes until the answer is there. When the
one that answers, a server of this same program, waits itself, both of them do.
"""

import concurrent.futures.thread  # noqa: F401 - it needs the real locks
import heapq
import itertools
import queue
import socketserver
import threading
import time

_real = threading.Lock  # what the clock itself uses
now, asleep, busy, numbers = 0.0, [], 0, itertools.count()
gate, mine = _real(), threading.local()
BEGAN = time.time()


class _Bed:
    """Where one thread waits until its time has come or somebody wakes it."""

    def __init__(self):
        self.lock, self.up, self.counted = _real(), False, 0
        self.lock.acquire()

    def release(self):  # by this name `threading.Condition` wakes who waits
        with gate:
            _wake(self)


def _wake(bed):
    global busy
    if not bed.up:
        bed.up = True
        busy += bed.counted
        bed.lock.release()


def _wait(bed, seconds=None):
    """Until somebody wakes it (True) or the time is over (False)."""
    global busy, now
    late = [False]
    with gate:
        if bed.up:
            return True
        bed.counted = getattr(mine, "counts", 0)
        if seconds is not None:
            heapq.heappush(asleep, (now + max(seconds, 0), next(numbers), bed, late))
        busy -= bed.counted
        _go_on()
    bed.lock.acquire()
    return not late[0]


def _go_on():
    """Nobody is busy: on to the next moment."""
    global now
    while busy <= 0 and asleep:
        when, _, bed, late = heapq.heappop(asleep)
        if not bed.up:
            now, late[0] = max(now, when), True
            _wake(bed)


def _enter(counts=1):
    mine.counts = counts  # 0: it waits for calls from outside for ever, 2: it answers somebody of this program who waits for it


def _leave():
    global busy
    with gate:
        if getattr(mine, "counts", 0):
            mine.counts = 0
            busy -= 1
            _go_on()


def sleep(seconds):
    _wait(_Bed(), seconds)


class Lock:
    """One that lets the clock go on while somebody waits for it."""

    def __init__(self):
        self.free, self.waiting = True, []

    def acquire(self, blocking=True, timeout=-1):
        with gate:
            if self.free:
                self.free = False
                return True
            if not blocking:
                return False
            bed = _Bed()
            self.waiting.append(bed)
        if _wait(bed, None if timeout < 0 else timeout):
            return True  # it was handed over
        with gate:
            if bed in self.waiting:
                self.waiting.remove(bed)
        return False

    def release(self):
        with gate:
            while self.waiting:
                bed = self.waiting.pop(0)
                if not bed.up:
                    return _wake(bed)
            self.free = True

    def locked(self):
        return not self.free

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *_):
        self.release()


class RLock:
    def __init__(self):
        self.lock, self.owner, self.count = Lock(), None, 0

    def acquire(self, blocking=True, timeout=-1):
        me = threading.get_ident()
        if self.owner == me:
            self.count += 1
            return True
        if not self.lock.acquire(blocking, timeout):
            return False
        self.owner, self.count = me, 1
        return True

    def release(self):
        if self.owner != threading.get_ident():
            raise RuntimeError("cannot release un-acquired lock")
        self.count -= 1
        if not self.count:
            self.owner = None
            self.lock.release()

    __enter__ = Lock.__enter__
    __exit__ = Lock.__exit__

    def _is_owned(self):
        return self.owner == threading.get_ident()

    def _release_save(self):
        kept, self.count, self.owner = self.count, 0, None
        self.lock.release()
        return kept

    def _acquire_restore(self, kept):
        self.lock.acquire()
        self.count, self.owner = kept, threading.get_ident()


def _condition_wait(self, timeout=None):
    bed = _Bed()
    self._waiters.append(bed)
    kept, woken = self._release_save(), False
    try:
        woken = _wait(bed, timeout)
        return woken
    finally:
        self._acquire_restore(kept)
        if not woken and bed in self._waiters:
            self._waiters.remove(bed)


def _join(self, timeout=None):
    until = None if timeout is None else now + timeout
    while self.is_alive() and (until is None or now < until):
        sleep(0.01)


def start():
    """From here on. The thread that calls this is the first one that counts."""
    global busy
    begin, inner, serve = threading.Thread.start, threading.Thread._bootstrap_inner, socketserver.BaseServer.serve_forever

    def thread_start(self):
        global busy
        self.counts = 2 if getattr(mine, "serves", False) else 1
        with gate:
            busy += 1
        begin(self)

    def bootstrap(self):
        _enter(self.counts)
        try:
            inner(self)
        finally:
            _leave()

    def forever(self, *given, **named):  # it waits for real calls from outside, for ever
        _leave()
        mine.serves = True
        serve(self, *given, **named)

    time.monotonic = lambda: 1000.0 + now
    time.time = lambda: BEGAN + now
    time.sleep = sleep
    threading._time = queue.time = time.monotonic
    queue.SimpleQueue = queue.Queue  # where a pool of threads waits for work (`station.rules`). The one in C does not know this clock
    threading.Lock, threading.RLock = Lock, RLock
    threading.Condition.wait = _condition_wait
    threading.Thread.start, threading.Thread._bootstrap_inner, threading.Thread.join = thread_start, bootstrap, _join
    socketserver.BaseServer.serve_forever = forever
    busy = 1
    _enter()
