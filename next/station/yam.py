"""What `station.pair` needs to know of I2RT YAM arms: reading them, moving them and keeping two apart.

Another maker's arm needs a module like this one, once a public test has shown what it can do.
"""

import math
import os
import threading

from . import manufacturer, workcell


class Yam:
    """One running I2RT robot object.

    These arms have no brakes. Without power, or 0.4 seconds after their program ends, they sink.
    """

    # Soft arms: in 75 public runs (54,378 readings of two arms) the joints trailed by up to 0.13, 0.22, 0.21, 0.26,
    # 0.17 and 0.39 rad in normal work.
    lag = (0.3, 0.3, 0.3, 0.35, 0.5, 0.5)
    # A part of a kilogram leaves the soft wrist far behind, by the maker's own gains.
    stuck = (0.15, 0.15, 0.15, 0.3, 0.3, 0.3)

    def __init__(self, arm):
        self.arm = arm

    def read(self):
        return [float(x) for x in self.arm.get_joint_pos()]

    def send(self, pose):
        self.arm.command_joint_pos(pose)

    def free(self):
        # The simulated arm has the same mode under another name.
        (getattr(self.arm, "enter_gravity_comp_idle", None) or self.arm.enable_gravity_comp)()

    def state(self):
        return manufacturer.state(self.arm)


class Gap:
    """Whether two YAM arms are at least `gap` metres apart, by the maker's model of its two-arm station.

    `share` asks for a part of that gap. Arms trail their setpoints, so what is planned needs all of it and
    where they are needs half.

    It knows the arms, their grippers and wrist cameras. It knows nothing of the table, of what a gripper
    holds or of anything else in the cell, so leave room for those in `gap`, and for the way it takes to stop.

    `right` is where the right arm's base is, seen from the left one, in metres: forward, to the left and up.
    `turn` is how far it is turned to the left, in degrees. The maker's own station has them side by side,
    facing the same way. Wrong values make this check worthless, so measure them.
    """

    def __init__(self, *, gap, right=(0, -0.61, 0), turn=0, gripper="linear_4310"):
        if (
            not workcell.number(gap)
            or not 0.01 <= gap <= 0.12
            or not workcell.vector(right, 3)
            or not 0.3 <= math.dist(right, (0, 0, 0)) <= 2.5
            or not workcell.number(turn)
            or not -180 <= turn <= 180
        ):
            raise ValueError("Measure where the right arm stands, seen from the left one, and choose a gap.")
        if gripper not in ("linear_4310", "crank_4310"):
            raise ValueError("The maker has no two-arm model with this gripper.")
        import i2rt
        import mujoco

        name = "yam_station_" + gripper + "_d405"
        folder = os.path.join(os.path.dirname(i2rt.__file__), "robot_models", "station", name)
        spec = mujoco.MjSpec.from_file(os.path.join(folder, name + ".xml"))
        self.gap, self.gripper, self.lock, self.mujoco = gap, gripper, threading.Lock(), mujoco
        self.settings = [gap, *right, turn, gripper]

        def mark(body, side):
            if body.name.startswith(("left_", "right_")):
                side = body.name.split("_")[0]
            elif body.name == "top_camera":
                side = None
            if body.name == "right_base":
                body.pos = list(right)
                body.quat = [math.cos(math.radians(turn) / 2), 0, 0, math.sin(math.radians(turn) / 2)]
            for shape in body.geoms:
                solid = bool(shape.contype)
                shape.contype = int(solid and side == "left")
                shape.conaffinity = int(solid and side == "right")
                shape.margin = gap if side == "left" else 0  # one side is enough, and much faster
            for child in body.bodies:
                mark(child, side)

        mark(spec.worldbody, None)
        self.model = spec.compile()
        self.data = mujoco.MjData(self.model)
        joints = [[self.model.joint(f"{side}_joint{n}") for n in range(1, 9)] for side in ("left", "right")]
        self.arms = [[j.qposadr[0] for j in arm[:6]] for arm in joints]
        self.fingers = [[(j.qposadr[0], j.range[1]) for j in arm[6:]] for arm in joints]
        if not (self.model.geom_contype.any() and self.model.geom_conaffinity.any()):
            raise ValueError("The maker's model has no shapes to compare.")

    def fits(self, arms):
        """The model is of two standard YAMs. A Pro, Ultra or BIG YAM has another shape.

        The arms only repeat the type that the program gave them, so read the type plate as well.
        """
        for arm in arms:
            info = arm.arm.get_robot_info()
            kinds = [getattr(info.get(k), "value", info.get(k)) for k in ("arm_type", "gripper_type")]
            if kinds != ["yam", self.gripper]:
                return False
        return True

    def __call__(self, pose, share=1.0):
        with self.lock:
            for k in (0, 1):
                part = pose[7 * k : 7 * k + 7]
                for place, angle in zip(self.arms[k], part):
                    self.data.qpos[place] = angle
                for place, wide in self.fingers[k]:
                    self.data.qpos[place] = min(max(part[6], 0), 1) * wide
            self.mujoco.mj_kinematics(self.model, self.data)
            self.mujoco.mj_comPos(self.model, self.data)
            self.mujoco.mj_collision(self.model, self.data)
            return not (self.data.contact.dist < self.gap * share).any()
