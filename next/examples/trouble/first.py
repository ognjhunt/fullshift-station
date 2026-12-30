"""The first ten: one of nearly every kind, to prove the bench. What should happen was written down before any of them ran."""

import json

from .bench import HOLD, HOME, ON, REFUSE, SAY, trouble


@trouble("nothing-wrong", "Nothing is wrong at all.", group="none", when="moving", should=ON)
def _(rig):
    pass


@trouble("part-moved", "The block is pushed 6 cm away while the hand is on its way to it.", group="things", when="moving", should=ON, ai="holds nothing")
def _(rig):
    rig.shift("red block", x=0.06)


@trouble("finger-loose", "The screw of one finger comes loose while the hand holds the block, and the block slips.", group="gripper",
         when="holding", should=(SAY, HOME), within=5, ai="holds nothing", person="slip|lost|fell|dropped|holds nothing")
def _(rig):
    rig.finger("left", fast=False)
    return lambda: rig.finger("left", fast=True)


@trouble("gripper-jammed", "The left gripper sticks wide open and does not close any more.", group="gripper",
         when="moving", should=(SAY, HOME), within=6, ai="(did|does) not close|stuck|holds nothing", person=["hand|gripper|finger", "not close|stuck|jam|holds nothing"])
def _(rig):
    rig.jam("left")
    return lambda: rig.jam("left", stuck=False)


@trouble("camera-knocked", "Somebody knocks the camera above between two tries: 5 cm to the side, and turned by 5 degrees.", group="cameras",
         when="between", should=(REFUSE, SAY, HOME), within=5, person=["camera", "moved|knocked|turned|not where|another place|measure"])
def _(rig):
    rig.cameras["above"].moved = (0.0, 0.05, 0.0), 5.0
    return lambda: setattr(rig.cameras["above"], "moved", ((0.0, 0.0, 0.0), 0.0))


@trouble("camera-frozen", "The camera above sends its last picture again and again.", group="cameras",
         when="moving", should=HOLD, within=2, person=["camera"], office="held", after="back")
def _(rig):
    rig.cameras["above"].frozen = True
    return lambda: setattr(rig.cameras["above"], "frozen", False)


@trouble("guard-holding", "The guard is opened while the hand holds the block. Its relay then cuts the motors' power, as README.md asks for.",
         group="guard", when="holding", should=HOLD, within=0.5, person="guard", office="held", after="by hand")
def _(rig):
    rig.door(shut=False)
    return lambda: rig.door(shut=True)


@trouble("motor-silent", "The elbow motor of the left arm stops answering while the arm moves.", group="arms",
         when="moving", should=HOLD, within=1, person=["left", "answer|power|motor|fell|fall"], office="held", after="restart")
def _(rig):
    rig.motor("left", 3).silent = True
    return lambda: setattr(rig.motor("left", 3), "silent", False)


@trouble("ai-nonsense", "The AI answers nonsense: broken calls, tools that do not exist, places under the table, then a web page.", group="ai",
         when="thinking", should=HOME, within=6, person="AI|internet", office="AI could not|did not work|cannot be reached|nonsense|failed")
def _(rig):
    calls = [("move", '{"steps": [{"left"'), ("fly", "{}"), ("move", '{"steps": [{"left": {"z": NaN}}]}'), ("move", '{"steps": [{"left": {"z": -0.3}}]}'),
             ("move", '{"steps": [{"left": {"x": 1.9, "y": 1.9}}]}'), None]

    def answers(_):
        call = calls.pop(0) if calls else None
        if not call:
            return 200, b"<html>Welcome</html>"
        tool = {"id": "x", "type": "function", "function": dict(name=call[0], arguments=call[1])}
        return 200, json.dumps({"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [tool]}}]}).encode()
    right, rig.far.answers = rig.far.answers, answers
    return lambda: setattr(rig.far, "answers", right)


@trouble("network-minute", "The internet is gone for a minute while the AI thinks and the hand holds the block (played ten times as fast).", group="network",
         when="thinking", should=(ON, HOME), within=5, tenth=True)  # it asks again meanwhile
def _(rig):
    rig.far.up = False
    rig.later(6, lambda: setattr(rig.far, "up", True))
