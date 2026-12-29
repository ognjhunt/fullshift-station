"""The arms and the camera layouts that Station can simulate, as descriptions.

`station.yam` checks distances and plans with what stands here, and `station.practice` simulates it. To them two
arms are always one model with the names of the YAM maker's own model of two: `left_base`, `left_joint1` to
`left_joint6` for the arm, `left_joint7` and `left_joint8` for its two fingers, `left_gripper`, `left_camera`,
`tcp_left` between the fingertips, and the same on the right.

Only the YAMs can be real arms so far. Any other arm here is for practice: Station has no driver for it.
"""

import os
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Arm:
    """One kind of arm, and how two of them stand in the practice cell. Angles in radians, places in metres."""

    name: str
    model: str  # in the package that `load` opens: of two arms from their maker, or of one arm, which is set up twice
    grippers: tuple  # the grippers there are for it. The name is part of what is approved
    joints: tuple  # its six joints from the foot to the hand, as the model of one arm calls them
    flange: str  # the place in that model where the hand goes
    ranges: tuple  # how far each joint may turn, or None for the whole way that the model allows
    foot: tuple  # the parts that stand on the table and may be near it
    stiff: tuple  # of the six drives: newton metres for each radian behind,
    damp: tuple  # for each radian a second,
    torque: tuple  # and at the most
    opening: float  # how far one finger moves, or None for the model's own
    lag: tuple  # how far each joint may trail in normal work
    stuck: tuple  # how far each may stay behind without moving, before it presses on something
    home: tuple  # the start pose: where it rests
    step: float  # the most a joint may turn from one setpoint to the next, 30 a second
    bends: tuple  # joints 2 to 6 of a few usual poses, where the search for a place begins
    right: tuple  # where the right arm stands, seen from the left one
    room: tuple  # the inside of the guard
    work: tuple  # where the things lie, compared with the YAMs' cell
    feel: str  # what an AI should know of it
    blocks: tuple = ()  # solid things that stand between or beside them, as `station.yam.Gap` takes them

    def load(self, gripper):
        """A new model of two of them, to be changed and compiled. Raises `Missing` without its package."""
        return _makers(self, gripper) if self.joints is None else _twice(self)


class Missing(ValueError):
    """The model of this arm is not on this computer. The message says what to do."""


YAM = Arm(
    name="I2RT YAM", model="yam_station_{}_d405", grippers=("linear_4310", "crank_4310"),
    joints=None, flange=None, ranges=None, foot=("base", "link1"),
    stiff=(80.0, 80.0, 80.0, 10.0, 10.0, 10.0),  # the maker's settings for the YAM (i2rt 1.4.11, yam_v1.yml)
    damp=(5.0, 5.0, 5.0, 1.5, 1.5, 1.5),
    torque=(27.0, 27.0, 27.0, 7.0, 7.0, 7.0),
    opening=None,
    # Soft arms: in 75 public runs (54,378 readings of two arms) the joints trailed by up to 0.13, 0.22, 0.21, 0.26,
    # 0.17 and 0.39 rad in normal work.
    lag=(0.3, 0.3, 0.3, 0.35, 0.5, 0.5),
    # A part of a kilogram leaves the soft wrist far behind, by the maker's own gains.
    stuck=(0.15, 0.15, 0.15, 0.3, 0.3, 0.3),
    home=(0, 0, 0, 0, 0, 0),  # folded back on their stops, where these arms rest without heating up
    step=0.08,
    bends=((1.2, 1.0, -0.6, 0, 0), (0.8, 1.6, 0.4, 0, 0), (2.0, 1.4, -0.9, 0, 0), (1.6, 0.6, 0.2, 0, 0)),
    right=(0, -0.61, 0), room=((-0.35, 0.75), (-1.0, 0.4), (0.0, 1.1)), work=(0, 0),
    feel="The arms are soft and a few millimetres off.",
)

# The same two arms on I2RT's ready-made box, with its lower camera. The maker's model leaves out the housing and the
# post between the arms, so their sizes here are guessed from its pictures. At a real box they have to be measured.
YAMBOX = replace(
    YAM, name="I2RT YAM Box", model="yambox_{}_d405_mf118", grippers=("linear_4310",),
    blocks=(("camera post", (-0.05, 0.0), (-0.335, -0.275), (0.0, 0.7)), ("housing", (-0.2, 0.0), (-0.5, -0.11), (0.0, 0.12))),
)

# Universal Robots sells the UR5e for work day after day, with a brake in every joint: without power it stays where
# it is. Here it is only simulated, by the model of Google DeepMind's MuJoCo Menagerie (BSD-3-Clause, from ROS
# Industrial's). The gains are that model's own and not measured, and the gripper is a simple one of our own.
UR5E = Arm(
    name="Universal Robots UR5e", model="universal_robots_ur5e", grippers=("ur5e_simple",),
    joints=("shoulder_pan_joint", "shoulder_lift_joint", "elbow_joint", "wrist_1_joint", "wrist_2_joint", "wrist_3_joint"),
    flange="attachment_site",
    # It can turn further. This keeps the elbow up and the wrist on one side, so that it never has to flip over.
    ranges=((-3.1, 3.1), (-2.9, 0.0), (0.2, 2.8), (-3.6, 1.2), (-2.9, -0.2), (-3.1, 3.1)),
    foot=("base", "link1"),
    stiff=(2000.0, 2000.0, 2000.0, 500.0, 500.0, 500.0),
    damp=(400.0, 400.0, 400.0, 100.0, 100.0, 100.0),
    torque=(150.0, 150.0, 150.0, 28.0, 28.0, 28.0),
    opening=0.0425,
    lag=(0.4, 0.4, 0.4, 0.4, 0.4, 0.4),  # with these gains it is a fifth of a second behind
    stuck=(0.03, 0.03, 0.03, 0.04, 0.04, 0.04),
    home=(0, -2.12, 2.05, -1.5, -1.57, 0),  # the hand 30 cm over the table, before its foot, and straight down
    step=0.06,
    bends=((-1.4, 1.8, -2.0, -1.57, 0), (-1.0, 1.4, -2.0, -1.57, 0), (-1.9, 2.3, -2.0, -1.57, 0), (-0.8, 0.9, -1.2, -1.57, 0)),
    right=(0, -0.9, 0), room=((-0.5, 1.0), (-1.4, 0.5), (0.0, 1.1)), work=(0.12, -0.13),
    feel="The arms are stiff: they do not give way when they press on something.",
)

ARMS = {"yam": YAM, "yambox": YAMBOX, "ur5e": UR5E}


def _makers(arm, gripper):
    try:
        import i2rt
        import mujoco
    except ImportError:
        raise Missing(f"For the {arm.name}: pip install i2rt==1.4.11") from None
    name = arm.model.format(gripper)
    return mujoco.MjSpec.from_file(os.path.join(os.path.dirname(i2rt.__file__), "robot_models", "station", name, name + ".xml"))


def _twice(arm):
    try:
        import mujoco
        import mujoco_menagerie
    except ImportError:
        raise Missing(f"For the {arm.name}: pip install mujoco-menagerie==2026.12.10") from None
    try:
        there = mujoco_menagerie.get(arm.model)
        there.path()  # the first time it comes over the internet, 3 MB
    except Exception as problem:
        raise Missing(f"The model of the {arm.name} could not be fetched ({type(problem).__name__}: {problem}).") from None
    both = mujoco.MjSpec()
    both.option.integrator = mujoco.mjtIntegrator.mjINT_IMPLICITFAST  # as in the model of one
    for side in ("left", "right"):
        one = there.spec(there.default_model)
        for part in (*one.actuators, *one.keys):
            one.delete(part)
        for n, name in enumerate(arm.joints, 1):
            joint = one.joint(name)
            joint.parent.name, joint.name, joint.range = f"link{n}", f"joint{n}", arm.ranges[n - 1]
        foot = one.body("link1").parent
        foot.name, foot.quat = "base", [1, 0, 0, 0]  # with its first joint at zero it reaches straight ahead
        foot.add_geom(type=mujoco.mjtGeom.mjGEOM_CYLINDER, size=[0.075, 0.05, 0], pos=[0, 0, 0.05], mass=0, group=3)
        both.worldbody.add_frame().attach_body(foot, side + "_", "")
        _hand(mujoco, both, side, both.site(f"{side}_{arm.flange}"), arm.opening)
    # A camera above the middle, that looks straight down with ahead on top, as the maker's model of two YAMs has one.
    both.worldbody.add_body(name="top_camera", pos=[0.45, arm.right[1] / 2, 1.2], quat=[0, 0.70710678, -0.70710678, 0])
    return both


def _hand(mujoco, spec, side, flange, opening):
    """A plain gripper of boxes, 16 cm long, and a camera beside it that looks at its fingertips."""
    box = mujoco.mjtGeom.mjGEOM_BOX
    grey, dark = [0.75, 0.76, 0.78, 1], [0.12, 0.12, 0.13, 1]
    hand = flange.parent.add_body(name=side + "_gripper", pos=flange.pos, quat=flange.quat)
    hand.add_geom(type=box, size=[0.05, 0.03, 0.045], pos=[0, 0, 0.045], mass=0.8, rgba=dark)
    hand.add_site(name="tcp_" + side, pos=[0, 0, 0.152])
    for n, way, name in ((7, 1, "left"), (8, -1, "right")):
        tip = hand.add_body(name=f"{side}_tip_{name}", pos=[0.006 * way, 0, 0.125])
        tip.add_joint(name=f"{side}_joint{n}", type=mujoco.mjtJoint.mjJNT_SLIDE, axis=[way, 0, 0], range=[0, opening])
        tip.add_geom(type=box, size=[0.006, 0.011, 0.035], mass=0.07, rgba=grey)
    eye = hand.add_body(name=side + "_camera", pos=[0, -0.075, 0.07], quat=[0.9763, -0.2164, 0, 0])
    eye.add_geom(type=box, size=[0.021, 0.021, 0.012], pos=[0, 0, -0.012], mass=0.06, rgba=dark)
    spec.add_exclude(bodyname1=side + "_base", bodyname2=side + "_link1")
    spec.add_exclude(bodyname1=side + "_link5", bodyname2=side + "_gripper")
    spec.add_exclude(bodyname1=side + "_gripper", bodyname2=side + "_camera")


# Where the cameras are. A view stands on a part of the model of the arms, or fixed in the cell: (its place, the point
# it looks at). The number is how many degrees it sees from top to bottom. Every layout has a camera above: the photos
# of the job and the last picture of a try come from it.
ABOVE = 'In the picture "above", up is ahead and left is left.'
LAYOUTS = {
    "wrists": dict(
        words=ABOVE + ' "wrist" is the camera on the left hand, "wrist2" the one on the right hand.',
        views={"above": ("top_camera", 58.0), "wrist": ("left_camera", 58.0), "wrist2": ("right_camera", 58.0)}),
    "above": dict(words=ABOVE + " It is the only camera.", views={"above": ("top_camera", 58.0)}),
    "side": dict(
        words=ABOVE + ' "side" stands at the left edge of the table and looks across it to the right: left is ahead there, up is up.',
        views={"above": ("top_camera", 58.0), "side": (((0.4, 0.75, 0.5), (0.4, -0.25, 0.03)), 58.0)}),
}
