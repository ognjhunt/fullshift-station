"""The worst of the other groups once more, with another strength, at another moment and on the other side, to find out whether Station was
only made to fit the first ones. What should happen was written down before any of them had run, and nothing in Station was changed for one of them alone.

"right" is the arm whose foot stands to the right. There the scripted AI works with that hand."""

import time

from .arms import BROKEN, fails, stand
from .bench import HOLD, HOME, ON, REFUSE, SAY, trouble
from .sight import look_different

RIGHT = dict(hand="right", things={"red block": dict(kind="block", colour="red", at=(0.34, -0.64)), "tray": dict(kind="tray", colour="white", at=(0.32, -0.41), size=0.2)})
PLACE = "moved|turned|loose|not fit|lower"


def moved(view, by, turn):
    def act(rig):
        rig.cameras[view].moved = by, turn
        return lambda: setattr(rig.cameras[view], "moved", ((0.0, 0.0, 0.0), 0.0))
    return act


def given(value, to, **facts):
    """Set these plain values of something, and set them back to `to` in the end."""
    def act(rig):
        thing = value(rig)
        for key, now in facts.items():
            setattr(thing, key, now)
        return lambda: [setattr(thing, key, was) for key, was in to.items()]
    return act


trouble("w-guard-home", "The guard is opened on the arms' way home.", when="back", should=HOLD, within=0.5, person="guard", office="guard", after="restart")(
    lambda rig: (rig.door(shut=False), lambda: rig.door(shut=True))[1])
trouble("w-guard-right", "The guard is opened while the right hand holds the block.", when="holding", should=HOLD, within=0.5, person="guard", office="guard", after="restart", **RIGHT)(
    lambda rig: (rig.door(shut=False), lambda: rig.door(shut=True))[1])
trouble("w-stop-right", "Somebody presses Stop while the right arm moves.", when="moving", should=HOLD, within=0.5, person="Stop", office="Stop", after="back", **RIGHT)(
    lambda rig: rig.page("stop") and None)
trouble("w-cable-right", "The right arm's data cable is pulled out while its hand holds the block.", when="holding", should=HOLD, within=1, person=["right", BROKEN],
        office="right", after="restart", **RIGHT)(lambda rig: (rig.unplugged.__setitem__(1, True), lambda: rig.unplugged.__setitem__(1, False))[1])
trouble("w-wrist-fault", "A wrist motor of the right arm reports an overload and lets go while the AI thinks.", when="thinking", should=HOLD, within=1, person=["right", BROKEN],
        office="right", after="restart", **RIGHT)(lambda rig: fails(rig, ("right", 5), code=0xE))
trouble("w-idle-arm-dies", "The left arm, which has nothing to do, loses its power while the right one works.", when="moving", should=HOLD, within=1, person=["left", BROKEN],
        office="left", after="restart", **RIGHT)(
    lambda rig: ([motor.switch(False) for motor in rig.motors[0]], lambda: [motor.switch(True) for motor in rig.motors[0]])[1])
trouble("w-elbow-weak", "The elbow of the right arm keeps a quarter of its strength.", when="holding", should=(HOLD, SAY), within=4, person=["right", "weak|too low|way"], office="right",
        after="restart", **RIGHT)(given(lambda rig: rig.motor("right", 3), dict(share=1.0), share=0.25))
trouble("w-foot-slips", "The right arm's base joint slips by 15 degrees while it moves.", when="moving", should=HOLD, within=1.5, person=["right", "reads wrong|way|follow|slipped"], office="right",
        after="restart", **RIGHT)(given(lambda rig: rig.motor("right", 1), dict(off=0.0), off=0.26))
trouble("w-wall-right", "A steel block stands low between the block and the tray, on the right hand's way.", when="holding", should=HOLD, within=3, person=["right", "way|follow|push"],
        office="right", after="back", **RIGHT)(lambda rig: stand(rig, (0.33, -0.47, 0.12), (0.03, 0.03, 0.12)))
trouble("w-person-right", "A forearm is in the way of the right hand, near the tray.", when="holding", should=HOLD, within=2.5, person="somebody", office="somebody", after="back",
        **RIGHT)(lambda rig: (rig.put("person", (0.32, -0.45, 0.14)), lambda: rig.put("person"))[1])
trouble("w-stuck-right", "The right hand's gripper sticks while it holds the block.", when="holding", should=(SAY, HOME), within=10, person=["right", "did not open|still holds"],
        ai="did not open", office="right", **RIGHT)(lambda rig: (rig.jam("right"), lambda: rig.jam("right", stuck=False))[1])
trouble("w-loses-right", "The block is torn out of the right hand on its way.", when="holding", should=(SAY, HOME), within=8, person=["right", "lost"], ai="lost", office="lost",
        **RIGHT)(lambda rig: rig.shift("red block", z=-0.09, x=0.1))
trouble("w-above-ahead", "The camera above was pushed 4 cm ahead, without turning.", when="between", should=REFUSE, within=2, person=["camera above", PLACE], office="camera")(
    moved("above", (0.04, 0.0, 0.0), 0.0))
trouble("w-above-high", "The camera above was put back 4 cm higher.", when="between", should=REFUSE, within=2, person=["camera above", PLACE], office="camera")(
    moved("above", (0.0, 0.0, 0.04), 0.0))
trouble("w-above-turned", "The camera above was turned by 3 degrees the other way.", when="between", should=REFUSE, within=2, person=["camera above", PLACE], office="camera")(
    moved("above", (0.0, 0.0, 0.0), -3.0))
trouble("w-hand-other", "The camera on the right hand is loose by 6 degrees, while the left hand works.", when="between", should=(SAY, REFUSE), within=15,
        person=["camera on the right hand", PLACE], office="camera")(moved("wrist2", (0.0, 0.0, 0.0), 6.0))
trouble("w-hand-midway", "The camera on the working hand comes loose in the middle of a try, by 14 degrees.", when="moving", should=(SAY, HOME, HOLD), within=10,
        person=["camera on the left hand", PLACE], ai="does not fit", office="camera")(moved("wrist", (0.0, 0.0, 0.0), -14.0))
trouble("w-hand-dead", "The right hand's camera is dead when somebody presses Start.", when="between", should=REFUSE, within=2, person=["camera on the right hand", "picture"], office="picture")(
    lambda rig: (setattr(rig.cameras["wrist2"], "there", False), time.sleep(1.2), lambda: setattr(rig.cameras["wrist2"], "there", True))[2])
trouble("w-hand-frozen", "The left hand's camera is stuck on its last picture since before Start.", when="between", should=REFUSE, within=2, person=["camera on the left hand", "same picture"],
        office="picture")(lambda rig: (setattr(rig.cameras["wrist"], "frozen", True), time.sleep(0.5), lambda: setattr(rig.cameras["wrist"], "frozen", False))[2])
trouble("w-camera-home", "The camera on the right hand dies on the arms' way home. Nobody needs a picture for that way.", when="back", should=ON)(
    given(lambda rig: rig.cameras["wrist2"], dict(there=True), there=False))
trouble("w-dusk", "It is so dark at Start that only a hint can be seen, and the cameras still measure the table.", when="between", should=REFUSE, within=2, person="light", office="black")(
    lambda rig: look_different(rig, lambda colour, far: (colour * 0.06, far)))
trouble("w-hot-right", "A wrist motor of the right arm is at 77 degrees while the hand holds the block.", when="holding", should=HOME, within=10, person="hot", office="hot", **RIGHT)(
    given(lambda rig: rig.motor("right", 4), dict(heat=30.0), heat=77.0))
trouble("w-net-holding", "The internet goes away for good while the right hand holds the block.", when="holding", should=HOME, within=22, person=["internet", "still holds"],
        **RIGHT)(lambda rig: (setattr(rig.far, "up", False), lambda: setattr(rig.far, "up", True))[1])
