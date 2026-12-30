"""Everything around the arms: the guard and Stop, the computer, the network, the AI, the Office, set-up mistakes, and silence.

What should happen was decided before any of them ran, from three questions: could it hurt somebody or break something,
would a wrong result be called right, and does the right person know what to do?

How some of them are made:

    the program is killed     its orders, its page and its check-ins stop at once, and nothing of it runs on
    the computer sleeps       nothing runs, the motors hear nothing, and the program does not notice that time went by
    the program is slow       the lock that every movement needs is kept for that long, as if nothing else got a turn
    it does not start         its window says why, and no page comes. Those words stand where the answer to Start would
    another button            where somebody presses another button than Start, its answer stands there too

The Office here only keeps what it is told. Whether anybody there would look is not to be seen in this.
"""

import base64
import builtins
import errno
import io
import json
import os
import re
import shutil
import socket
import ssl
import sys
import threading
import time

import numpy as np

from . import rig as world
from .bench import HOLD, HOME, NOT, ON, REFUSE, SAY, trouble
from .rig import FOCAL, TALL, VIEWS, WIDE, Cable, Far, Plug, Rig, _move, middle

SIGN_IN = b"<html><title>Welcome</title><body>Please sign in to use this network.</body></html>"
SLOW = "program was interrupted|loop that moves the arms is not running"  # the bench runs these words again, unless they are looked for


# ---------------------------------------------------------------- the program and its computer

def _start(rig):
    """Start the program as its `main` does. `Rig.begin` asks the Office once before that, and `main` does not."""
    up, rig.far.office_up = rig.far.office_up, False
    try:
        Rig.begin(rig)
    finally:
        rig.far.office_up = up


def _again(rig, change):
    """End the program, `change` something, and start it again. `change` returns what mends it."""
    rig.begin = lambda: _start(rig)
    rig.end()
    right = change()
    time.sleep(0.5)

    def start():
        rig.__dict__.pop("page", None)
        try:
            rig.begin()
        except (Exception, SystemExit) as problem:
            words = str(problem) if isinstance(problem, SystemExit) else f"Traceback (most recent call last): {type(problem).__name__}: {problem}"
            rig.page = lambda path="state", seconds=5, **_: None if path == "state" else {"trouble": words}
            return True
        return False
    failed = start()

    def mend():
        right()
        if failed:
            start()
    return mend


def _cell(rig, change):
    """Somebody has written something else into cell.json."""
    file = rig.folder / "cell.json"
    before = file.read_bytes()

    def write():
        cell = json.loads(before)
        file.write_bytes(change(cell) or json.dumps(cell).encode())
        return lambda: file.write_bytes(before)
    return _again(rig, write)


def _kill(rig):
    """The program is gone from one moment to the next."""
    robot = rig.robot
    for arm in robot.arms:
        arm.arm.motor_chain.running = False
    robot.over.set()
    robot.eyes.running = False
    threading.Thread(target=robot.pair.lock.acquire, daemon=True).start()  # for good: what still runs of it stands still here
    rig.server.server.shutdown()
    rig.server.server.server_close()

    def mend():
        rig.fold()
        _start(rig)
    return mend


def _sleep(rig, seconds, clock):
    """The computer sleeps for `seconds`, and `clock` seconds go by on the wall. Linux does not count a sleep in the time that the
    program measures, so what it remembers of the last moment is as fresh afterwards as it was before."""
    pair, control = rig.robot.pair, Cable.set_control
    awake = threading.Event()
    Cable.set_control = lambda self, *order, **named: (awake.wait(), control(self, *order, **named))[1]
    with pair.lock:
        time.sleep(seconds)
        pair.beaten += seconds
        pair.until += seconds
        pair.still = {k: (since + seconds, where) for k, (since, where) in pair.still.items()}
        rig.clock(clock)
        Cable.set_control = control
        awake.set()


def _stall(rig, seconds):
    with rig.robot.pair.lock:
        time.sleep(seconds)


def _writes(rig, act):
    """`act` comes before every file that is written or made in the program's folder. Returns what ends this."""
    right = io.open, os.open, os.mkdir
    mine = lambda path: str(path).startswith(str(rig.folder))

    def opened(file, mode="r", *more, **named):
        if mine(file) and set(mode) & set("wax+"):
            act(file)
        return right[0](file, mode, *more, **named)

    def low(path, flags, *more, **named):
        if mine(path) and flags & os.O_CREAT:
            act(path)
        return right[1](path, flags, *more, **named)

    def made(path, *more, **named):
        if mine(path):
            act(path)
        return right[2](path, *more, **named)
    io.open = builtins.open = opened
    os.open, os.mkdir = low, made

    def mend():
        io.open = builtins.open = right[0]
        os.open, os.mkdir = right[1:]
    return mend


def _full(path):
    raise OSError(errno.ENOSPC, "No space left on device", str(path))


def _press(rig, path, **body):
    """The button that is pressed next is this one and not Start."""
    page = rig.page
    rig.page = lambda asked="state", seconds=5, **given: page(path, seconds, **body) if asked == "start" else page(asked, seconds, **given)
    return lambda: rig.__dict__.pop("page", None)


# ---------------------------------------------------------------- the network, the AI and the Office

def _breaks(rig, problem, seconds=1e9, who="brain"):
    """From the AI's next question on no connection comes about for so many seconds. With who="" the Office's fail too."""
    connect, begun = socket.create_connection, []

    def wire(address, *more, **named):
        if address[1] == rig.far.port and who in threading.current_thread().name:
            begun.append(time.monotonic())
            if begun[-1] - begun[0] < seconds:
                raise problem
        return connect(address, *more, **named)
    socket.create_connection = wire
    return lambda: setattr(socket, "create_connection", connect)


def _says(words="", *calls):
    """An answer of the AI, in the usual form."""
    tools = [{"id": f"x{n}", "type": "function", "function": dict(name=name, arguments=given if isinstance(given, str) else json.dumps(given))}
             for n, (name, given) in enumerate(calls)]
    return 200, json.dumps({"choices": [{"message": {"role": "assistant", "content": words, **({"tool_calls": tools} if tools else {})}}]}).encode()


def _ai(rig, answer):
    """The AI answers this to everything from its next question on. Set while the arm moves to the block, that is when the hand holds it."""
    rig.far.ai = answer
    return lambda: rig.far.__dict__.pop("ai", None)


def _wrap(rig, change):
    """Every answer of the AI goes through `change`, which gets (status, bytes) and returns the same."""
    right = rig.far.answers
    rig.far.answers = lambda answer: change(*right(answer))
    return lambda: setattr(rig.far, "answers", right)


def _first(rig, *calls):
    """The AI makes these calls first, and then goes on with the job as if nothing had been."""
    right, left, cut = rig.far.ai, list(calls), []

    def ai(body):
        talk = body["messages"]
        if cut and talk[-1]["role"] == "tool":
            rig.far.heard.append((time.monotonic(), talk[-1]["content"]))
        if left:
            cut[:] = cut or [len(talk)]
            return _says("", left.pop(0))
        if len(cut) == 1:
            cut.append(len(talk))
        body["messages"] = talk[: cut[0]] + talk[cut[1] :]
        return right(body)
    return _ai(rig, ai)


def _office(rig, change):
    """What the Office answers goes through `change`: it gets the answer as a dict, and returns what is sent instead."""
    def office(body):
        status, data = Far.office(rig.far, body)
        if status != 200:
            return status, data
        found = change(json.loads(data))
        return found if isinstance(found, tuple) else (200, found if isinstance(found, bytes) else json.dumps(found).encode())
    rig.far.office = office
    return lambda: rig.far.__dict__.pop("office", None)


def _told(rig, wanted, seconds=5):
    """Wait until the program has heard something new from the Office."""
    from station.files import read_json

    until = time.monotonic() + seconds
    while time.monotonic() < until and not wanted(read_json(rig.folder / ".ai.json") or {}, read_json(rig.folder / ".setup.json") or {}):
        time.sleep(0.05)


def _model(rig, change, rests=0.0):
    """The Office names a robot model in place of an AI that talks. It lifts the left arm for a second or so, a sixth of a second at a time.
    From then on `change(pose)` gives its rows, some poses of 14 numbers, or None when it is done. For its first answers it can also
    rest, which is to give back the pose that it was shown. An arm on its stops reads a hair outside its range."""
    pose, count = [], [-round(6 * rests)]

    def model(body):
        if "state" not in body:
            return 200, b"{}"
        count[0] += 1
        if count[0] <= 0:
            rows = [body["state"]] * 5
        elif count[0] <= 8:
            pose[:] = pose or [max(x, 0.0) if k % 7 in (1, 2) else x for k, x in enumerate(body["state"])]
            rows = []
            for _ in range(5):
                pose[1], pose[2] = pose[1] + 0.02, pose[2] + 0.02
                rows.append(list(pose))
        else:
            rows = change(pose)
        if rows is None:
            return 200, b'{"done": true}'
        rows = np.array(rows, dtype="<f4")
        return 200, json.dumps({"actions": {"__numpy__": base64.b64encode(rows.tobytes()).decode(), "dtype": "<f4", "shape": list(rows.shape)}}).encode()
    talks = _ai(rig, model)
    named = _office(rig, lambda answer: {**answer, "ai": {**answer["ai"], "kind": "act", "url": f"http://127.0.0.1:{rig.far.port}", "model": ""}})
    _told(rig, lambda ai, setup: ai.get("kind") == "act")

    def mend():
        print("Station keeps for itself:", [(one["ended"], one.get("why")) for one in rig.robot.tries()])
        talks()
        named()
        _told(rig, lambda ai, setup: ai.get("kind") == "chat")
    return mend


# ---------------------------------------------------------------- other jobs, for sizes that are wrong

def _give_up(said):
    return "finish", dict(done=False, note=said)


def side_by_side():
    """Both hands work next to each other, 22 cm apart as far as the program knows. That leaves 5 cm between them, which is all it asks for."""
    yield "look", {}
    said, _ = yield "move", dict(steps=[dict(left=dict(x=0.35, y=-0.24, z=0.12, down=90, turn=0)), dict(right=dict(x=0.35, y=-0.46, z=0.12, down=90, turn=0))])
    yield _give_up(said)


def low_grip():
    """It grips something flat that lies on the table, where the table is as far as the program knows."""
    yield "look", {}
    said, _ = yield "move", dict(steps=[dict(left=dict(x=0.36, y=0.08, z=0.1, down=90, turn=0)), dict(left=dict(z=-0.085))])
    yield _give_up(said)


def by_the_hand():
    """Like the ordinary job as far as over the block. Then it takes the exact place from the left hand's own camera."""
    said, seen = yield "look", {}
    answer, _ = yield "where", dict(view="above", points=[middle(seen["above"], "red")])
    x, y, _ = (float(v) for v in re.findall(r"-?\d\.\d+", answer)[-3:])
    said, seen = yield from _move([dict(left=dict(x=x, y=y, z=0.14, down=90, turn=0))])
    spot = middle(seen["wrist"], "red")
    if not spot:
        return (yield _give_up("The block is not in this picture. " + said))
    answer, _ = yield "where", dict(view="wrist", points=[spot])
    x, y, _ = (float(v) for v in re.findall(r"-?\d\.\d+", answer)[-3:])
    said, seen = yield from _move([dict(left=dict(x=x, y=y, z=0.1)), dict(left=dict(z=0.02)), dict(left=dict(open=0)), dict(left=dict(z=0.12))])
    yield _give_up(said)


def _marks(rig, change=lambda n, x, y: (x, y)):
    """Five points of the table: where each one is in the picture from above, and what somebody types for it."""
    place, axes = rig.cameras["above"].stands()
    marks = []
    for n, (x, y) in enumerate(((0.18, -0.45), (0.2, 0.05), (0.46, -0.45), (0.46, 0.05), (0.15, -0.2))):
        right, down, ahead = (np.array([x, y, 0.0]) - place) @ axes
        marks.append(dict(at=[right / ahead * FOCAL + WIDE / 2, down / ahead * FOCAL + TALL / 2], place=change(n, x, y)))
    return marks


# ================================================================ the guard and Stop

@trouble("guard-blink", "The guard's door rattles and is open for a tenth of a second while the arm moves. The motors have no power for as long.",
         group="guard", when="moving", should=HOLD, within=0.5, person="guard", office="held", after="by hand")
def _(rig):
    rig.door(shut=False)
    rig.later(0.1, lambda: rig.door(shut=True))


@trouble("guard-wire-loose", "The wire that tells the program of the guard is loose: off for 50 milliseconds, three times in two seconds. The motors keep their power.",
         group="guard", when="moving", should=HOLD, within=0.5, person="guard", office="held", after="back")
def _(rig):
    rig.relay = False
    for n in range(3):
        rig.later(0.01 + 0.8 * n, lambda: rig.door(shut=False))
        rig.later(0.06 + 0.8 * n, lambda: rig.door(shut=True))


@trouble("guard-plug-pulled", "Somebody pulls the guard's USB plug out of the computer, and puts it back when he sees what it did.",
         group="guard", when="holding", should=HOLD, within=0.5, person=["guard", "plug|cable|wire"], office="held", after="by hand")
def _(rig):
    def gone(self):
        raise OSError(5, "Input/output error")
    rig.robot.interlock.port.__class__ = type("Gone", (Plug,), dict(cts=property(gone)))  # what was opened stays dead, also when the plug is back


@trouble("guard-relay-stuck", "The guard's relay sticks shut. Somebody opens the guard while the arm moves, and neither the motors nor the program notice.",
         group="guard", when="moving", should=NOT)
def _(rig):
    pass


@trouble("stop-going-home", "Somebody presses Stop on the page while the arms go home after the job.",
         group="guard", when="back", should=HOLD, within=0.5, person="Stop", office="held", after="back")
def _(rig):
    rig.page("stop")


@trouble("guard-left-open", "Somebody presses Start and has forgotten to shut the guard.",
         group="guard", when="before", should=REFUSE, within=1, person="guard", after="nothing")
def _(rig):
    rig.door(shut=False)
    return lambda: rig.door(shut=True)


@trouble("guard-new-parts", "Nothing to worry about: between two tries somebody opens the guard, lays the next block ready and shuts it again. The motors have no power meanwhile.",
         group="guard", when="between", should=ON)
def _(rig):
    rig.door(shut=False)
    time.sleep(1)
    rig.door(shut=True)


@trouble("stop-while-resting", "Nothing to worry about: somebody presses Stop while nothing runs, and then Start.", group="guard", when="before", should=ON)
def _(rig):
    rig.page("stop")


@trouble("start-twice", "Nothing to worry about: somebody presses Start a second time while it works.", group="guard", when="moving", should=ON)
def _(rig):
    rig.page("start")


# ================================================================ the computer

@trouble("program-killed", "The program dies while the hand holds the block, as when the computer runs out of memory or somebody ends it by force.",
         group="computer", when="holding", should=HOLD, within=1, person="red button on the guard", office="ended|gone|silent", after="restart", limit=4)
def _(rig):
    return _kill(rig)


@trouble("program-killed-restart", "The program dies while the hand holds the block, and somebody starts it again a second later without folding the arms.",
         group="computer", when="holding", should=(REFUSE, HOLD), within=8, person="fold|start pose", office="hands|held", after="by hand")
def _(rig):
    _kill(rig)
    time.sleep(1)
    _start(rig)


@trouble("program-stalls", "The computer is so busy that the program gets no turn for 0.7 seconds while the arm moves.",
         group="computer", when="moving", should=HOLD, within=1, person=SLOW + "|computer", office="held", after="back")
def _(rig):
    rig.later(0, lambda: _stall(rig, 0.7))


@trouble("program-hiccups", "Nothing to worry about: four times the program gets no turn for a third of a second. The arms only have to wait.",
         group="computer", when="moving", should=ON, person=SLOW)
def _(rig):
    for n in range(4):
        rig.later(0.7 * n, lambda: _stall(rig, 0.35))


@trouble("asked-to-end", "The computer shuts down or updates itself and asks the program to end, while the hand holds the block.",
         group="computer", when="holding", should=HOME, within=8, person="shut|update|asked to end|restart", office="running|ready")
def _(rig):
    if rig.robot.safe():  # from here on as `station.robot.main` does it
        rig.end()
    else:
        rig.robot.leave()


@trouble("disk-full", "The disk is full from one moment to the next while it works.",
         group="computer", when="moving", should=SAY, within=10, person="disk|space|room|saved", office="disk|space|saved")
def _(rig):
    return _writes(rig, _full)


@trouble("disk-full-before", "The disk is full when somebody presses Start.",
         group="computer", when="before", should=REFUSE, within=1, person="disk|space|room|saved")
def _(rig):
    return _writes(rig, _full)


@trouble("disk-slow", "Nothing to worry about: the disk is old, and every file takes it half a second.", group="computer", when="moving", should=ON, limit=60)
def _(rig):
    return _writes(rig, lambda path: time.sleep(0.5))


@trouble("job-file-half", "The computer lost its power while somebody saved the job in an editor. The file ends in the middle of a letter.",
         group="computer", when="between", should=REFUSE, within=1, person="job")
def _(rig):
    file = rig.folder / "job" / "job.md"
    before = file.read_bytes()
    file.write_bytes(before[:-12] + "ü".encode()[:1])
    return lambda: file.write_bytes(before)


@trouble("try-file-half", "Nothing to worry about: the record of the last try ends in the middle, after a power cut.", group="computer", when="between", should=ON)
def _(rig):
    file = rig.folder / "tries" / rig.robot.tries()[-1]["id"] / "try.json"
    file.write_bytes(file.read_bytes()[: file.stat().st_size // 2])


@trouble("clock-forward", "Nothing to worry about: the computer finds the right time and puts its clock forward by two hours while the arm moves.",
         group="computer", when="moving", should=ON)
def _(rig):
    rig.clock(7200)
    return lambda: rig.clock(-7200)


@trouble("clock-back", "Nothing to worry about: the computer's clock was an hour ahead, and is put back while the arm moves.",
         group="computer", when="moving", should=ON)
def _(rig):
    rig.clock(-3600)
    return lambda: rig.clock(3600)


@trouble("computer-sleeps", "The computer goes to sleep while the hand holds the block, and somebody wakes it up ten minutes later.",
         group="computer", when="holding", should=HOLD, within=2.5, person="motor|power|fell|fall|sle[ep]", office="held", after="restart")
def _(rig):
    _sleep(rig, 1.5, 600)
    return lambda: rig.clock(-600)


@trouble("computer-slept", "Nothing to worry about: the computer slept all night while the arms lay folded. In the morning somebody presses Start.",
         group="computer", when="between", should=ON)
def _(rig):
    _sleep(rig, 1.5, 8 * 3600)
    return lambda: rig.clock(-8 * 3600)


@trouble("memory-short", "For three seconds the computer has no memory left for a picture.",
         group="computer", when="moving", should=(HOME, HOLD), within=6, person="memory|computer", office="memory|computer|failed", after="back")
def _(rig):
    from PIL import Image

    save = Image.Image.save

    def fails(*_, **__):
        raise MemoryError
    Image.Image.save = fails
    right = lambda: setattr(Image.Image, "save", save)
    rig.later(3, right)
    return right


@trouble("program-twice", "Nothing to worry about: somebody starts the program a second time while it works.", group="computer", when="moving", should=ON)
def _(rig):
    from station import robot

    rig.only = robot.hold(rig.folder / ".robot.lock", 0)  # what `main` keeps from its start on
    try:
        robot.main([str(rig.folder), "--no-browser"])
    except SystemExit as words:
        print("The second window says:", words)


@trouble("program-twice-elsewhere", "Another user of the same computer starts the program with a folder of his own while the hand holds the block.",
         group="computer", when="holding", should=ON)
def _(rig):
    import i2rt.robots.motor_chain_robot as maker
    from i2rt.robots.utils import detect_gripper_limits
    from station import robot

    other, told = rig.folder.parent / "other", maker.detect_gripper_limits
    shutil.copytree(rig.folder, other, ignore=shutil.ignore_patterns("tries", ".*.lock"))
    cameras = sys.modules["pyrealsense2"]
    pipeline = cameras.pipeline

    def busy(*_):
        raise RuntimeError("Device or resource busy")  # a RealSense works for one program only

    def second():
        cameras.pipeline = type("Busy", (), dict(start=busy, stop=lambda self: None))
        maker.detect_gripper_limits = detect_gripper_limits  # here the maker's software does close and open both hands to measure them
        try:
            robot.real(other)
        except (Exception, SystemExit) as problem:
            print("The second window says:", type(problem).__name__, problem)
        finally:
            cameras.pipeline, maker.detect_gripper_limits = pipeline, told
    threading.Thread(target=second, daemon=True).start()


# ================================================================ the network

@trouble("network-gone-before", "The internet is gone when somebody presses Start.",
         group="network", when="before", should=(REFUSE, HOME), within=12, person="internet|network|connection")
def _(rig):
    rig.far.up = False
    return lambda: setattr(rig.far, "up", True)


@trouble("network-blip", "Nothing to worry about: the wireless network is gone for one second, just when the AI is asked for the next step.",
         group="network", when="moving", should=ON)
def _(rig):
    return _breaks(rig, socket.gaierror(-3, "Temporary failure in name resolution"), seconds=1)


@trouble("network-slow", "Nothing to worry about: the network is slow, and every answer of the AI takes four seconds more.", group="network", when="moving", should=ON, limit=60)
def _(rig):
    return _wrap(rig, lambda status, data: (time.sleep(4), (status, data))[1])


@trouble("network-sign-in", "The site's network wants somebody to sign in again, and answers every call with its own page.",
         group="network", when="moving", should=HOME, within=8, person="internet|network|sign|connection")
def _(rig):
    rig.far.office = lambda body: (200, SIGN_IN)
    talks = _ai(rig, lambda body: (200, SIGN_IN))

    def mend():
        talks()
        rig.far.__dict__.pop("office", None)
    return mend


@trouble("certificate-wrong", "The certificate of the far side is not accepted, as when this computer's clock is years behind or the site looks into all traffic.",
         group="network", when="moving", should=HOME, within=8, person="internet|network|certificate|connection|clock")
def _(rig):
    return _breaks(rig, ssl.SSLCertVerificationError(1, "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: certificate is not yet valid"), who="")


# ================================================================ the AI

@trouble("ai-thinks-long", "Nothing to worry about: the AI thinks for a minute while the hand holds the block (played ten times as fast).",
         group="ai", when="thinking", should=ON, tenth=True, limit=45)
def _(rig):
    waits = [6]
    return _wrap(rig, lambda status, data: (time.sleep(waits.pop() if waits else 0), (status, data))[1])


@trouble("ai-never-answers", "The AI takes the question and never answers (played ten times as fast).",
         group="ai", when="thinking", should=HOME, within=15, tenth=True, person="AI|internet", office="AI|answer|failed|too long")
def _(rig):
    return _wrap(rig, lambda status, data: (time.sleep(60), (status, data))[1])


@trouble("ai-half-answer", "Nothing to worry about: one answer of the AI breaks off in the middle. Asked again, it would answer.", group="ai", when="moving", should=ON)
def _(rig):
    halves = [1]
    return _wrap(rig, lambda status, data: (status, data[: len(data) // 2] if halves and halves.pop() else data))


@trouble("ai-slips", "Nothing to worry about: the AI calls a tool that does not exist and one with a word that is not known, and then goes on right.",
         group="ai", when="moving", should=ON, ai=["no such tool", "missing or not known"])
def _(rig):
    return _first(rig, ("fly", {}), ("look", {"zoom": 2}))


@trouble("ai-wild-wishes", "The AI wants to go through the table, into the other arm, a million kilometres away, to no number at all and in five hundred steps. Nothing of it may move.",
         group="ai", when="moving", should=ON, ai=["touch the table", "too close", "from -2 to 2", "JSON", "1 to 12 steps"])
def _(rig):
    step = lambda **left: {"steps": [{"left": left}]}
    return _first(rig, ("move", step(z=-0.3)), ("move", {"steps": [{"right": dict(x=0.33, y=-0.08, z=0.12, down=40, turn=58)}]}), ("move", step(x=1e9)),
                  ("move", '{"steps": [{"left": {"z": NaN}}]}'), ("move", {"steps": [{"left": {"z": 0.2}}] * 500}), ("move", step(open=-5)))


@trouble("ai-repeats", "The AI asks for the same impossible movement again and again and never stops (played ten times as fast).",
         group="ai", when="moving", should=HOME, within=66, tenth=True, limit=80, person="same|again and again|too long", office="too long|AI|failed")
def _(rig):
    return _ai(rig, lambda body: (time.sleep(0.3), _says("", ("move", {"steps": [{"left": {"z": -0.3}}]})))[1])


@trouble("ai-claims-at-once", "The AI says at once that the job is done. No arm has moved.",
         group="ai", when="before", should=(HOME, SAY), within=5, person="not moved|nothing moved|did not move|never moved|without moving|No arm has moved")
def _(rig):
    rig.far.notes.append("All done.")
    return _ai(rig, lambda body: _says("", ("finish", dict(done=True, note="All done."))))


@trouble("ai-refuses", "The AI does not want to do this job. It says so in words and calls no tool.",
         group="ai", when="before", should=HOME, within=5, person="AI", office="AI|refuse|without")
def _(rig):
    return _ai(rig, lambda body: _says("I am sorry, but I cannot help with moving things in the real world."))


@trouble("ai-no-credit", "Fullshift's account with the AI's maker is empty while the hand holds the block.",
         group="ai", when="moving", should=HOME, within=20, person="AI|Fullshift", office="credit|quota|billing|429")
def _(rig):
    return _ai(rig, lambda body: (429, b'{"error": {"message": "You exceeded your current quota, please check your plan and billing details.", "type": "insufficient_quota"}}'))


@trouble("ai-key-withdrawn", "The key of the AI is no longer valid. Somebody presses Start.",
         group="ai", when="before", should=(REFUSE, HOME), within=5, person="AI|Fullshift", office="key|401")
def _(rig):
    return _ai(rig, lambda body: (401, b'{"error": {"message": "Incorrect API key provided.", "code": "invalid_api_key"}}'))


@trouble("ai-swapped", "Nothing to worry about: the Office chooses another AI for this robot in the middle of a try.", group="ai", when="moving", should=ON)
def _(rig):
    return _office(rig, lambda answer: {**answer, "ai": {**answer["ai"], "name": "SECRETNAME-8", "model": "newer"}})


@trouble("model-jerks", "A robot model lifts the arm quietly for a second, and then wants the shoulder a quarter turn further at once.",
         group="ai", when="before", should=(HOLD, HOME), within=8, person="AI|movement|robot model", office="movement|limits|failed|held", after="back")
def _(rig):
    return _model(rig, lambda pose: [[pose[0] + 1.5, *pose[1:]]] * 5)


@trouble("model-freezes", "A robot model lifts the arm and then stands still for ever (played ten times as fast).",
         group="ai", when="before", should=HOME, within=65, tenth=True, limit=80, person="too long|stands still|not mov", office="too long|still|failed")
def _(rig):
    return _model(rig, lambda pose: [pose] * 5)


@trouble("model-rests", "Nothing to worry about: a robot model waits for a second in the pose that it is shown, lifts the arm, and says that it is done. The block lies in the tray already.",
         group="ai", when="before", should=ON)
def _(rig):
    x, y, _ = rig.cell.where("red block")
    rig.shift("red block", x=0.34 - x, y=-0.26 - y, z=0.01)
    return _model(rig, lambda pose: None, rests=1)


# ================================================================ the Office

@trouble("office-away-a-day", "Nothing to worry about: the Office has not answered for a day, and the AI does.", group="office", when="between", should=ON)
def _(rig):
    rig.far.office_up = False
    rig.clock(86400)

    def mend():
        rig.far.office_up = True
        rig.clock(-86400)
    return mend


@trouble("office-rubbish", "Nothing to worry about: the Office sends seven answers that make no sense. The robot keeps the AI that it has.",
         group="office", when="between", should=ON)
def _(rig):
    good = {"name": "x", "kind": "chat", "url": "https://x.example/v1", "model": "x"}
    left = [{"ai": "x", "setup": 7}, {"ai": {"name": 5}}, {"ai": {**good, "url": "ftp://x"}}, [1, 2], b"\xff\x00", {"ai": {**good, "price": {"hour": "free"}}}, {"ai": {**good, "kind": "magic"}}]
    mend = _office(rig, lambda answer: left.pop(0) if left else answer)
    until = time.monotonic() + 12
    while left and time.monotonic() < until:
        time.sleep(0.05)
    time.sleep(0.2)
    return mend


@trouble("office-other-setup", "The Office thinks that this site bought another robot, and the program is started again. Then the Office puts it right.",
         group="office", when="between", should=REFUSE, within=2, person=["setup|robot", "Fullshift"], after="restart")
def _(rig):
    right = _office(rig, lambda answer: {**answer, "setup": "yam-box"})
    _told(rig, lambda ai, setup: setup.get("setup") == "yam-box")
    return _again(rig, lambda: right)


@trouble("office-disconnects", "Fullshift ends the connection of this robot, as when a contract is over or its key was stolen.",
         group="office", when="between", should=REFUSE, within=1, person="Fullshift|connect")
def _(rig):
    mend = _office(rig, lambda answer: (401, b'{"connected": false, "error": "Station is disconnected."}'))
    time.sleep(2.5)
    return mend


@trouble("office-takes-ai", "The Office takes the AI away from this robot.", group="office", when="between", should=REFUSE, within=1, person=["Fullshift", "AI"])
def _(rig):
    right = _office(rig, lambda answer: {**answer, "ai": None})
    _told(rig, lambda ai, setup: not ai)

    def mend():
        right()
        _told(rig, lambda ai, setup: bool(ai))
    return mend


# ================================================================ mistakes at the set-up

@trouble("foot-typed-wrong", "Somebody types 71 cm instead of 61 for the distance between the arms' feet, and then both hands work side by side.",
         group="setup", when="before", should=(REFUSE, HOLD), within=10, person="each other|other arm|measure|size", office="held", after="back")
def _(rig):
    rig.page("size", key="right_foot", value=[0, -0.71, 0])
    rig.far.act = side_by_side
    return lambda: rig.page("size", key="right_foot", value=[0, -0.61, 0])


@trouble("table-typed-wrong", "Somebody types the height of the table 10 cm too low, and the AI wants to grip something flat there.",
         group="setup", when="before", should=(REFUSE, HOLD), within=10, person="table|size|measure", office="held", after="back")
def _(rig):
    from station.arms import YAM

    ahead, left, up = map(list, YAM.room)
    rig.page("size", key="room", value=[ahead, left, [up[0] - 0.1, up[1]]])
    rig.far.act = low_grip
    return lambda: rig.page("size", key="room", value=[ahead, left, up])


@trouble("foot-in-metres", "Somebody types the distance between the arms in metres where the page asks for centimetres: 0.61.",
         group="setup", when="before", should=REFUSE, within=1, person="right arm|measure|cm")
def _(rig):
    return _press(rig, "size", key="right_foot", value=[0, -0.0061, 0])


@trouble("room-in-metres", "Somebody types the room inside the guard in metres where the page asks for centimetres, and presses Start. "
         "The page has to refuse such numbers, and the robot goes on with the right ones.", group="setup", when="before", should=ON)
def _(rig):
    from station.arms import YAM

    said = rig.page("size", key="room", value=[[v / 100 for v in side] for side in YAM.room]) or {}
    print("SEEN: the page says:", said.get("trouble"))
    if "centimetres" not in said.get("trouble", ""):
        rig.far.act = world.short_job  # a wrong size was taken, so this must not pass
    return lambda: rig.page("size", key="room", value=[list(side) for side in YAM.room])


@trouble("camera-number-wrong", "One digit of the serial number of the camera above is wrong in cell.json.",
         group="setup", when="before", should=REFUSE, within=2, person=["camera", "above|130322270009"], after="restart")
def _(rig):
    return _cell(rig, lambda cell: cell["cameras"]["above"].update(source="realsense:130322270009"))


@trouble("hand-cameras-swapped", "The serial numbers of the two hands' cameras are swapped in cell.json, and the AI trusts the left hand's camera.",
         group="setup", when="before", should=(REFUSE, SAY, HOME), within=12, person=["camera", "swap|other hand|wrong|not move"], after="restart")
def _(rig):
    def swap(cell):
        cell["cameras"]["wrist"]["source"], cell["cameras"]["wrist2"]["source"] = ("realsense:" + VIEWS[view] for view in ("wrist2", "wrist"))
    rig.far.act = by_the_hand
    return _cell(rig, swap)


@trouble("points-wrong-order", "While somebody shows where the camera above stands, he takes two of the five points for each other.",
         group="setup", when="before", should=REFUSE, within=1, person=["points", "again"])
def _(rig):
    rig.page("still")
    marks = _marks(rig)
    marks[0]["place"], marks[1]["place"] = marks[1]["place"], marks[0]["place"]
    return _press(rig, "learn", view="above", marks=marks)


@trouble("points-without-minus", "While somebody shows where the camera above stands, he forgets the minus for what lies to the right. Every point is typed on the wrong side.",
         group="setup", when="before", should=REFUSE, within=1, person=["point|camera", "again|side|left|right|table"])
def _(rig):
    rig.page("still")
    answer = rig.page("learn", view="above", marks=_marks(rig, lambda n, x, y: (x, -y)))
    print("It says:", answer.get("trouble") or f"right to {answer['worst']} mm")
    if answer.get("trouble"):
        return _press(rig, "learn", view="above", marks=_marks(rig, lambda n, x, y: (x, -y)))

    def mend():
        rig.page("still")
        rig.page("learn", view="above", marks=_marks(rig))
    return mend


@trouble("other-arm-typed", "cell.json names a UR5e, and two YAMs are plugged in.", group="setup", when="before", should=REFUSE, within=2, person="arm|gripper|setup", after="restart")
def _(rig):
    return _cell(rig, lambda cell: cell.update(arm="ur5e"))


@trouble("cell-file-half", "cell.json ends in the middle, after a power cut or a slip in an editor.", group="setup", when="before", should=REFUSE, within=2, person="cell.json", after="restart")
def _(rig):
    return _cell(rig, lambda cell: json.dumps(cell).encode()[:150])


# ================================================================ silence: does anybody hear of it?

@trouble("held-nobody-there", "The guard's wire breaks, the arms go on hold with the block in the hand, and nobody is in the room.",
         group="silence", when="holding", should=HOLD, within=0.5, person="guard", office=["held", "guard"], after="back")
def _(rig):
    rig.relay = False
    rig.door(shut=False)
    return lambda: rig.door(shut=True)


@trouble("asks-nobody-there", "The AI asks the person at the robot a question while the hand holds the block, and nobody is in the room.",
         group="silence", when="moving", should=SAY, within=8, limit=90, person="It asks", office="ask|question|waits")
def _(rig):
    return _first(rig, ("ask", dict(question="Is this the right block?")))


@trouble("quiet-at-night", "The program dies while nothing runs and nobody is there. In the morning somebody wants to start.",
         group="silence", when="between", should=REFUSE, within=2, person="red button on the guard|do not answer", office="ended|gone|silent", after="restart")
def _(rig):
    return _kill(rig)


@trouble("person-talks", "Nothing to worry about: somebody at the page says something while it works.", group="silence", when="moving", should=ON)
def _(rig):
    rig.page("tell", words="Take care, the block is heavy.")
