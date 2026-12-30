"""What Station needs to know of I2RT YAM arms: reading them, moving them, keeping two apart and reaching a place.

The last two work for every arm that `station.arms` describes. A real arm of another maker also needs a class like
`Yam`, once a public test has shown what it can do.
"""

import math
import threading
import time

from . import manufacturer, workcell
from .arms import YAM


OUTER = ("_link4", "_link5", "_link6", "_link7", "_gripper", "_tip_left", "_tip_right", "_camera")
INNER = ("_base", "_link1", "_link2")
EDGES = (("back wall", 0, 0), ("front wall", 0, 1), ("right wall", 1, 0), ("left wall", 1, 1), ("table", 2, 0),
         ("ceiling", 2, 1))


def ask(port):
    """Ask every motor of an arm, before the maker's software switches it on, for two things that it does not look at.

    It waits without end for a fault that stays, such as a motor that is still too hot. And it takes a motor that never
    lets go, which would go on pushing after this program has ended. This leaves the motors off and their faults cleared.
    """
    from i2rt.motor_config_tool.dm_motor_registers import read_register
    from i2rt.motor_config_tool.utils import RawCanInterface
    from i2rt.motor_drivers.dm_driver import DMSingleMotorCanInterface
    from i2rt.motor_drivers.utils import DM_DISABLE, MotorErrorCode

    line = RawCanInterface(channel=port, bustype="socketcan")
    try:
        endless = [n for n in range(1, 8) if not read_register(line, n, "TIMEOUT")]
    finally:
        line.close()
    if endless:
        raise ValueError(f"motor {endless[0]} would go on pushing without this program. Call Fullshift: its TIMEOUT is 0.")
    line = DMSingleMotorCanInterface(channel=port)
    try:
        for n in range(1, 8):
            for _ in range(3):
                line.clean_error(n)
                time.sleep(0.01)
                line._drain_bus()  # whether or not it answers that
                code = line._send_message_get_response(n, n, DM_DISABLE).data[0] >> 4
                if code < 2:
                    break
            else:
                raise ValueError(f"its motor {n} reports: {MotorErrorCode.get_error_message(code)}. If it is hot, wait some minutes.")
    finally:
        line.close()


class Yam:
    """One running I2RT robot object.

    These arms have no brakes. Without power, or 0.4 seconds after their program ends, they sink.
    """

    lag, stuck, quick = YAM.lag, YAM.stuck, True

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

    def wrong(self, cell):
        """Why this is not the arm that a setup means, or None. It repeats the type that its own motors were checked for."""
        info = self.arm.get_robot_info()
        kinds = [getattr(info.get(k), "value", info.get(k)) for k in ("arm_type", "gripper_type")]
        return None if kinds == ["yam", cell["gripper"]] else f"an arm says that it is {' with '.join(map(str, kinds))}."

    def close(self):
        self.arm.close()

    def gone(self):
        """Whether its own control has ended: its power was cut, a cable came out or a motor failed. It holds nothing any
        more, and the maker's software only takes it back as a new arm."""
        return getattr(getattr(self.arm, "motor_chain", None), "running", True) is False

    def pinched(self):
        """Whether its hand found less than its whole way when it measured itself. Something was between its fingers then,
        and it would take that for closed from now on."""
        info = self.arm.get_robot_info()
        way = getattr(info["gripper_type"].get_gripper_limiter_params(info["arm_type"])[3], "keywords", {}).get("motor_stroke")
        closed, opened = info["gripper_limits"]
        return bool(way) and not abs(opened - closed) > 0.93 * way

    def feel(self):
        """What its seven motors report: (angle, newton metres, degrees Celsius) of each, or None for an arm that has none."""
        chain = getattr(self.arm, "motor_chain", None)
        return [(float(m.pos), float(m.eff), float(max(m.temp_mos, m.temp_rotor))) for m in chain.read_states()] if chain else None

    def heat(self):
        """The hottest part of its motors in degrees Celsius, or None for an arm that has none."""
        chain = getattr(self.arm, "motor_chain", None)
        found = [x for m in chain.read_states() for x in (m.temp_mos, m.temp_rotor)] if chain else []
        return max(map(float, found)) if found and any(found) else None


class Gap:
    """Whether two arms are at least `gap` metres apart, by a model of both: for YAMs the maker's own of its two-arm station.

    `share` asks for a part of that gap. Arms trail their setpoints, so what is planned needs all of it and
    where they are needs half.

    It knows the arms, their grippers and wrist cameras. It knows nothing of what a gripper holds or of
    anything that stands in the cell, so leave room for those in `gap`, and for the way it takes to stop.

    `room` is the inside of the guard as ((x, x), (y, y), (table, ceiling)), in metres from the left arm's base.
    With it no part of an arm but its foot may reach through the table or a wall.

    `blocks` are solid things that stand in the cell for good, each as (name, (x, x), (y, y), (z, z)). A ready-made
    box has a camera post and a housing between its arms, and the maker's model knows neither. An arm stays 2 cm away.

    With `one` there is only the left arm.

    `right` is where the right arm's base is, seen from the left one, in metres: forward, to the left and up.
    `turn` is how far it is turned to the left, in degrees. The maker's own station has them side by side,
    facing the same way. Wrong values make this check worthless, so measure them.
    """

    def __init__(self, *, gap, right=(0, -0.61, 0), turn=0, gripper=None, room=None, blocks=(), arm=YAM, one=False):
        if (
            not workcell.number(gap)
            or not 0.01 <= gap <= 0.12
            or not workcell.vector(right, 3)
            or not (0.05 if arm.tilts else 0.3) <= math.dist(right, (0, 0, 0)) <= 2.5  # on a common mount they start side by side
            or not workcell.number(turn)
            or not -180 <= turn <= 180
        ):
            raise ValueError("Measure where the right arm stands, seen from the left one, and choose a gap.")
        if room is not None and not (len(room) == 3 and all(workcell.vector(v, 2) and v[0] < v[1] for v in room)):
            raise ValueError("Measure the inside of the guard: from and to, for each of its three directions.")
        if not all(len(b) == 4 and workcell.label(b[0]) and all(workcell.vector(v, 2) and v[0] < v[1] for v in b[1:]) for b in blocks):
            raise ValueError("Measure each solid thing in the cell: its name, and from and to for each of three directions.")
        gripper = gripper or arm.grippers[0]
        if gripper not in arm.grippers:
            raise ValueError("There is no two-arm model with this gripper.")
        spec = arm.load(gripper)
        import mujoco
        import numpy as np

        self.arm, self.right, self.turn, self.one = arm, tuple(right), turn, one
        foot = tuple("_" + part for part in arm.foot)
        self.gap, self.gripper, self.lock, self.mujoco = gap, gripper, threading.Lock(), mujoco
        self.settings = [gap, *right, turn, gripper] + ([[list(v) for v in room]] if room else [])
        self.settings += [[[b[0], *map(list, b[1:])] for b in blocks]] if blocks else []
        self.settings += ["one arm"] if one else []
        self.blocks = tuple((b[0], *(tuple(v) for v in b[1:])) for b in blocks)
        self.room = room and tuple(map(tuple, room))
        self.map = None  # what the cameras have seen (`station.scene.Room`), once the robot has looked around

        def mark(body, side):
            if body.name.startswith(("left_", "right_")):
                side = body.name.split("_")[0]
            elif body.name == "top_camera":
                side = None
            if body.name == "right_base":
                body.pos = list(right)
                body.quat = arm.tilts[1] if arm.tilts else [math.cos(math.radians(turn) / 2), 0, 0, math.sin(math.radians(turn) / 2)]
            for shape in body.geoms:
                solid = bool(shape.contype) and not (one and side == "right")  # there is no right arm to run into
                shape.contype = int(solid and side == "left")
                shape.conaffinity = int(solid and side == "right")
                if solid and (room or blocks) and side and not body.name.endswith(foot):
                    shape.contype |= 2
                if solid and body.name.endswith(OUTER):  # the outer half of an arm can also run into its own inner half
                    shape.contype |= 4
                if solid and body.name.endswith(INNER):
                    shape.conaffinity |= 4
                shape.margin = gap if side == "left" else 0  # one side is enough, and much faster
            for child in body.bodies:
                mark(child, side)

        mark(spec.worldbody, None)
        for name, axis, end in EDGES if room else ():
            facing = [0.0, 0.0, 0.0]
            facing[axis] = 1.0 if end == 0 else -1.0
            place = [0.0, 0.0, 0.0]
            place[axis] = room[axis][end]
            wall = spec.worldbody.add_geom(name=name, type=mujoco.mjtGeom.mjGEOM_PLANE, size=[1, 1, 0.1], pos=place)
            wall.alt.type, wall.alt.zaxis = mujoco.mjtOrientation.mjORIENTATION_ZAXIS, facing
            wall.contype, wall.conaffinity = 0, 2
        for name, *sides in self.blocks:
            spec.worldbody.add_geom(name=name, type=mujoco.mjtGeom.mjGEOM_BOX, pos=[(a + b) / 2 for a, b in sides],
                                    size=[(b - a) / 2 for a, b in sides], contype=0, conaffinity=2, margin=gap)
        self.model = spec.compile()
        self.solid = [self.model.geom(b[0]).id for b in self.blocks]
        self.edges = [self.model.geom(name).id for name, _, _ in EDGES] if room else []
        names = [self.model.body(self.model.geom(k).bodyid[0]).name.split("_")[0] for k in range(self.model.ngeom)]
        self.side = np.array([{"left": 0, "right": 1}.get(name, -1 - k) for k, name in enumerate(names)])
        self.data = mujoco.MjData(self.model)
        self.row, count = arm.row, arm.row.joints
        joints = [[self.model.joint(f"{side}_joint{n + 1}") for n in range(count + arm.tips)] for side in ("left", "right")]
        self.arms = [[j.qposadr[0] for j in part[:count]] for part in joints]
        self.fingers = [[(j.qposadr[0], *j.range) for j in part[count:]] for part in joints]
        if not one and not (self.model.geom_contype.any() and self.model.geom_conaffinity.any()):
            raise ValueError("The maker's model has no shapes to compare.")

    def fits(self, arms):
        """Whether these real arms are the standard YAMs of the model. A Pro, Ultra or BIG YAM has another shape.

        The arms only repeat the type that the program gave them, so read the type plate as well.
        """
        for arm in arms:
            info = arm.arm.get_robot_info()
            kinds = [getattr(info.get(k), "value", info.get(k)) for k in ("arm_type", "gripper_type")]
            if kinds != ["yam", self.gripper]:
                return False
        return True

    def __call__(self, pose, share=1.0):
        return self._worst(pose, share) is None and (self.map is None or self.map.worst(pose, share) is None)

    def why(self, pose):
        """What is wrong with a planned pose, in words, or None."""
        found = self._worst(pose, 1.0)
        if found is None:
            return self.map.why(pose) if self.map else None
        names = [self.model.body(self.model.geom(int(g)).bodyid[0]).name for g in found]
        parts = ["the " + n.split("_")[0] + (" hand" if n.endswith(("gripper", "left", "right", "camera")) else " arm")
                 for n in names if n != "world"]
        edge = [self.model.geom(int(g)).name for g in found if int(g) in self.edges + self.solid]
        if edge:
            return f"{parts[0]} would touch the {edge[0]}"
        side = self.side[int(found[0])]
        return f"the {('left', 'right')[side]} arm would touch itself" if side == self.side[int(found[1])] else "the two arms would come too close to each other"

    def _place(self, pose):
        for k in (0, 1):
            part = pose[self.row.arms[k]]
            for place, angle in zip(self.arms[k], part):
                self.data.qpos[place] = angle
            for place, shut, wide in self.fingers[k]:
                self.data.qpos[place] = shut + min(max(part[-1], 0), 1) * (wide - shut)
        self.mujoco.mj_kinematics(self.model, self.data)

    def corners(self, pose):
        """The eight corners of a box around each shape of the arms, in metres: shapes x 8 x 3."""
        import numpy as np

        with self.lock:
            self._place(pose)
            mine = np.flatnonzero((self.side == 0) | (self.side == 1))
            middle, half = self.model.geom_aabb[mine, None, :3], self.model.geom_aabb[mine, None, 3:]
            each = middle + half * np.array(np.meshgrid(*[(-1, 1)] * 3)).reshape(3, 8).T
            return self.data.geom_xpos[mine, None] + each @ self.data.geom_xmat[mine].reshape(-1, 3, 3).transpose(0, 2, 1)

    def _worst(self, pose, share):
        """The two shapes that are nearest beyond what is allowed, or None."""
        with self.lock:
            self._place(pose)
            self.mujoco.mj_comPos(self.model, self.data)
            self.mujoco.mj_collision(self.model, self.data)
            if not self.data.ncon:
                return None
            pairs, over = self.data.contact.geom, self.data.contact.dist - self.gap * share
            own = self.side[pairs[:, 0]] == self.side[pairs[:, 1]]
            over[own] = self.data.contact.dist[own] + (0.002 if share >= 1 else 0.02)
            for edge in self.edges:
                # Fingers do touch the table. Arms at work sag a little, and press on it a little.
                at = (pairs == edge).any(axis=1)
                over[at] = self.data.contact.dist[at] + (0.002 if share >= 1 else 0.02)
            for block in self.solid:
                at = (pairs == block).any(axis=1)
                over[at] = self.data.contact.dist[at] - (0.02 if share >= 1 else 0.005)
            worst = over.argmin()
            return tuple(pairs[worst]) if over[worst] < 0 else None


class Unreachable(ValueError):
    """The hand cannot get there. The message is for whoever asked."""


class Reach:
    """From a place on the table to joint angles and back, by the model of a `Gap`.

    The cell is measured from the left arm's base: x forward, y to the left, z up, in metres. A hand points
    `down` (90 is straight down, 0 is level), `turn` to the left, and is `twist`ed about its own axis. With no
    twist its fingers open sideways. All in degrees.

    An arm of five joints cannot turn everywhere: its hand always points away from its foot, or straight down. Then
    `turn` still says where its fingers close.
    """

    def __init__(self, gap):
        import numpy as np

        self.np, self.mujoco, self.model, self.arms = np, gap.mujoco, gap.model, gap.arms
        self.arm, self.one, self.fingers = gap.arm, gap.one, gap.fingers
        self.data, self.lock = gap.mujoco.MjData(gap.model), threading.Lock()
        self.sites = [self.model.site(name).id for name in ("tcp_left", "tcp_right")]
        self.row, count = gap.row, range(1, gap.row.joints + 1)
        self.free = [n - 1 for n in count if n - 1 != self.arm.still]  # the joints that it plans with
        self.range = [[self.model.joint(f"{side}_joint{n}").range for n in count] for side in ("left", "right")]
        self.columns = [[self.model.joint(f"{side}_joint{n + 1}").dofadr[0] for n in self.free] for side in ("left", "right")]
        self.five, self.beside = len(count) == 5, float(self.model.site("tcp_left").pos[0])
        self._place(self.np.zeros(self.row.size))
        self.way = self.np.sign(self.data.joint("left_joint1").xaxis[2])  # -1 where the first joint counts to the right
        self.opening = self.arm.jaw or 2 * float(self.fingers[0][0][2])

    def _place(self, pose):
        for k in (0, 1):
            for place, angle in zip(self.arms[k], pose[self.row.turns[k]]):
                self.data.qpos[place] = angle
            for place, shut, wide in self.fingers[k]:
                self.data.qpos[place] = shut + min(max(pose[self.row.grippers[k]], 0), 1) * (wide - shut)
        self.mujoco.mj_kinematics(self.model, self.data)
        self.mujoco.mj_comPos(self.model, self.data)

    def _axes(self, down, turn, twist):
        """The hand's own axes: across its fingers, the third one, and the way it points."""
        np = self.np
        d, t, w = map(math.radians, (down, turn, twist))
        ahead = np.array([math.cos(d) * math.cos(t), math.cos(d) * math.sin(t), -math.sin(d)])
        side = np.array([-math.sin(t), math.cos(t), 0.0])
        across = side * math.cos(w) + np.cross(ahead, side) * math.sin(w)
        return np.stack([across, np.cross(ahead, across), ahead], axis=1)

    def hands(self, pose):
        """Where both hands are: (x, y, z), down, turn, twist."""
        np, found = self.np, []
        with self.lock:
            self._place(pose)
            for site in self.sites:
                axes = self.data.site_xmat[site].reshape(3, 3)
                ahead, across = axes[:, 2], axes[:, 0]
                down = math.degrees(math.asin(min(max(-ahead[2], -1), 1)))
                # Straight down has no heading of its own, so it is read from the fingers.
                turn = math.atan2(ahead[1], ahead[0]) if abs(ahead[2]) < 0.985 else math.atan2(-across[0], across[1])
                side = np.array([-math.sin(turn), math.cos(turn), 0.0])
                twist = math.degrees(math.atan2(across @ np.cross(ahead, side), across @ side))
                twist = (twist + 90) % 180 - 90  # two fingers are the same after half a turn
                turn = math.degrees(turn)
                if abs(ahead[2]) >= 0.985:
                    turn = (turn + 90) % 180 - 90
                found.append((tuple(float(x) for x in self.data.site_xpos[site]), down, turn, twist))
        return found

    def frame(self, pose, body):
        """Where a part of the maker's model is, such as `left_camera`: its place and its axes."""
        with self.lock:
            self._place(pose)
            part = self.data.body(body)
            return part.xpos.copy(), part.xmat.reshape(3, 3).copy()

    def _solve(self, pose, arm, place, axes, rounds=120):
        """Joint angles of one arm for a place and direction of its hand, near where it is now."""
        np = self.np
        joints, free, part = np.array(pose[self.row.turns[arm]], dtype=float), self.free, self.row.turns[arm]
        low, high = np.array(self.range[arm])[free].T
        if self.arm.still is not None:
            joints[self.arm.still] = self.arm.home[self.arm.still]
        full = list(pose)
        for _ in range(rounds):
            full[part] = joints
            self._place(full)
            site = self.sites[arm]
            now = self.data.site_xmat[site].reshape(3, 3)
            off = np.asarray(place) - self.data.site_xpos[site]
            lean = 0.5 * sum(np.cross(now[:, k], axes[:, k]) for k in range(3))
            sine, cosine = float(np.linalg.norm(lean)), (np.trace(now.T @ axes) - 1) / 2
            angle = math.atan2(sine, cosine)  # the sine alone calls a hand that is the wrong way round a right one
            lean = lean / sine * angle if sine > 1e-6 else now[:, 0] * angle
            if np.linalg.norm(off) < 0.0008 and angle < 0.01:
                return joints
            move, spin = np.zeros((3, self.model.nv)), np.zeros((3, self.model.nv))
            self.mujoco.mj_jacSite(self.model, self.data, move, spin, site)
            jac = np.vstack([move, 0.3 * spin])[:, self.columns[arm]]
            error = np.concatenate([off, 0.3 * lean])
            step = jac.T @ np.linalg.solve(jac @ jac.T + 1e-4 * np.eye(6), error)
            joints[free] = np.clip(joints[free] + np.clip(step, -0.2, 0.2), low, high)
        return None

    def path(self, pose, goals, *, seconds_each_metre=4.0, rate=30, step=0.05):
        """Setpoints that take one or both hands to `goals` = {arm: (place, down, turn, twist)}, and whether straight.

        In a straight line where the arm can, else by the shortest swing of its joints. Raises `Unreachable`.
        """
        np, start = self.np, [float(x) for x in pose]
        begins = self.hands(start)
        with self.lock:
            far = max(float(np.linalg.norm(np.asarray(goal[0]) - begins[arm][0])) for arm, goal in goals.items())
            goals = {arm: (place, self._axes(*lean)) for arm, (place, *lean) in goals.items()}
            for arm, (place, axes) in goals.items():
                if np.trace(self._able(arm, place, axes).T @ axes) < 2.97:  # 10 degrees
                    raise Unreachable(f"The {('left', 'right')[arm]} hand can only point away from its foot, or straight down.")
            corners = self._straight(start, begins, goals, far)
            straight = corners is not None
            if not straight:
                corners = [list(start)]
                for arm, (place, axes) in goals.items():
                    joints = self._anywhere(start, arm, place, axes)
                    if joints is None:
                        raise Unreachable(f"The {('left', 'right')[arm]} hand cannot get there like that.")
                    corners[0][self.row.turns[arm]] = joints
        return self.timed(start, corners, far * seconds_each_metre, rate, step), straight

    def _straight(self, start, begins, goals, far):
        np = self.np
        self._place(start)
        axes = {arm: self.data.site_xmat[self.sites[arm]].reshape(3, 3).copy() for arm in goals}
        ends, parts = {}, max(1, math.ceil(far / 0.01))
        for arm, (place, wanted) in goals.items():
            if self.five:  # from how far down and how far rolled to the same at the end, the nearer way of the two for fingers
                _, *begin = self._seen(arm, begins[arm][0], axes[arm])
                ways = [self._seen(arm, place, wanted * np.array([grip, grip, 1]))[1:] for grip in (1, -1)]
                ways = [(down, roll + 360 * round((begin[1] - roll) / 360)) for down, roll in ways]
                ends[arm] = begin, min(ways, key=lambda way: abs(way[1] - begin[1]))
                parts = max(parts, math.ceil(max(abs(a - b) for a, b in zip(*ends[arm])) / 4))
                continue
            if wanted[:, 0] @ axes[arm][:, 0] < 0:  # the same grip, half a turn nearer
                wanted = wanted * np.array([-1, -1, 1])
            ends[arm] = wanted
            angle = math.acos(min(max((np.trace(wanted @ axes[arm].T) - 1) / 2, -1), 1))
            parts = max(parts, math.ceil(angle / 0.07))
        corners, last = [], list(start)
        for n in range(1, parts + 1):
            for arm, (place, *_) in goals.items():
                where = np.asarray(begins[arm][0]) * (1 - n / parts) + np.asarray(place) * n / parts
                if self.five:
                    down, roll = (a + (b - a) * n / parts for a, b in zip(*ends[arm]))
                    aim = self._axes(down, self._heading(arm, where, roll), roll)
                else:
                    aim = self._between(axes[arm], ends[arm], n / parts)
                joints = self._solve(last, arm, where, aim)
                if joints is None or max(abs(joints - np.array(last[self.row.turns[arm]]))) > 0.5:
                    return None
                last[self.row.turns[arm]] = [float(x) for x in joints]
            corners.append(list(last))
        return corners

    def _seen(self, arm, place, axes):
        """For five joints: where such an arm points when its hand is there, how far down that hand points, and its roll."""
        ahead, across, way = axes[:, 2], axes[:, 0], self.bearing(arm, place)
        for _ in range(4):
            out = self.np.array([math.cos(math.radians(way)), math.sin(math.radians(way)), 0.0])
            side = self.np.array([-out[1], out[0], 0.0])
            roll = math.degrees(math.atan2(across @ self.np.cross(ahead, side), across @ side))
            way = self._heading(arm, place, roll)
        return way, math.degrees(math.atan2(-ahead[2], ahead @ out)), roll

    def _heading(self, arm, place, roll):
        """Its fingertips lie a little beside its last axis, so it points a little past them."""
        beside = self.beside * math.cos(math.radians(roll)) / max(math.dist(place[:2], self._pan(arm)), 0.03)
        return self.bearing(arm, place) - math.degrees(math.asin(beside))

    def _able(self, arm, place, axes):
        """These axes as near as an arm can have them there. Only five joints cannot have all of them."""
        if not self.five:
            return axes
        way, down, roll = self._seen(arm, place, axes)
        return self._axes(down, way, roll)

    def _anywhere(self, pose, arm, place, axes):
        """The nearest joint angles for a place, wherever the arm is now."""
        np, best = self.np, None
        low, high = np.array(self.range[arm]).T
        now = np.array(pose[self.row.turns[arm]])
        if self.arm.tilts:
            tries = [self.arm.mirror(bend) if arm else bend for bend in self.arm.bends]
        else:
            tries = [[ahead, *bend] for ahead in (now[0], self.way * self._bearing(arm, place)) for bend in self.arm.bends]
        for one in tries:
            for grip in (1, -1):
                trial = list(pose)
                trial[self.row.turns[arm]] = np.clip(one, low, high)
                joints = self._solve(trial, arm, place, self._able(arm, place, axes * np.array([grip, grip, 1])))
                if joints is not None and (best is None or abs(joints - now).max() < abs(best - now).max()):
                    best = joints
        return None if best is None else [float(x) for x in best]

    def _bearing(self, arm, place):
        """Which way a place lies from the foot of an arm, in radians to the left of where that arm faces."""
        foot, (x, y) = self.model.body(("left_base", "right_base")[arm]), self._pan(arm)
        turned = 2 * math.atan2(foot.quat[3], foot.quat[0])
        away = math.atan2(place[1] - y, place[0] - x) - turned
        return (away + math.pi) % (2 * math.pi) - math.pi

    def _pan(self, arm):
        """Where the first joint of an arm turns, on the table."""
        foot, ahead = self.model.body(("left_base", "right_base")[arm]), self.arm.pan
        turned = 2 * math.atan2(foot.quat[3], foot.quat[0])
        return foot.pos[0] + ahead * math.cos(turned), foot.pos[1] + ahead * math.sin(turned)

    def bearing(self, arm, place):
        """The `turn` with which a leaning hand reaches a place most easily."""
        return math.degrees(self._bearing(arm, place) + 2 * math.atan2(self.model.body(
            ("left_base", "right_base")[arm]).quat[3], self.model.body(("left_base", "right_base")[arm]).quat[0]))

    def _between(self, a, b, share):
        """Part of the turn from one set of axes to another."""
        np = self.np
        turn = b @ a.T
        angle = math.acos(min(max((np.trace(turn) - 1) / 2, -1), 1))
        if angle < 1e-6:
            return b
        axis = np.array([turn[2, 1] - turn[1, 2], turn[0, 2] - turn[2, 0], turn[1, 0] - turn[0, 1]]) / (2 * math.sin(angle))
        x, y, z = axis
        cross = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
        part = angle * share
        return (np.eye(3) + math.sin(part) * cross + (1 - math.cos(part)) * cross @ cross) @ a

    @staticmethod
    def timed(start, corners, seconds, rate, step):
        """Setpoints through these poses with a soft start and end, and no joint faster than `step` a setpoint."""
        points = [start, *corners]
        way = [0.0]
        for a, b in zip(points, corners):
            way.append(way[-1] + max(max(abs(x - y) for x, y in zip(a, b)), 1e-6))
        count = max(3, math.ceil(max(seconds, 1.5 * way[-1] / step / rate) * rate))
        rows, k = [], 0
        for n in range(1, count + 1):
            share = n / count
            at = share * share * (3 - 2 * share) * way[-1]
            while k < len(corners) - 1 and way[k + 1] < at:
                k += 1
            part = min(max((at - way[k]) / (way[k + 1] - way[k]), 0), 1)
            rows.append([a + (b - a) * part if part < 1 else b for a, b in zip(points[k], points[k + 1])])  # rounded, the last one can lie beyond a joint's stop
        return rows
