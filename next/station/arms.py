"""The arms and the camera layouts that Station can simulate, as descriptions.

`station.yam` checks distances and plans with what stands here, and `station.practice` simulates it. To them two
arms are always one model with the names of the YAM maker's own model of two: `left_base`, `left_joint1` to
`left_joint6` for the arm, `left_joint7` and `left_joint8` for its two fingers, `left_gripper`, `left_camera`,
`tcp_left` between the fingertips, and the same on the right. An arm of five or seven joints counts on in the same way.

Only the YAMs can be real arms so far. Any other arm here is for practice: Station has no driver for it. An arm with its
own gripper in its model keeps that one, and any other gets a plain one of boxes. No model is part of Station: each comes
from its maker's or Google DeepMind's package, with the licence that stands beside it here.
"""

import os
from dataclasses import dataclass, replace


class Row:
    """Which value is which in one row for two arms: the joints of the left arm, its gripper, then the same of the right."""

    def __init__(self, joints=6):
        each = joints + 1
        self.joints, self.size = joints, 2 * each
        self.arms = slice(0, each), slice(each, 2 * each)  # an arm with its gripper
        self.turns = slice(0, joints), slice(each, each + joints)  # only its joints
        self.grippers = joints, each + joints
        self.wrists = 3, each + 3  # the fourth joint, which hangs down in a loose, folded YAM
        self.every = tuple(k for k in range(2 * each) if k not in self.grippers)


@dataclass(frozen=True)
class Arm:
    """One kind of arm, and how two of them stand in the practice cell. Angles in radians, places in metres."""

    name: str
    model: str  # in the package that `load` opens: of two arms from their maker, or of one arm, which is set up twice.
    #             After a slash, which of the models that the package has of this arm
    grippers: tuple  # the grippers there are for it. The name is part of what is approved
    joints: tuple  # its five, six or seven joints from the foot to the hand, as the model of one arm calls them
    flange: str  # the place in that model where a plain gripper of ours goes, or None for an arm with its own
    ranges: tuple  # how far each joint may turn, or None for all that the model allows
    foot: tuple  # the parts that stand on the table and may be near it
    stiff: tuple  # of the drives: newton metres for each radian behind,
    damp: tuple  # for each radian a second,
    torque: tuple  # and at the most
    opening: float  # how far one finger moves, or None for the model's own
    lag: tuple  # how far each joint may trail in normal work
    stuck: tuple  # how far each may stay behind without moving, before it presses on something
    home: tuple  # the start pose: where it rests. It says how many joints there are
    step: float  # the most a joint may turn from one setpoint to the next, 30 a second
    bends: tuple  # joints 2 to the last of a few usual poses, where the search for a place begins
    right: tuple  # where the right arm stands, seen from the left one
    room: tuple  # the inside of the guard
    work: tuple  # where the things lie, compared with the YAMs' cell
    feel: str  # what an AI should know of it
    blocks: tuple = ()  # solid things that stand between or beside them, as `station.yam.Gap` takes them
    turn: float = 0  # how far the right arm is turned to the left, in degrees
    above: tuple = None  # the camera above: its place and the point it looks at, or None for straight down on the middle
    # For an arm that brings its own gripper with two fingers that slide. All three are seen from the part that its fingers slide in.
    fingers: tuple = ()  # its two finger joints: (what the model calls it, where it is closed, where it is open)
    tip: tuple = None  # the point between the fingertips, straight ahead
    eye: tuple = None  # the camera on the hand: its place and the point it looks at
    shut: float = 0  # how far apart the fingertips still are when it is closed
    size: float = 0.04  # how wide the things to practise with are, so that they fit between the fingers
    alone: bool = False  # one arm, with nothing in the place of the right one
    cameras: str = "wrists"  # the layout that usually goes with it, from `LAYOUTS`
    # Of seven joints: the one, counted from 0, that stays as in the start pose. The six others then have one answer
    # for each place and not endlessly many, so the elbow stays up and never creeps from move to move.
    still: int = None
    tilts: tuple = None  # how the left and the right foot are turned on a common mount, as quaternions. `bends` are then all joints
    pan: float = 0.0  # how far ahead of the middle of its foot the first joint turns
    grip: tuple = None  # how the hand sits on the flange, where that is not straight
    stand: tuple = (0.075, 0.05)  # radius and half the height of its foot, or None where the model has one that is solid
    hang: float = 0.0  # how much further its loose fourth joint may hang from the start pose than the others, in radians
    jaw: float = None  # of a hinged gripper with one finger that moves: how far its tip opens. The hinge is one more drive

    @property
    def row(self):
        return Row(len(self.home))

    @property
    def middle(self):
        """How far to the left the middle of its table is."""
        return 0 if self.alone else self.right[1] / 2

    @property
    def start(self):
        """The start pose of both arms, with open hands."""
        return (*self.home, 1.0, *self.mirror(self.home), 1.0)

    def mirror(self, joints):
        """What the right arm has to do for the same pose. On a common mount it is the left one in a mirror, where every
        other joint turns the other way."""
        return tuple(-x if self.tilts and n % 2 == 0 else x for n, x in enumerate(joints))

    @property
    def tips(self):
        """How many fingers of a hand move, each with its own joint."""
        return 1 if self.jaw else 2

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
    hang=0.1,  # by the maker's model the wrist of a loose, folded arm comes to rest 0.25 rad below its start pose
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

# More arms to practise with, most of them because benchmarks use them: simulated only, with the models of Google DeepMind's
# MuJoCo Menagerie, which stay in its package. None of these numbers was measured on a real arm by us. The gains, the ranges and the gripper
# are those of the model. `lag` is about twice what the simulated arms trailed, or more. `stuck`, the insides of the
# guards, the places of the things and, where no link says otherwise, those of the cameras are guesses.
#
# Not here: the Hiwonder NexArm of AA-Robotics (https://artificialanalysis.ai/articles/aa-robotics), which nobody has
# described yet, and the UFACTORY xArm 6, of which that package has no model.

# AgileX PiPER (MIT). RoboSynChallenge (https://arxiv.org/abs/2608.12416) uses two of them, and so does RoboDojo's real board
# (https://robodojo-benchmark.com), on the stand on which it also has two ARX X5, inside a frame of 1.5 by 1.5 m. In numbers
# RoboDojo only gives the simulated pair of X5: the feet 60 cm apart and the camera 4 cm before them, 54 cm up, leaning 30
# degrees ahead. Its lens sees 71 degrees from top to bottom, ours 58. Taking the same places for the PiPER is a guess.
# https://github.com/RoboDojo-Benchmark/RoboDojo/blob/c178b38/env_cfg/robot/dual_x5.yml and .../env_cfg/camera/camera_config.yml
PIPER = Arm(
    name="AgileX PiPER", model="agilex_piper", grippers=("piper",),
    joints=("joint1", "joint2", "joint3", "joint4", "joint5", "joint6"), flange=None, ranges=None, foot=("base", "link1"), stand=None,
    stiff=(80.0, 80.0, 80.0, 40.0, 10.0, 10.0),
    damp=(5.0, 5.0, 5.0, 5.0, 1.5, 1.5),
    torque=(100.0, 100.0, 100.0, 100.0, 100.0, 100.0),
    opening=None,
    lag=(0.3, 0.3, 0.3, 0.35, 0.5, 0.5),  # soft at the wrist, like the YAM
    stuck=(0.15, 0.15, 0.15, 0.2, 0.3, 0.3),
    home=(0, 0, 0, 0, 0, 0),  # folded back, the hand level and 21 cm up
    step=0.06,
    bends=((1.8, -1.0, 0, 0.8, 0), (1.5, -0.6, 0, 0.7, 0), (2.1, -1.5, 0, 1.0, 0), (1.8, -1.0, 0, 0.3, 0)),
    right=(0, -0.6, 0), room=((-0.4, 1.1), (-1.05, 0.45), (0.0, 1.3)), work=(-0.1, -0.05),
    feel="The arms are soft and a few millimetres off. A hand can point straight down only within 30 cm of its foot, and there "
         "not higher than 12 cm. Everywhere else use down 60.",
    above=((0.04, -0.3, 0.543), (0.353, -0.3, 0)),
    fingers=(("joint7", 0, 0.035), ("joint8", 0, -0.035)), tip=(0, 0, 0.127),
    eye=((-0.07, 0, 0.04), (0, 0, 0.19)),  # a guess: the model has no camera
)

# ARX L5 (BSD-3-Clause, from its maker). RoboDojo uses its sister, the X5, of which the package has no model. Joint by joint
# the two differ by less than a centimetre, by https://github.com/real-stanford/arx5-sdk/tree/main/models. The feet, the
# camera above and the start pose are those of RoboDojo's simulated X5. Where the camera on the hand is comes from the model.
ARX = replace(
    PIPER, name="ARX L5", model="arx_l5", grippers=("arx_l5",), work=(-0.05, -0.08),
    bends=((1.7, 1.1, -0.9, 0, 0), (1.4, 0.7, -0.9, 0, 0), (2.1, 1.6, -1.1, 0, 0), (1.7, 1.0, -0.4, 0, 0)),
    feel="The arms are soft and a few millimetres off.",
    fingers=(("joint7", 0, 0.044), ("joint8", 0, -0.044)), tip=(0.148, 0, 0), eye=((0.0475, 0, 0.075), (0.195, 0, 0)),
)

# ALOHA 2 (BSD-3-Clause, by Trossen Robotics and Google DeepMind, who fitted the gains to a real one): two ViperX 300 S face
# to face. Where the feet and the cameras are is from its scene.xml, there with the feet 2 cm over the table:
# https://github.com/google-deepmind/mujoco_menagerie/tree/main/aloha. The camera above leans to the left, and its picture
# is turned by a quarter here, so that ahead is up as with every other arm. The start pose is that of the first ALOHA:
# https://github.com/tonyzhaozh/act/blob/main/constants.py. Google DeepMind's tasks for this robot to learn and be tested with
# are in https://github.com/google-deepmind/aloha_sim. The "ALOHA" of other benchmarks is often another robot: RoboChallenge's
# is a Cobot Magic (https://arxiv.org/abs/2510.17950), with both arms on one side.
ALOHA = Arm(
    name="ALOHA 2", model="aloha", grippers=("aloha",),
    joints=("left/waist", "left/shoulder", "left/elbow", "left/forearm_roll", "left/wrist_angle", "left/wrist_rotate"),
    flange=None,
    ranges=((-3.1, 3.1), (-1.85, 1.25), (-1.76, 1.6), (-1.7, 1.7), (-1.86, 2.23), (-3.1, 3.1)),  # the forearm never rolls over
    foot=("base", "link1"), stand=None,
    stiff=(43.0, 265.0, 227.0, 78.0, 37.0, 10.4),
    damp=(0.0, 0.0, 0.0, 0.0, 0.0, 0.0),  # it is in the joints of the model
    torque=(35.0, 144.0, 59.0, 22.0, 35.0, 35.0),
    opening=None,
    lag=(0.35, 0.25, 0.25, 0.25, 0.45, 0.3),
    stuck=(0.1, 0.06, 0.06, 0.1, 0.12, 0.15),
    home=(0, -0.96, 1.16, 0, -0.3, 0),
    step=0.05,
    bends=((0.0, 0.7, 0, 0.9, 0), (-0.3, 1.0, 0, 0.8, 0), (0.3, 0.3, 0, 1.0, 0), (0.0, 0.7, 0, 0.3, 0)),
    right=(0.938, 0, 0), turn=180, room=((-0.3, 1.24), (-0.6, 0.6), (0.0, 1.3)), work=(0.09, 0.08),
    feel="The arms are a few millimetres off. They face each other: the right one stands at the far end and reaches back "
         "towards the left one. Turn 180 points its hand at the left arm.",
    above=((0.469, -0.285, 1.005), (0.469, 0.184, 0)),
    # Closed is where the fingertips of the model meet, and open where a real gripper stops, by the notes in the model.
    fingers=(("left/left_finger", 0.0078, 0.037), ("left/right_finger", 0.0078, 0.037)), tip=(0, 0, 0.103),
    eye=((0, -0.0825, -0.0096), (0, 0, 0.167)),
)

# UFACTORY Lite 6 (BSD-3-Clause, from its maker's), with the Gripper Lite and its fingers set wide. A real one is switched:
# it is open or closed and nothing between, and closes with 5 N (https://docs.lite6.ufactory.cc/9.technical_specifications.html),
# far less than here. No benchmark was found that says how two UFACTORY arms stand: the 60 cm between the feet and all
# cameras are guesses.
LITE6 = Arm(
    name="UFACTORY Lite 6", model="ufactory_lite6/lite6_gripper_wide", grippers=("lite6_wide",),
    joints=("joint1", "joint2", "joint3", "joint4", "joint5", "joint6"), flange=None,
    ranges=((-3.1, 3.1), (-2.6, 2.6), (0.0, 3.1), (-1.7, 1.7), (-2.1, 2.1), (-3.1, 3.1)),  # it can turn further, and never has to
    foot=("base", "link1"), stand=None,
    stiff=(2000.0, 2000.0, 2000.0, 2000.0, 2000.0, 2000.0),
    damp=(200.0, 200.0, 200.0, 200.0, 200.0, 200.0),
    torque=(50.0, 50.0, 32.0, 32.0, 32.0, 20.0),
    opening=None,
    lag=(0.3, 0.3, 0.3, 0.3, 0.3, 0.3),
    stuck=(0.03, 0.03, 0.03, 0.03, 0.03, 0.03),
    home=(0, 0, 1.57, 0, 1.57, 0),  # the hand 40 cm over the table, before its foot, and straight down
    step=0.06,
    bends=((1.0, 1.2, 0, 0.2, 0), (0.7, 0.6, 0, -0.1, 0), (1.3, 2.0, 0, 0.6, 0), (0.6, 1.1, 0, 0.5, 0)),
    right=(0, -0.6, 0), room=((-0.4, 0.8), (-1.1, 0.5), (0.0, 1.0)), work=(-0.06, 0),
    feel="The arms are stiff: they do not give way when they press on something. The fingers never close further than 22 mm, so "
         "they hold only what is between 24 and 36 mm wide. They are short: go down no more than 15 mm over the top of a thing.",
    fingers=(("gripper_left_finger", 0, -0.0081), ("gripper_right_finger", 0, 0.0081)), tip=(0, 0, 0.073),
    eye=((0.08, 0, 0.045), (0, 0, 0.11)), shut=0.022, size=0.03,
)

# Franka's FR3 has seven joints. It stands here as in DROID, the setup of RoboArena's benchmark, where a Panda or an FR3
# stands alone at one end of a table (https://droid-dataset.github.io/droid/hardware-setup/shopping-list). The model is
# MuJoCo Menagerie's (Apache-2.0, from Franka's own), and so are the gains, which nobody measured. DROID's gripper is a
# Robotiq 2F-85. Here it is the plain one of the UR5e, which opens as far. How it sits on the flange is guessed.
FR3 = Arm(
    name="Franka FR3", model="franka_fr3", grippers=("fr3_simple",),
    joints=tuple(f"fr3_joint{n}" for n in range(1, 8)), flange="attachment_site", ranges=None, foot=("base", "link1"),
    stiff=(4500.0, 4500.0, 3500.0, 3500.0, 2000.0, 2000.0, 2000.0),
    damp=(450.0, 450.0, 350.0, 350.0, 200.0, 200.0, 200.0),
    torque=(87.0, 87.0, 87.0, 87.0, 12.0, 12.0, 12.0),
    opening=0.0425,
    lag=(0.3,) * 7,  # with these gains it is a tenth of a second behind
    stuck=(0.03, 0.03, 0.03, 0.03, 0.04, 0.04, 0.04),
    home=(0, -0.6283, 0, -2.5133, 0, 1.885, 0),  # where DROID begins (`reset_joints` in its droid/robot_env.py)
    step=0.06,  # 1.8 rad/s. The Panda's limit is 2.175 (https://frankarobotics.github.io/docs/robot_specifications.html)
    bends=((-0.6, 0, -2.5, 0, 1.9, 0), (0.1, 0, -2.3, 0, 2.4, 0), (0.7, 0, -1.5, 0, 2.2, 0), (0.2, 0, -1.9, 0, 2.9, 0)),
    right=(0, -0.9, 0), room=((-0.5, 0.95), (-0.55, 0.55), (0.0, 1.2)), work=(0.15, 0),
    feel="The arm is stiff: it does not give way when it presses on something.",
    alone=True, cameras="droid", still=2, grip=(0.70710678, 0, 0, 0.70710678), stand=None,
)

# Two of them on Franka's own mount for a table. How the feet stand on it, and how large the mount and its head are, comes
# from Menagerie's franka_fr3_duo (Apache-2.0). The arms come from its franka_fr3_v2, which are the same. The DuoBench
# benchmark uses this pair (https://arxiv.org/abs/2606.11901), with two Robotiq 2F-85, a camera between the arms and one on
# each hand. Start pose, cameras and the size of the cell are guessed here and not DuoBench's. The mount and the head are boxes.
FR3DUO = replace(
    FR3, name="Franka FR3 Duo", model="franka_fr3_v2", grippers=("fr3duo_simple",),
    joints=tuple(f"fr3v2_joint{n}" for n in range(1, 8)), flange="fr3v2_link8",
    home=(-0.1375, -0.6547, 0, -2.3819, 0.8452, 1.3922, 0.111),  # each hand 30 cm over the table and straight down
    bends=((0, 0.49, 0, -2.4, 1.17, 2.16, 0.33), (0.32, 0.13, 0, -2.34, 1.17, 2.13, -0.29), (0.11, 0.51, 0, -2.31, 1.87, 2.19, 0.22),
           (-0.14, -0.65, 0, -2.38, 0.85, 1.39, 0.11)),
    right=(0, -0.10036, 0), room=((-0.5, 1.0), (-0.84, 0.74), (-0.0808, 1.2)), work=(0.17, 0.2),
    feel=UR5E.feel, alone=False, cameras="wrists", grip=(0.92387953, 0, 0, 0.38268343),
    tilts=((0.86580689, -0.43687794, 0.0222879, -0.24293897), (0.86580689, 0.43687794, 0.0222879, 0.24293897)),
    blocks=(("mount", (-0.151, 0.041), (-0.193, 0.094), (-0.0808, 0.04)), ("cover", (-0.15, 0.081), (-0.16, 0.06), (0.04, 0.125)),
            ("head", (-0.062, 0.015), (-0.113, 0.013), (0.125, 0.365))),
)

# The SO-101 of TheRobotStudio and Hugging Face's LeRobot: a small printed arm with five joints and hobby servos.
# The model, its gains and its own gripper are MuJoCo Menagerie's (Apache-2.0, from the maker's). LeRobot
# has a robot of two of them (bi_so_follower). We found no distance between them in its pages, so 40 cm are guessed. The
# benchmarks that we found use one: https://arxiv.org/abs/2605.20774 and https://arxiv.org/abs/2610.36420.
SO101 = Arm(
    name="SO-101", model="robotstudio_so101", grippers=("so101",),
    joints=("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"), flange=None, ranges=None, foot=("base", "link1"),
    stiff=(998.22,) * 6, damp=(2.731,) * 6, torque=(2.94,) * 6,  # the last is the hinge of its gripper
    opening=None,
    lag=(0.3,) * 5, stuck=(0.05,) * 5,
    home=(-0.1, -0.52, 0.2, 1.57, -1.62),  # the hand 12 cm over the table, with its camera on the outer side
    step=0.05,
    bends=((0.5, 0, 1.0, -1.57), (0, 0.5, 1.0, -1.57), (-0.5, 1.0, 1.0, -1.57), (0.9, -0.5, 0.8, -1.57)),
    right=(0, -0.4, 0), room=((-0.2, 0.5), (-0.75, 0.4), (0.0, 0.6)), work=(-0.14, 0.14),
    feel="The arms are small: they reach about 35 cm. A hand points straight down only low over the table: below a height of "
         "9 cm, and 30 cm from its foot below 4 cm. So go over a thing with down 60 to 75. Each has five joints: a hand that "
         "leans always points away from its foot, so leave `turn` out then. Straight down, `turn` still says where the fingers close. "
         "Only one of the two fingers moves, so `open` is not exact.",
    pan=0.0388, stand=(0.045, 0.04), jaw=0.127,
)

ARMS = {"yam": YAM, "yambox": YAMBOX, "ur5e": UR5E, "piper": PIPER, "arx": ARX, "aloha": ALOHA, "lite6": LITE6,
        "fr3": FR3, "fr3duo": FR3DUO, "so101": SO101}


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
    model, _, which = arm.model.partition("/")
    try:
        there = mujoco_menagerie.get(model)
        there.path()  # the first time it comes over the internet, up to 32 MB
    except Exception as problem:
        raise Missing(f"The model of the {arm.name} could not be fetched ({type(problem).__name__}: {problem}).") from None
    both = mujoco.MjSpec()
    both.option.integrator = mujoco.mjtIntegrator.mjINT_IMPLICITFAST  # as in the model of one
    for k, side in enumerate(("left", "right")):
        one = there.spec(which or there.default_model)
        for name in ("timestep", "iterations", "ls_iterations", "impratio", "cone"):  # `station.practice` sets what matters
            setattr(one.option, name, getattr(both.option, name))
        for part in (*one.actuators, *one.keys, *one.equalities, *one.excludes):
            one.delete(part)
        for shape in one.geoms:  # PiPER and ARX give only a rod about the size of each part, and their hands went into their arms
            if shape.contype and shape.meshname and shape.type == mujoco.mjtGeom.mjGEOM_CAPSULE:
                shape.type = mujoco.mjtGeom.mjGEOM_MESH  # its whole hull
        for n, name in enumerate(arm.joints, 1):
            joint = one.joint(name)
            joint.parent.name, joint.name = f"link{n}", f"joint{n}"
            if arm.ranges:
                joint.range = arm.ranges[n - 1]
        foot = one.body("link1").parent
        if foot.parent.name == "base":
            foot.parent.name = "below"
        # With its first joint at zero it reaches straight ahead.
        foot.name, foot.pos, foot.quat = "base", [0, 0, 0], arm.tilts[k] if arm.tilts else [1, 0, 0, 0]
        if arm.stand:
            wide, half = arm.stand
            foot.add_geom(type=mujoco.mjtGeom.mjGEOM_CYLINDER, size=[wide, half, 0], pos=[0, 0, half], mass=0, group=3)
        if arm.fingers:
            _own(mujoco, one, side, arm)
        elif arm.jaw:
            _jaw(one)
        both.worldbody.add_frame().attach_body(foot, side + "_", "")
        both.add_exclude(bodyname1=side + "_base", bodyname2=side + "_link1")
        if arm.flange:
            _hand(mujoco, both, side, both.site(f"{side}_{arm.flange}") or both.body(f"{side}_{arm.flange}"), arm)
        else:
            both.site(side + "_tcp").name = "tcp_" + side
        if arm.fingers:  # one motor moves both
            first, second = (f"{side}_joint{arm.row.joints + n}" for n in (1, 2))
            both.add_equality(type=mujoco.mjtEq.mjEQ_JOINT, name1=first, name2=second).data[:5] = [0, 1, 0, 0, 0]
    # A camera above the middle, that looks straight down with ahead on top, as the maker's model of two YAMs has one.
    both.worldbody.add_body(name="top_camera", pos=arm.above[0] if arm.above else [0.45, arm.middle, arm.room[2][0] + 1.2],
                            quat=_facing(mujoco, *arm.above, (1, 0, 0)) if arm.above else [0, 0.70710678, -0.70710678, 0])
    return both


def _facing(mujoco, place, point, up):
    """How a camera at `place` is turned that looks at `point`, with `up` on top. It looks along its third axis."""
    import numpy as np

    ahead = np.subtract(point, place) / np.linalg.norm(np.subtract(point, place))
    right = np.cross(ahead, up) / np.linalg.norm(np.cross(ahead, up))
    quat = np.empty(4)
    mujoco.mju_mat2Quat(quat, np.stack([right, np.cross(ahead, right), ahead], axis=1).flatten())
    return quat


def _own(mujoco, one, side, arm):
    """The gripper that the model of one arm has: our names for it, both fingers counted from closed to open, the
    point between its fingertips and a camera on it. The third axis of that point is where the hand points."""
    import numpy as np

    hand = one.joint(arm.fingers[0][0]).parent.parent
    hand.name = "gripper"  # with some makers it is one part with the sixth link
    for n, name, (joint, shut, wide) in zip((arm.row.joints + 1, arm.row.joints + 2), ("left", "right"), arm.fingers):
        joint = one.joint(joint)
        tip, way, turned = joint.parent, 1 if wide > shut else -1, np.empty(9)
        mujoco.mju_quat2Mat(turned, tip.quat / np.linalg.norm(tip.quat))
        along = turned.reshape(3, 3) @ joint.axis
        tip.name, tip.pos, joint.name = f"tip_{name}", tip.pos + along * shut, f"joint{n}"
        joint.axis, joint.range = joint.axis * way, [0, abs(wide - shut)]
    ahead, across, quat = np.divide(arm.tip, np.linalg.norm(arm.tip)), along, np.empty(4)
    mujoco.mju_mat2Quat(quat, np.stack([across, np.cross(ahead, across), ahead], axis=1).flatten())
    hand.add_site(name="tcp", pos=arm.tip, quat=quat)
    place, point = arm.eye
    eye = hand.add_body(name="camera", pos=place, quat=_facing(mujoco, place, point, place - ahead * (ahead @ place)))
    eye.add_geom(type=mujoco.mjtGeom.mjGEOM_BOX, size=[0.021, 0.021, 0.012], pos=[0, 0, -0.012], mass=0.06)


def _hand(mujoco, spec, side, flange, arm):
    """A plain gripper of boxes, 16 cm long, and a camera beside it that looks at its fingertips."""
    last = arm.row.joints
    box = mujoco.mjtGeom.mjGEOM_BOX
    grey, dark = [0.75, 0.76, 0.78, 1], [0.12, 0.12, 0.13, 1]
    quat = arm.grip or flange.quat
    if arm.tilts and side == "right":
        quat = [quat[3], 0, 0, quat[0]]  # in a mirror too
    hand = flange.parent.add_body(name=side + "_gripper", pos=flange.pos, quat=quat)
    hand.add_geom(type=box, size=[0.05, 0.03, 0.045], pos=[0, 0, 0.045], mass=0.8, rgba=dark)
    hand.add_site(name="tcp_" + side, pos=[0, 0, 0.152])
    for n, way, name in ((last + 1, 1, "left"), (last + 2, -1, "right")):
        tip = hand.add_body(name=f"{side}_tip_{name}", pos=[0.006 * way, 0, 0.125])
        tip.add_joint(name=f"{side}_joint{n}", type=mujoco.mjtJoint.mjJNT_SLIDE, axis=[way, 0, 0], range=[0, arm.opening])
        tip.add_geom(type=box, size=[0.006, 0.011, 0.035], mass=0.07, rgba=grey)
    eye = hand.add_body(name=side + "_camera", pos=[0, -0.075, 0.07], quat=[0.9763, -0.2164, 0, 0])
    eye.add_geom(type=box, size=[0.021, 0.021, 0.012], pos=[0, 0, -0.012], mass=0.06, rgba=dark)
    spec.add_exclude(bodyname1=f"{side}_link{last - 1}", bodyname2=side + "_gripper")
    spec.add_exclude(bodyname1=side + "_gripper", bodyname2=side + "_camera")


def _jaw(one):
    """The SO-101's own hand, under the names used here. Its last part is one finger, and the other one turns on a hinge."""
    hand, joint, mount, lens = one.body("link5"), one.joint("gripper"), one.body("camera_mount"), one.camera("wrist_cam")
    joint.parent.name, joint.name = "tip_left", "joint6"
    hand.name, mount.name = "gripper", "tip_camera"
    # Its maker's own point is 20 mm from the finger that stays. 24 leave room for a thing of 4 cm.
    hand.add_site(name="tcp", pos=[0.016, 0, -0.098], quat=[0, 1, 0, 0])
    w, x, y, z = lens.quat
    mount.add_body(name="camera", pos=lens.pos, quat=[-x, w, z, -y])  # it looks along its third axis, as the YAMs' do


# Where the cameras are. A view stands on a part of the model of the arms, or fixed in the cell: (its place, the point
# it looks at). The number is how many degrees it sees from top to bottom. Every layout has a camera above: the photos
# of the job and the last picture of a try come from it. An AI does not get the ones in "kept".
ABOVE = 'In the picture "above", up is ahead and left is left.'
LAYOUTS = {
    "wrists": dict(
        words=ABOVE + ' "wrist" is the camera on the left hand, "wrist2" the one on the right hand.',
        views={"above": ("top_camera", 58.0), "wrist": ("left_camera", 58.0), "wrist2": ("right_camera", 58.0)}),
    "above": dict(words=ABOVE + " It is the only camera.", views={"above": ("top_camera", 58.0)}),
    "side": dict(
        words=ABOVE + ' "side" stands at the left edge of the table and looks across it to the right: left is ahead there, up is up.',
        views={"above": ("top_camera", 58.0), "side": (((0.4, 0.75, 0.5), (0.4, -0.25, 0.03)), 58.0)}),
    "wrist": dict(words=ABOVE + ' "wrist" is the camera on the hand.', views={"above": ("top_camera", 58.0), "wrist": ("left_camera", 58.0)}),
    "droid": dict(
        # The places come from a simulated copy of DROID (https://github.com/arhanjain/sim-evals, droid_environment.py). On real
        # ones they move all the time. Its pictures are wider than ours, with the same angle from top to bottom. DROID has no
        # camera above, so an AI is not given it. Station only takes the photos of the job and of the end with it.
        words='"left" and "right" stand beside the foot of the arm, on its left and on its right, and look across the table '
              'to the other side: up is ahead and away from that camera. "wrist" is the camera on the hand. There is no picture "above".',
        views={"above": ("top_camera", 58.0), "left": (((0.05, 0.57, 0.66), (0.734, 0.037, 0.0)), 71.5),
               "right": (((0.05, -0.57, 0.66), (0.734, -0.037, 0.0)), 71.5), "wrist": ("left_camera", 58.0)},
        kept=("above",)),
}
