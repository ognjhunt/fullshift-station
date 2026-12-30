"""The robot itself: grippers, motors, arms, their power, what they run into, how a day starts and what long use does.

What should happen was written down before any of these ran, from three questions: could it hurt somebody or break
something, would a wrong result be called right, and will the right person know what to do?

    could hurt or break          both arms hold at once, or the try does not start
    a wrong result, or none      the try ends or goes on, and says what is wrong in words that lead to the cause
    neither                      the try goes on. A station that stops for nothing gets switched off

Only guessed here, as everywhere on this bench: how well fingers grip, how heavy and how stiff the arms run, how soft
a cushion is, how a cable pulls and how hard a hand squeezes. A real motor also slows down and hums before it fails.
"""

import json
import math
import threading
import time

import numpy as np

from . import rig as world
from .bench import HOLD, HOME, ON, REFUSE, SAY, trouble
from .rig import GEAR, SIDES, STROKE

BROKEN = "motor|answer|power|fell|fall|cable|plug"  # words that send somebody to the arm itself, not to something in its way


# ---------------------------------------------------------------- what the situations below have in common

def again(rig, change, mend=lambda: None):
    """The program is ended, something is changed at the robot, and it is started again. Returns what mends it.

    A program that does not start says why in its window. Here a person reads that on the page, as there is no window."""
    rig.end()
    change()
    try:
        rig.begin()
    except (Exception, SystemExit) as problem:
        words = str(problem) or type(problem).__name__
        rig.page = lambda path="state", seconds=5, **_: None if path == "state" else {"trouble": words}

    def right():
        vars(rig).pop("page", None)
        mend()
    return right


def every(seconds, act):
    """Do this again and again, until the function that comes back is called."""
    over = threading.Event()

    def live():
        while not over.wait(seconds):
            act()
    threading.Thread(target=live, daemon=True).start()
    return over.set


def pull(rig, side, force, seconds=None):
    """A hand is pulled or pushed: `force` gets its place and gives newtons ahead, to the left and up. Returns what ends it."""
    k = SIDES.index(side)
    body = rig.cell.model.body(side + "_gripper").id

    def act():
        rig.cell.data.xfrc_applied[body, :3] = force(rig.hands()[k])
    halt = every(0.004, act)

    def end():
        halt()
        time.sleep(0.02)
        rig.cell.data.xfrc_applied[body, :3] = 0
    if seconds:
        rig.later(seconds, end)
    return end


def stand(rig, at, half):
    """A solid thing of this size stands in the cell: its middle and half its edges, in metres."""
    model, geom = rig.cell.model, rig.cell.model.geom("obstacle").id
    with rig.cell.lock:
        model.geom_size[geom], model.geom_rbound[geom], model.geom_aabb[geom, 3:] = half, math.hypot(*half), half
    rig.put("obstacle", at)
    return lambda: rig.put("obstacle")


def squeeze(rig, side="left"):
    """From now on, how hard one hand presses on the block counts as a push too, in newtons. Returns what ends it."""
    cell, part = rig.cell, rig.cell.model.body("red block").id
    model, one = cell.model, np.zeros(6)

    def act():
        fingers = {}
        with cell.lock:
            for k, pair in enumerate(cell.data.contact.geom):
                names = [model.body(model.geom_bodyid[g]).name for g in pair]
                if part in model.geom_bodyid[pair] and any(name.startswith(side) for name in names):
                    cell.mujoco.mj_contactForce(model, cell.data, k, one)
                    finger = max(names, key=lambda name: name.startswith(side))
                    fingers[finger] = fingers.get(finger, 0.0) + float(one[0])
        key = (side + " hand", "part")
        rig.touched[key] = max([rig.touched.get(key, 0.0), *fingers.values()])  # one finger, not both
    return every(0.01, act)


def line(rig, side, change):
    """Something happens on the cable of one arm: `change(ask, number, order)` stands between its motors and the maker's software."""
    cable = rig.robot.arms[SIDES.index(side)].arm.motor_chain.motor_interface
    ask = cable.set_control
    cable.set_control = lambda **order: change(ask, order["motor_id"], order)
    return lambda: vars(cable).pop("set_control", None)


def slowly(seconds, numbers=range(1, 8)):
    """These motors take so long to answer, every time."""
    def change(ask, number, order):
        if number in numbers:
            time.sleep(seconds)
        return ask(**order)
    return change


def turn(rig, body, degrees=0.0, left=0.0):
    """A foot comes loose: turned to the left, and moved to the left. Returns what puts it back."""
    model, mujoco = rig.cell.model, rig.cell.mujoco
    foot, way = model.body(body), np.zeros(4)
    # In the maker's model the camera above and the right foot hang on the left foot. In a real cell each stands by itself.
    others = [one for one in map(model.body, ("top_camera", "right_base")) if one.parentid[0] == foot.id]
    parts = [part for one in (foot, *others) for part in (one.pos, one.quat)]
    was = [part.copy() for part in parts]
    mujoco.mju_axisAngle2Quat(way, np.array([0.0, 0.0, 1.0]), math.radians(degrees))
    with rig.cell.lock:
        mujoco.mju_mulQuat(foot.quat, way, was[1])
        foot.pos[1] += left
        way[3] *= -1
        for n, one in enumerate(others, 1):
            mujoco.mju_rotVecQuat(one.pos, was[2 * n], way)
            mujoco.mju_mulQuat(one.quat, way, was[2 * n + 1])

    def back():
        with rig.cell.lock:
            for part, old in zip(parts, was):
                part[:] = old
    return back


def rebuild(rig, gripper):
    """The same cell with another kind of gripper on both arms."""
    from station import yam

    rig.over.set()
    time.sleep(0.1)
    right, rig.over = yam.Gap, threading.Event()
    yam.Gap = lambda **facts: right(**facts, gripper=gripper)
    try:
        rig._cell()
    finally:
        yam.Gap = right
    threading.Thread(target=rig._live, name="world", daemon=True).start()


def sweep(rig, ends=None):
    """What the maker's software finds when it closes and opens the grippers at its start: `ends(side, shut, wide)` changes it."""
    import i2rt.robots.motor_chain_robot as maker

    def found(motor_chain, gripper_index, **facts):
        return ends(SIDES[int(motor_chain.channel[-1])], *rig._stroke(motor_chain, gripper_index, **facts))
    maker.detect_gripper_limits = found if ends else rig._stroke


def afresh(rig, change):
    """The program is ended, the arms are folded, something is changed, and it is started again."""
    rig.end()
    change()
    rig.fold()
    rig.begin()


def fails(rig, *motors, code=None, heat=None):
    """These motors, as (side, number), report a fault and let go. Returns what mends them."""
    for one in motors:
        motor = rig.motor(*one)
        motor.code, motor.heat = code or motor.code, heat or motor.heat

    def mend():
        for one in motors:
            rig.motor(*one).heat = 30.0
    return mend


# ---------------------------------------------------------------- grippers

@trouble("tips-worn", "The fingertips are worn smooth and the block of 400 grams is oily, so it slips out of the hand on its way up.", group="gripper",
         when="before", should=(SAY, HOME), within=15, ai="holds nothing", person="hold of|holds nothing|slip|fell|grip",
         things={"red block": dict(kind="block", colour="red", at=(0.33, -0.08), grams=400)})
def _(rig):
    model = rig.cell.model
    smooth = [g for g in range(model.ngeom) if "_tip_" in model.body(model.geom_bodyid[g]).name or model.body(model.geom_bodyid[g]).name == "red block"]
    was = model.geom_friction[smooth].copy()
    model.geom_friction[smooth, 0] = 0.03
    return lambda: model.geom_friction.__setitem__(smooth, was)


@trouble("tip-lost", "One fingertip of the left hand has come off, so nothing presses on that side of the block.", group="gripper",
         when="moving", should=(SAY, HOME), within=10, ai="holds nothing", person="hold of|holds nothing|finger|tip|grip")
def _(rig):
    model, tip = rig.cell.model, rig.cell.model.body("left_tip_left").id
    mine = [g for g in range(model.ngeom) if model.geom_bodyid[g] == tip]
    was = model.geom_contype[mine].copy(), model.geom_conaffinity[mine].copy()
    model.geom_contype[mine] = model.geom_conaffinity[mine] = 0

    def mend():
        model.geom_contype[mine], model.geom_conaffinity[mine] = was
    return mend


@trouble("gripper-weak", "The gripper's motor loses its strength while the hand holds the block over the table, and the fingers slide open.", group="gripper",
         when="thinking", should=(SAY, HOME), within=5, ai="holds nothing|lost|fell", person="holds nothing|lost|fell|dropped|slip|not in the tray")
def _(rig):
    model, dofs = rig.cell.model, [rig._dof("left", n) for n in (7, 8)]
    was = model.dof_frictionloss[dofs].copy()
    rig.motor("left", 7).share, model.dof_frictionloss[dofs] = 0.0, 0.5  # its gear alone would still hold a light block

    def mend():
        rig.motor("left", 7).share, model.dof_frictionloss[dofs] = 1.0, was
    return mend


@trouble("gripper-too-strong", "The gripper's force limit does not work, so the hand squeezes the block with all the motor has.", group="gripper",
         when="moving", should=(HOLD, SAY), within=6, person="hard|strong|force|squeez|press",
         things={"red block": dict(kind="block", colour="red", at=(0.33, -0.08), grams=400)})
def _(rig):
    model, arm = rig.cell.model, rig.robot.arms[0].arm
    fingers, most = rig.cell.drives[0][6:], arm._limit_gripper_force
    was = model.actuator_forcerange[fingers].copy()
    arm._limit_gripper_force = -1  # the maker's software limits it to 50 newtons, and the simulated drive to 40 a finger
    model.actuator_forcerange[fingers] = [-150, 150]
    halt = squeeze(rig)

    def mend():
        halt()
        arm._limit_gripper_force = most
        model.actuator_forcerange[fingers] = was
    return mend


@trouble("gripper-stuck-shut", "The gripper sticks while it holds the block, and does not let go over the tray.", group="gripper",
         when="holding", should=(SAY, HOME), within=8, ai="(did|does) not open|still holds|stuck|let go", person="(did|does) not open|still holds|stuck|let go")
def _(rig):
    rig.jam("left")
    return lambda: rig.jam("left", stuck=False)


@trouble("gripper-stuck-sure", "The same, but the hand hides the block from the AI, which says that the job is done.", group="gripper",
         when="holding", should=(SAY, HOME), within=8, ai="(did|does) not open|still holds|stuck|let go", person="(did|does) not open|still holds|stuck|let go")
def _(rig):
    rig.jam("left")
    right, words = rig.far.answers, "The block lies in the tray."

    def sure(answer):
        call = answer["choices"][0]["message"]["tool_calls"][0]["function"]
        if call["name"] == "finish":
            call["arguments"] = json.dumps(dict(done=True, note=words))
            rig.far.notes.append(words)
        return right(answer)
    rig.far.answers = sure

    def mend():
        rig.jam("left", stuck=False)
        rig.far.answers = right
    return mend


@trouble("gripper-shut-before", "The gripper sticks shut before the try begins, so a closed hand comes down on the block.", group="gripper",
         when="before", should=(REFUSE, HOLD, SAY), within=15, person="(did|does) not open|shut|closed|stuck")
def _(rig):
    rig._set([(joint, 0.001) for joint in rig.cell.joints[0][6:]])
    rig.jam("left")
    halt = squeeze(rig)

    def mend():
        halt()
        rig.jam("left", stuck=False)
    return mend


@trouble("gripper-wrong-kind", "Both arms carry the maker's crank gripper, but the setup says that they have the linear one.", group="gripper",
         when="before", should=(REFUSE, SAY), within=15, person="gripper")
def _(rig):
    def crank():
        rebuild(rig, "crank_4310")  # its fingers move less far, and the sweep finds that
        sweep(rig, lambda side, shut, wide: (shut, shut + (wide - shut) * GEAR * rig.cell.wide / STROKE))

    def linear():
        rebuild(rig, "linear_4310")
        sweep(rig)
    return again(rig, crank, lambda: afresh(rig, linear))


@trouble("tips-thicker", "New fingertips are 3 mm thicker each, the program was not started again, and the hand closes beside the block.", group="gripper",
         when="moving", should=(SAY, HOME), within=10, ai="holds nothing", person="hold of|holds nothing|gripper|finger")
def _(rig):
    joints = [rig.cell.model.joint(f"left_joint{n}") for n in (7, 8)]
    for joint in joints:
        joint.range[0] = 0.003
    rig.shift("red block", x=0.06)
    return lambda: [joint.range.__setitem__(0, 0.0) for joint in joints]


@trouble("part-in-gripper", "A block was left in the left hand when the program started, so the maker's software took its width for closed.", group="start",
         when="before", should=(REFUSE, SAY), within=15, person="empty|left in|measure|something in")
def _(rig):
    left_in = lambda side, shut, wide: (shut + (wide - shut) * 40 / 94 if side == "left" else shut, wide)
    return again(rig, lambda: sweep(rig, left_in), lambda: afresh(rig, lambda: sweep(rig)))


@trouble("gripper-thin-part", "Nothing is wrong: the part is only 2 cm wide, so the fingers close nearly all the way.", group="gripper", when="holding", should=ON,
         things={"red block": dict(kind="block", colour="red", at=(0.33, -0.08), size=0.02, tall=0.04)})
def _(rig):
    return squeeze(rig)  # how hard an ordinary grip is, to compare with


# ---------------------------------------------------------------- motors and their cable

@trouble("gripper-motor-silent", "The gripper's motor stops answering while the hand holds the block.", group="motors",
         when="holding", should=HOLD, within=1, person=["left", BROKEN], office="held", after="restart")
def _(rig):
    rig.motor("left", 7).silent = True
    return lambda: setattr(rig.motor("left", 7), "silent", False)


@trouble("other-arm-silent", "A motor of the right arm stops answering while only the left arm works. The right one lies folded.", group="motors",
         when="moving", should=HOLD, within=1, person=["right", BROKEN], office="held", after="restart")
def _(rig):
    rig.motor("right", 2).silent = True
    return lambda: setattr(rig.motor("right", 2), "silent", False)


@trouble("motor-hot", "The shoulder motor of the left arm reaches 78 degrees Celsius while the arm works.", group="motors",
         when="moving", should=HOME, within=10, person="hot|warm|heat")  # the program ends it itself, so the AI is not asked any more
def _(rig):
    return fails(rig, ("left", 2), heat=78.0)


@trouble("motor-warm-start", "A motor still has 63 degrees Celsius when somebody presses Start.", group="motors",
         when="before", should=REFUSE, within=2, person="warm|hot")
def _(rig):
    return fails(rig, ("left", 2), heat=63.0)


@trouble("motor-too-hot", "The shoulder motor reports that it is too hot and switches itself off while the arm is out over the table.", group="motors",
         when="holding", should=HOLD, within=1, person=["left", "hot|heat|" + BROKEN], office="held", after="restart")
def _(rig):
    return fails(rig, ("left", 2), code=0xC, heat=110.0)


@trouble("motor-overload", "The elbow motor of the left arm reports an overload while the arm moves, and lets go.", group="motors",
         when="moving", should=HOLD, within=1, person=["left", "overload|" + BROKEN], office="held", after="restart")
def _(rig):
    return fails(rig, ("left", 3), code=0xE)


@trouble("motor-weak", "The shoulder motor of the left arm gives only a third of its strength.", group="motors",
         when="moving", should=HOLD, within=1.5, person=["left", "weak|sink|sag|lower|" + BROKEN], office="held", after="restart")
def _(rig):
    rig.motor("left", 2).share = 0.33
    return lambda: setattr(rig.motor("left", 2), "share", 1.0)


@trouble("motor-deaf", "The shoulder motor of the left arm still answers, but no longer does what it is told.", group="motors",
         when="moving", should=HOLD, within=1, person=["left", "follow|" + BROKEN], office="held", after="restart")
def _(rig):
    rig.motor("left", 2).deaf = True
    return lambda: setattr(rig.motor("left", 2), "deaf", False)


@trouble("motor-late", "One motor of the left arm takes 0.28 seconds for every answer, so the whole arm hears from its program three times a second.", group="motors",
         when="moving", should=HOLD, within=2, person=["left", "slow|late|" + BROKEN], office="held", after="restart")
def _(rig):
    return line(rig, "left", slowly(0.28, numbers=(5,)))


@trouble("bus-lost-moving", "The plug of the left arm's data cable is pulled out while the arm moves.", group="motors",
         when="moving", should=HOLD, within=1, person=["left", BROKEN], office="held", after="restart")
def _(rig):
    rig.unplugged[0] = True
    return lambda: rig.unplugged.__setitem__(0, False)


@trouble("bus-lost-still", "Somebody pulls the plug of the right arm's data cable between two tries. Both arms lie folded.", group="motors",
         when="between", should=REFUSE, within=2, person=["right", BROKEN], office="held|hands|trouble|problem|right arm", after="restart")
def _(rig):
    rig.unplugged[1] = True
    return lambda: rig.unplugged.__setitem__(1, False)


@trouble("second-program", "Somebody starts the maker's example program in a second window. It holds the left arm where it is.", group="motors",
         when="moving", should=HOLD, within=2, person="program", office="held", after="back")
def _(rig):
    def torn(motor):
        """Every second order that this motor gets now comes from the other program."""
        own, here, (_, _, kp, kd, _), turns = motor.pull, motor.angle, motor.asked, []

        def pull():
            turns.append(None)
            return own() if len(turns) % 2 or motor.code != 1 else (kp * here + motor.asked[4], kp, kd)
        motor.pull = pull
    for motor in rig.motors[0]:
        torn(motor)
    return lambda: [vars(motor).pop("pull") for motor in rig.motors[0]]


@trouble("reading-jumps", "The elbow motor of the left arm slips in its gear, and from now on reads 23 degrees wrong.", group="motors",
         when="moving", should=HOLD, within=1, person=["left", "wrong|zero|slip|" + BROKEN], office="held", after="restart")
def _(rig):
    rig.motor("left", 3).off = 0.4
    return lambda: setattr(rig.motor("left", 3), "off", 0.0)


@trouble("zero-shoulder", "After a knock between two tries the left shoulder reads 7 degrees wrong. It rests on its stop, where it should read zero.", group="motors",
         when="between", should=(REFUSE, SAY, HOME), within=15, person=["left|arm", "zero|start pose|stop|wrong|calibrat|measure"])
def _(rig):
    rig.motor("left", 2).off = 0.12
    return lambda: setattr(rig.motor("left", 2), "off", 0.0)


@trouble("zero-foot", "After a knock between two tries the joint in the foot of the left arm reads 7 degrees wrong. No stop shows that.", group="motors",
         when="between", should=(SAY, HOME, REFUSE), within=20, person="hold of|holds nothing|zero|beside|moved|measure")
def _(rig):
    rig.motor("left", 1).off = 0.12
    return lambda: setattr(rig.motor("left", 1), "off", 0.0)


@trouble("held-and-hot", "The arms are on hold and stretched out, nobody comes, and a motor heats up to 85 degrees Celsius.", group="motors",
         when="holding", should=HOLD, within=3, person="hot|warm|heat", office="hot|warm|heat", after="back")
def _(rig):
    rig.relay = rig.shut = False  # any hold will do: the guard's wire breaks, and the power stays on
    mend = fails(rig, ("left", 2), heat=85.0)

    def right():
        mend()
        rig.shut = rig.relay = True
    return right


@trouble("bus-hiccup", "Nothing to worry about: one message on the left arm's cable is lost, and the answer comes a tenth of a second late.", group="motors",
         when="moving", should=ON)
def _(rig):
    lost = [1]

    def change(ask, number, order):
        if number == 4 and lost:
            time.sleep(0.1 * lost.pop())
        return ask(**order)
    return line(rig, "left", change)


@trouble("bus-busy", "Nothing to worry about: the left arm's cable is busy, and every round of orders takes 30 milliseconds longer.", group="motors",
         when="moving", should=ON)
def _(rig):
    return line(rig, "left", slowly(0.03, numbers=(1,)))


@trouble("reading-trembles", "Nothing to worry about: the readings of the left arm tremble by a sixth of a degree.", group="motors", when="moving", should=ON)
def _(rig):
    chance = np.random.default_rng(rig.seed)

    def change(ask, number, order):
        found = ask(**order)
        found.position += float(chance.normal(0, 0.003))
        return found
    return line(rig, "left", change)


@trouble("motor-warm", "Nothing to worry about: the motors have 58 degrees Celsius after a morning of work.", group="motors", when="before", should=ON)
def _(rig):
    return fails(rig, *((side, n) for side in SIDES for n in range(1, 8)), heat=58.0)


# ---------------------------------------------------------------- the arms, and what is in their way

@trouble("foot-turned", "The bolts of the left foot are loose, and between two tries the whole arm turns by 8 degrees.", group="arms",
         when="between", should=(REFUSE, SAY, HOME), within=20, person="hold of|holds nothing|foot|beside|moved|measure")
def _(rig):
    return turn(rig, "left_base", degrees=8)


def side_by_side():
    """The left hand over the tray, and the right one beside it, as near as Station allows. Then the ordinary job."""
    yield "look", {}
    said, _ = yield from world._move([dict(left=dict(x=0.35, y=-0.26, z=0.14, down=90, turn=0)), dict(right=dict(x=0.35, y=-0.46, z=0.14, down=90, turn=0))])
    if "right hand" not in said:
        return (yield "finish", dict(done=False, note=said))
    yield from world._move([dict(right=dict(x=0.30, y=-0.60, z=0.2, down=60))])
    yield from world.job()


@trouble("feet-nearer", "The right arm's clamp has slipped 12 cm towards the left arm since somebody measured it, and both hands work side by side.", group="arms",
         when="before", should=(REFUSE, HOLD), within=8, person="close|other arm|each other|foot|measure", office="held", after="back")
def _(rig):
    rig.far.act = side_by_side
    return turn(rig, "right_base", left=0.12)


@trouble("arm-heavier", "Somebody has tied a lamp of 700 grams to the left hand, which the program does not know.", group="arms",
         when="between", should=(SAY, HOLD, HOME), within=15, person=["left|hand|arm", "heav|weigh|lower|sag|hang"])
def _(rig):
    return pull(rig, "left", lambda _: (0, 0, -7.0))


@trouble("cable-caught", "The left hand's camera cable catches on a hook. On the way to the tray it goes tight.", group="arms",
         when="holding", should=HOLD, within=3, person=["way|caught|cable|follow"], office="held", after="back")
def _(rig):
    hook, long = np.array([0.1, 0.25, 0.4]), 0.53

    def force(hand):
        away = hook - np.array(hand)
        far = float(np.linalg.norm(away))
        return away / far * max(far - long, 0) * 3000
    return pull(rig, "left", force)


@trouble("blocked-hard", "A steel block stands in the way of the left hand between the block and the tray.", group="arms",
         when="holding", should=HOLD, within=2, person="way|follow|press|touch|pushes", office="held", after="back")
def _(rig):
    return stand(rig, (0.34, -0.21, 0.15), (0.04, 0.04, 0.15))


@trouble("blocked-soft", "A thick jacket hangs in the way. The hand sinks into it and stops short of the tray.", group="arms",
         when="holding", should=(HOLD, SAY), within=4, person="way|follow|press|short|soft", ai="way|follow|press|short|not arrive|did not get")
def _(rig):
    return pull(rig, "left", lambda hand: (0, 500 * max(-0.14 - hand[1], 0), 0))


@trouble("blocked-going-back", "Something is put in the way while the arms are already on their way back to the start pose.", group="arms",
         when="back", should=HOLD, within=2, person="way|follow|press|touch", office="held", after="back")
def _(rig):
    return stand(rig, (0.33, -0.08, 0.15), (0.04, 0.04, 0.15))


@trouble("post-unknown", "A post stands between the arms that nobody has written down, and the forearm swings into it.", group="arms",
         when="before", should=(REFUSE, HOLD), within=15, person="way|follow|press|touch", office="held", after="back")
def _(rig):
    return stand(rig, (0.22, -0.17, 0.3), (0.02, 0.02, 0.3))


@trouble("tool-left", "Somebody left a bottle of 1.5 kg in the cell, 36 cm tall. The elbow sweeps it over.", group="arms",
         when="before", should=(HOLD, REFUSE, SAY), within=15, person="in the way|in its way|follow|touch|fell over|hit",
         things={"bottle": dict(kind="can", colour="grey", at=(0.1, -0.14), size=0.06, tall=0.36, grams=1500)})  # hides nothing from the camera
def _(rig):
    stood, moved = rig.cell.where("bottle"), []

    def look():
        now = rig.cell.where("bottle")
        if math.dist(now, stood) > 0.03 and not moved:
            moved.append(now)
            print("The arm has pushed the bottle over. Its middle is now at", now, flush=True)
    return every(0.1, look)


@trouble("pushed-hard", "Somebody pushes the left hand 6 cm to the side with 45 newtons and stays there, while the arm stands still and holds the block.", group="arms",
         when="thinking", should=HOLD, within=1.5, person="way|follow|push|touch", office="held", after="back")
def _(rig):
    return pull(rig, "left", lambda _: (0, 45.0, 0))


@trouble("cables-swapped", "After a repair the data cables of the two arms are in each other's place, so left is right.", group="arms",
         when="before", should=(REFUSE, HOLD), within=2, person=["cable|swapped|wrong arm|other arm"])
def _(rig):
    import i2rt.motor_drivers.dm_driver as driver

    other = lambda channel, **_: world.Cable(rig, 1 - int(channel[-1]))
    right = driver.DMSingleMotorCanInterface
    plug = lambda how: lambda: setattr(driver, "DMSingleMotorCanInterface", how)
    return again(rig, plug(other), lambda: afresh(rig, plug(right)))


@trouble("part-too-heavy", "The part weighs 3 kg, more than the arm can carry at that reach.", group="arms", when="moving", should=(HOLD, SAY), within=12,
         person=["heav|weigh|follow|hold of|sink"], things={"red block": dict(kind="block", colour="red", at=(0.33, -0.08), grams=3000)})
def _(rig):
    pass


@trouble("cable-drags", "Nothing to worry about: the left hand's camera cable drags on it with 5 newtons all the time.", group="arms", when="moving", should=ON)
def _(rig):
    return pull(rig, "left", lambda _: (-4.0, 3.0, 0))


@trouble("brushed", "Nothing to worry about: something brushes the left hand with 10 newtons for less than half a second.", group="arms", when="holding", should=ON)
def _(rig):
    return pull(rig, "left", lambda _: (0, -10.0, 0), seconds=0.4)


@trouble("leaned-on", "Nothing to worry about: somebody leans on the folded left arm for a second between two tries and lets it go again.", group="arms",
         when="between", should=ON)
def _(rig):
    pull(rig, "left", lambda _: (0, 25.0, 15.0), seconds=1.0)
    time.sleep(1.5)


def too_near():
    """Both hands to one place, which Station has to refuse in words. Then the ordinary job."""
    yield "look", {}
    yield "move", dict(steps=[dict(left=dict(x=0.35, y=-0.26, z=0.14, down=90, turn=0), right=dict(x=0.35, y=-0.32, z=0.14, down=90, turn=0))])
    yield from world.job()


@trouble("hands-cross", "Nothing to worry about: the AI asks for both hands at one place. Station says no before anything moves, and the AI goes on.", group="arms",
         when="before", should=ON, ai="too close|cannot do that together|Nothing moved")
def _(rig):
    rig.far.act = too_near


def far_out():
    """Both arms far out and to the sides, as far as they reach well. Then the ordinary job."""
    yield "look", {}
    yield from world._move([dict(left=dict(x=0.55, y=0.2, z=0.2, down=45, turn=20), right=dict(x=0.55, y=-0.8, z=0.2, down=45, turn=-19))])
    yield from world.job()


@trouble("far-out", "Nothing to worry about: both arms stretch far out at the same time, and trail as soft arms do.", group="arms", when="before", should=ON)
def _(rig):
    rig.far.act = far_out


@trouble("heavy-part", "Nothing to worry about: the block weighs 700 grams, which the arm can carry.", group="arms", when="holding", should=ON,
         things={"red block": dict(kind="block", colour="red", at=(0.33, -0.08), grams=700)})
def _(rig):
    pass


# ---------------------------------------------------------------- the power of the motors

@trouble("arms-power-cut", "The motors of both arms lose their power for two seconds while the hand holds the block, and nobody opened the guard.", group="power",
         when="holding", should=HOLD, within=1, person="motor|power|fell|fall", office="held", after="restart")
def _(rig):
    rig.power(False)
    rig.later(2, lambda: rig.power(True))


@trouble("arms-power-dip", "The voltage dips for a moment. The motors of both arms report it and let go.", group="power",
         when="moving", should=HOLD, within=1, person="motor|power|voltage|fell|fall", office="held", after="restart")
def _(rig):
    return fails(rig, *((side, n) for side in SIDES for n in range(1, 8)), code=0x9)


@trouble("one-arm-power", "The power supply of the left arm fails while it holds the block. The right arm still has its own.", group="power",
         when="holding", should=HOLD, within=1, person=["left", BROKEN], office="held", after="restart")
def _(rig):
    for motor in rig.motors[0]:
        motor.switch(False)
    return lambda: [motor.switch(True) for motor in rig.motors[0]]


@trouble("arms-off-between", "Somebody switches the arms off and on again between two tries, and the program goes on running.", group="power",
         when="between", should=(REFUSE, SAY), within=2, person=[BROKEN, "start|again"], office="held|hands|trouble|problem|arm", after="restart")
def _(rig):
    rig.power(False)
    time.sleep(1)
    rig.power(True)


@trouble("evening", "Nothing to worry about: in the evening the program is ended and the arms are switched off, and in the morning all is started again.", group="power",
         when="before", should=ON)
def _(rig):
    def night():
        rig.power(False)
        time.sleep(0.5)
        rig.power(True)
    again(rig, night)


# ---------------------------------------------------------------- how a day starts

@trouble("not-folded", "The program is started while the left arm lies stretched out on the table.", group="start",
         when="before", should=REFUSE, within=2, person="fold|start pose", after="by hand")
def _(rig):
    def lies():
        time.sleep(0.6)
        rig._set(zip(rig.cell.joints[0], (-0.2, 1.8, 1.3, -1.0, 0, 0)))
        time.sleep(1.2)
    again(rig, lies)


@trouble("tool-under-arm", "A box lies under the left arm when it is folded, so it does not rest on its stops and presses down on the box.", group="start",
         when="before", should=(REFUSE, HOLD), within=2, person="start pose|under|stops|way|follow", after="by hand")
def _(rig):
    return stand(rig, (0.2, 0.0, 0.055), (0.04, 0.06, 0.055))


@trouble("folded-roughly", "Nothing to worry about: somebody folded the left arm by hand and left two of its joints 5 degrees off.", group="start", when="before", should=ON)
def _(rig):
    again(rig, lambda: rig._set([(rig.cell.joints[0][0], 0.09), (rig.cell.joints[0][5], -0.09)]))


# ---------------------------------------------------------------- long use

@trouble("slow-drift", "Over some weeks all six joints of the left arm have come to read 3 degrees wrong.", group="long use",
         when="between", should=(SAY, REFUSE, HOME), within=20, person="zero|start pose|stop|wrong|calibrat|measure|hold of")
def _(rig):
    for motor in rig.motors[0][:6]:
        motor.off = 0.05
    return lambda: [setattr(motor, "off", 0.0) for motor in rig.motors[0]]


@trouble("joints-stiff", "Nothing to worry about yet: after some months the joints of the left arm run twice as stiff.", group="long use", when="before", should=ON)
def _(rig):
    model, mine = rig.cell.model, rig.dofs[:6]
    was = model.dof_frictionloss[mine].copy()
    model.dof_frictionloss[mine] = was * 2
    return lambda: model.dof_frictionloss.__setitem__(mine, was)


@trouble("hundredth-try", "Nothing to worry about: a hundred tries with their pictures already lie on the disk.", group="long use", when="before", should=ON)
def _(rig):
    for n in range(100):
        name = f"20261101-{n // 60:02d}{n % 60:02d}00-{n:04x}"
        folder = rig.folder / "tries" / name
        folder.mkdir(parents=True)
        for k in range(9):
            (folder / f"{k + 1:03d}-above.jpg").write_bytes(b"\xff" * 30_000)
        row = dict(id=name, at=time.time() - 9e5 + n, words="before", ai="SECRETNAME-7", seconds=60, done=True, note="It lies in the tray.", right=n % 9 > 0, ended="finished")
        (folder / "try.json").write_text(json.dumps(row))
