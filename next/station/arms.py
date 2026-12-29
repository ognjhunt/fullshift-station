"""The arms that Station can simulate, as descriptions.

`station.yam` checks distances and plans with what stands here, and `station.practice` simulates it. To them two
arms are always one model with the names of the YAM maker's own model of two: `left_base`, `left_joint1` to
`left_joint6` for the arm, `left_joint7` and `left_joint8` for its two fingers, `left_gripper`, `left_camera`,
`tcp_left` between the fingertips, and the same on the right.

Only the YAMs can be real arms so far. Any other arm here is for practice: Station has no driver for it.
"""

import os
from dataclasses import dataclass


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

    def load(self, gripper):
        """A new model of two of them, to be changed and compiled. Raises `Missing` without its package."""
        return _makers(self, gripper)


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

ARMS = {"yam": YAM}


def _makers(arm, gripper):
    try:
        import i2rt
        import mujoco
    except ImportError:
        raise Missing(f"For the {arm.name}: pip install i2rt==1.4.11") from None
    name = arm.model.format(gripper)
    return mujoco.MjSpec.from_file(os.path.join(os.path.dirname(i2rt.__file__), "robot_models", "station", name, name + ".xml"))
