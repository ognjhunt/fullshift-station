"""A simulated robot cell: one or two arms on a bench, loose objects, fixtures and cameras.

Physics and pictures come from MuJoCo. The robot models are the public ones in MuJoCo Menagerie.
What is simulated honestly: the arm's shape and reach, its motors following their targets, gravity,
objects resting, sliding, toppling and falling, and what each camera would see.
What is simplified: holding. When the gripper closes on an object the object is carried rigidly with
the gripper until it opens, instead of being held by finger friction.
"""
import io
import math
from pathlib import Path

import mujoco
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
MENAGERIE = ROOT / "assets" / "menagerie"
GRIPPER_2F85 = dict(xml="robotiq_2f85/2f85.xml", prefix="grip/", act="grip/fingers_actuator", open=0.0, closed=255.0,
                    tcp=("site", "grip/pinch"))

# reach: rough working radius in metres, used to lay the bench out. approach: the direction the gripper points, in the tool's own frame.
ROBOTS = {
    "ur5e": dict(xml="universal_robots_ur5e/ur5e.xml", attach_site="attachment_site", gripper=GRIPPER_2F85, approach=[0, 0, 1],
                 reach=0.80, label="Universal Robots UR5e with a Robotiq 2F-85 gripper"),
    "ur10e": dict(xml="universal_robots_ur10e/ur10e.xml", attach_site="attachment_site", gripper=GRIPPER_2F85, approach=[0, 0, 1],
                  reach=1.10, label="Universal Robots UR10e with a Robotiq 2F-85 gripper"),
    "crx5ia": dict(xml="fanuc_crx5ia/crx5ia.xml", attach_site="attachment_site", gripper=GRIPPER_2F85, approach=[0, 0, 1],
                   reach=0.85, label="FANUC CRX-5iA with a Robotiq 2F-85 gripper"),
    "iiwa14": dict(xml="kuka_iiwa_14/iiwa14.xml", attach_site="attachment_site", gripper=GRIPPER_2F85, approach=[0, 0, 1],
                   reach=0.80, label="KUKA LBR iiwa 14 with a Robotiq 2F-85 gripper"),
    "panda": dict(xml="franka_emika_panda/panda.xml", grip_act="actuator8", grip_open=255.0, grip_closed=0.0,
                  tcp=("body", "hand", [0, 0, 0.1034]), approach=[0, 0, 1], reach=0.75, label="Franka Emika Panda"),
    "xarm7": dict(xml="ufactory_xarm7/xarm7.xml", grip_act="gripper", grip_open=0.0, grip_closed=255.0,
                  tcp=("site", "link_tcp"), approach=[0, 0, 1], reach=0.65, label="UFACTORY xArm 7"),
    # A hobby arm: five joints, so it can only point its gripper straight down close to the bench, and it sags a little.
    "so101": dict(xml="robotstudio_so101/so101.xml", grip_act="gripper", grip_open=1.4, grip_closed=0.0,
                  tcp=("site", "gripperframe"), approach=[1, 0, 0], reach=0.36, safe_z=0.105, ready_at=[0.20, 0.0, 0.13],
                  ready_down=False, gravity_hold=0.92, label="SO-101 follower arm"),
}

# A hand-written three-axis gantry with a suction cup. Its motors are steppers with no feedback, so the controller can
# only ever report where it believes it is. It parks in a corner, out of the cameras' way.
ROBOTS["gantry"] = dict(file=str(Path(__file__).resolve().parent / "models" / "gantry.xml"), grip_act="vacuum", grip_open=0.0,
                        grip_closed=0.004, tcp=("site", "tip"), approach=[0, 0, 1], reach=0.76, grasp="top", safe_z=0.20,
                        ready_at=[0.22, 0.38, 0.22], label="three-axis gantry with a suction cup")

COLORS = {"red": (0.82, 0.12, 0.10), "green": (0.13, 0.60, 0.22), "blue": (0.10, 0.30, 0.80), "yellow": (0.95, 0.78, 0.08),
          "orange": (0.95, 0.45, 0.05), "purple": (0.50, 0.20, 0.65), "white": (0.93, 0.93, 0.90), "black": (0.08, 0.08, 0.08),
          "pink": (0.95, 0.45, 0.62), "grey": (0.55, 0.56, 0.58), "teal": (0.05, 0.55, 0.55), "brown": (0.45, 0.30, 0.18)}


def look_at(pos, target, up=(0, 0, 1)):
    """xyaxes for a MuJoCo camera at pos looking at target."""
    forward = np.asarray(target, float) - np.asarray(pos, float)
    forward /= np.linalg.norm(forward)
    up = np.asarray(up, float)
    if abs(float(forward @ up)) > 0.98:                      # looking straight down or up: pick another "up"
        up = np.array([1.0, 0.0, 0.0])
    right = np.cross(forward, up)
    right /= np.linalg.norm(right)
    true_up = np.cross(right, forward)
    return " ".join(f"{v:.5f}" for v in (*right, *true_up))


def quat_mul(a, b):
    out = np.zeros(4)
    mujoco.mju_mulQuat(out, np.asarray(a, float), np.asarray(b, float))
    return out


def quat_inv(a):
    out = np.zeros(4)
    mujoco.mju_negQuat(out, np.asarray(a, float))
    return out


def rotate(quat, vec):
    out = np.zeros(3)
    mujoco.mju_rotVecQuat(out, np.asarray(vec, float), np.asarray(quat, float))
    return out


class Cell:
    def __init__(self, spec):
        self.spec = spec
        self.rng = np.random.default_rng(spec.get("seed", 0))
        self.robot = ROBOTS[spec["robot"]]
        self.reach = self.robot["reach"]
        self.fixtures = {}            # name -> dict(kind, center, size ...), filled while the bench is laid out
        self.objects = {}             # name -> dict(shape, size, color, body id ...)
        self.cameras = {c["name"]: dict(c) for c in spec.get("cameras", [])}
        self.model = self._build()
        self.data = mujoco.MjData(self.model)
        self.scratch = mujoco.MjData(self.model)
        self._index()
        self.held = None              # (object name, position and rotation relative to the tool)
        self.time_offset = 0.0
        self.renderers = {}
        self.frozen = {}              # camera name -> the JPEG it keeps returning
        self.fault = dict(spec.get("robot_faults") or {})
        self.cam_fault = {name: dict(value) for name, value in (spec.get("camera_faults") or {}).items()}
        self.believed = None          # joint targets as the controller believes them
        self.sent = None              # joint targets that really go out (differs after a move made through a wrongly set-up frame)
        self.gripper_believed = "open"
        self.reset()

    # ------------------------------------------------------------------ building the scene

    def _build(self):
        arm = mujoco.MjSpec.from_file(self.robot.get("file") or str(MENAGERIE / self.robot["xml"]))
        gripper = self.robot.get("gripper")
        if gripper:
            hand = mujoco.MjSpec.from_file(str(MENAGERIE / gripper["xml"]))
            arm.attach(hand, prefix=gripper["prefix"], site=arm.site(self.robot["attach_site"]))
        for key in list(arm.keys):
            arm.delete(key)
        hold = self.spec.get("gravity_hold", self.robot.get("gravity_hold", 1.0))
        for body in arm.bodies:
            body.gravcomp = hold
        env = mujoco.MjSpec.from_string(self._bench_xml())
        mount = self.spec.get("mount") or {}
        frame = env.worldbody.add_frame(pos=mount.get("pos", [0, 0, 0]),
                                        quat=[math.cos(math.radians(mount.get("yaw", 0)) / 2), 0, 0,
                                              math.sin(math.radians(mount.get("yaw", 0)) / 2)])
        env.attach(arm, prefix="", frame=frame)
        return env.compile()

    def _bench_xml(self):
        R = self.reach
        spec = self.spec
        light = spec.get("light", 1.0)
        v1 = spec.get("look") == "v1"                      # the first station was built with the brighter look; keep it as it was
        bench = spec.get("bench_color", [0.80, 0.78, 0.72] if v1 else [0.66, 0.63, 0.57])
        amb, head = (0.32 * light, 0.25 * light) if v1 else (0.34 * light, 0.10 * light)
        key, fill = (0.75 * light, 0.28 * light) if v1 else (0.50 * light, 0.18 * light)
        parts = [f"""
<mujoco model="cell">
  <compiler angle="radian"/>
  <option integrator="implicitfast" cone="elliptic" impratio="10" timestep="0.002"/>
  <visual>
    <global offwidth="1920" offheight="1080"/>
    <quality shadowsize="4096"/>
    <headlight ambient="{amb:.3f} {amb:.3f} {amb:.3f}" diffuse="{head:.3f} {head:.3f} {head:.3f}" specular="0 0 0"/>
    <map znear="0.01"/>
  </visual>
  <asset>
    <texture name="sky" type="skybox" builtin="flat" rgb1="0.78 0.80 0.82" rgb2="0.78 0.80 0.82" width="64" height="64"/>
    <texture name="floor" type="2d" builtin="checker" rgb1="0.33 0.34 0.36" rgb2="0.30 0.31 0.33" width="256" height="256"/>
    <material name="floor" texture="floor" texrepeat="6 6" reflectance="0.05"/>
    <material name="bench" rgba="{bench[0]} {bench[1]} {bench[2]} 1" reflectance="0.03"/>
    <material name="wall" rgba="0.86 0.86 0.84 1"/>
    <material name="steel" rgba="0.55 0.57 0.60 1" reflectance="0.15"/>
  </asset>
  <default>
    <default class="loose"><geom condim="4" friction="1.0 0.02 0.001" solref="0.004 1" density="600"/></default>
    <default class="fixed"><geom condim="3" friction="0.9 0.02 0.001"/></default>
  </default>
  <worldbody>
    <light name="ceiling" directional="true" pos="{0.5 * R:.3f} -0.3 2.4" dir="0.15 0.25 -1" diffuse="{key:.3f} {key:.3f} {0.96 * key:.3f}" castshadow="true"/>
    <light name="fill" pos="{1.6 * R:.3f} 1.2 1.6" dir="-0.6 -0.5 -0.6" diffuse="{fill:.3f} {fill:.3f} {1.05 * fill:.3f}" castshadow="false"/>
    <geom name="floor" type="plane" size="6 6 0.1" pos="0 0 -0.78" material="floor"/>
    <geom name="wall_back" type="box" size="0.02 3 1.6" pos="{-0.9 * R - 0.3:.3f} 0 0.8" material="wall"/>
    <geom name="wall_left" type="box" size="3 0.02 1.6" pos="0.5 {1.9 * R + 0.5:.3f} 0.8" material="wall"/>
    <geom name="bench" class="fixed" type="box" size="{1.05 * R:.3f} {1.25 * R:.3f} 0.02" pos="{0.55 * R:.3f} 0 -0.02" material="bench"/>
    <geom name="bench_leg1" type="box" size="0.03 0.03 0.38" pos="{-0.4 * R:.3f} {1.15 * R:.3f} -0.42" material="steel"/>
    <geom name="bench_leg2" type="box" size="0.03 0.03 0.38" pos="{-0.4 * R:.3f} {-1.15 * R:.3f} -0.42" material="steel"/>
    <geom name="bench_leg3" type="box" size="0.03 0.03 0.38" pos="{1.5 * R:.3f} {1.15 * R:.3f} -0.42" material="steel"/>
    <geom name="bench_leg4" type="box" size="0.03 0.03 0.38" pos="{1.5 * R:.3f} {-1.15 * R:.3f} -0.42" material="steel"/>
"""]
        for fixture in spec.get("fixtures", []):
            parts.append(self._fixture_xml(fixture))
        for item in spec.get("objects", []):
            parts.append(self._object_xml(item))
        for extra in spec.get("clutter", []):
            parts.append(self._clutter_xml(extra))
        for cam in self.cameras.values():
            pos, target = cam["pos"], cam["target"]
            parts.append(f'    <camera name="{cam["name"]}" pos="{pos[0]:.4f} {pos[1]:.4f} {pos[2]:.4f}" '
                         f'xyaxes="{look_at(pos, target)}" fovy="{cam.get("fovy", 50)}"/>\n')
        parts.append("  </worldbody>\n</mujoco>\n")
        return "".join(parts)

    def _fixture_xml(self, fixture):
        name, kind = fixture["name"], fixture["kind"]
        cx, cy = fixture["center"]
        sx, sy = fixture["size"]                # full width in x and y
        rgb = COLORS.get(fixture.get("color", "grey"), (0.5, 0.5, 0.5))
        col = f'{rgb[0]} {rgb[1]} {rgb[2]} 1'
        self.fixtures[name] = dict(fixture)
        if kind == "tray":                      # a shallow plate with a low rim
            t, rim = 0.004, fixture.get("rim", 0.012)
            self.fixtures[name]["top"] = 2 * t
            out = [f'    <geom name="{name}_plate" class="fixed" type="box" size="{sx / 2:.4f} {sy / 2:.4f} {t}" pos="{cx:.4f} {cy:.4f} {t}" rgba="{col}"/>\n']
            for tag, (ox, oy, hx, hy) in {"n": (0, sy / 2, sx / 2, 0.003), "s": (0, -sy / 2, sx / 2, 0.003),
                                           "e": (sx / 2, 0, 0.003, sy / 2), "w": (-sx / 2, 0, 0.003, sy / 2)}.items():
                out.append(f'    <geom name="{name}_rim_{tag}" class="fixed" type="box" size="{hx:.4f} {hy:.4f} {rim / 2 + t:.4f}" '
                           f'pos="{cx + ox:.4f} {cy + oy:.4f} {rim / 2 + t:.4f}" rgba="{col}"/>\n')
            return "".join(out)
        if kind == "bin":                       # an open box
            h, wall = fixture.get("height", 0.07), 0.004
            self.fixtures[name]["top"] = 0.004
            alpha = fixture.get("alpha", 1)
            col = f'{rgb[0]} {rgb[1]} {rgb[2]} {alpha}'
            out = [f'    <geom name="{name}_floor" class="fixed" type="box" size="{sx / 2:.4f} {sy / 2:.4f} 0.002" pos="{cx:.4f} {cy:.4f} 0.002" rgba="{col}"/>\n']
            for tag, (ox, oy, hx, hy) in {"n": (0, sy / 2, sx / 2, wall / 2), "s": (0, -sy / 2, sx / 2, wall / 2),
                                           "e": (sx / 2, 0, wall / 2, sy / 2), "w": (-sx / 2, 0, wall / 2, sy / 2)}.items():
                out.append(f'    <geom name="{name}_wall_{tag}" class="fixed" type="box" size="{hx:.4f} {hy:.4f} {h / 2:.4f}" '
                           f'pos="{cx + ox:.4f} {cy + oy:.4f} {h / 2:.4f}" rgba="{col}"/>\n')
            return "".join(out)
        if kind == "pad":                       # a flat marked area: a pallet board, a slot on it, a label plate
            top = fixture.get("thick", 0.002)
            self.fixtures[name]["top"] = top
            return (f'    <geom name="{name}_pad" class="fixed" type="box" size="{sx / 2:.4f} {sy / 2:.4f} {top / 2:.5f}" pos="{cx:.4f} {cy:.4f} {top / 2:.5f}" '
                    f'rgba="{col}"/>\n')
        raise ValueError(f"unknown fixture kind {kind!r}")

    def _geom_xml(self, shape, size, col, extra=""):
        if shape == "box":
            return f'<geom class="loose" type="box" size="{size[0] / 2:.4f} {size[1] / 2:.4f} {size[2] / 2:.4f}" rgba="{col}" {extra}/>'
        if shape == "cylinder":
            return f'<geom class="loose" type="cylinder" size="{size[0] / 2:.4f} {size[2] / 2:.4f}" rgba="{col}" {extra}/>'
        if shape == "sphere":
            return f'<geom class="loose" type="sphere" size="{size[0] / 2:.4f}" rgba="{col}" {extra}/>'
        raise ValueError(f"unknown shape {shape!r}")

    def _object_xml(self, item):
        name = item["name"]
        rgb = COLORS.get(item.get("color", "red"), (0.8, 0.1, 0.1))
        size = item["size"]
        self.objects[name] = dict(item)
        x, y, z = item["pos"]
        yaw = math.radians(item.get("yaw", 0))
        return (f'    <body name="{name}" pos="{x:.4f} {y:.4f} {z:.4f}" quat="{math.cos(yaw / 2):.5f} 0 0 {math.sin(yaw / 2):.5f}">'
                f'<freejoint name="{name}_free"/>{self._geom_xml(item.get("shape", "box"), size, f"{rgb[0]} {rgb[1]} {rgb[2]} 1")}</body>\n')

    def _clutter_xml(self, extra):
        rgb = COLORS.get(extra.get("color", "grey"), (0.5, 0.5, 0.5))
        x, y, z = extra["pos"]
        sx, sy, sz = extra["size"]
        return (f'    <geom name="{extra["name"]}" class="fixed" type="box" size="{sx / 2:.4f} {sy / 2:.4f} {sz / 2:.4f}" '
                f'pos="{x:.4f} {y:.4f} {z:.4f}" rgba="{rgb[0]} {rgb[1]} {rgb[2]} {extra.get("alpha", 1)}"/>\n')

    def _index(self):
        m, robot = self.model, self.robot
        gripper = robot.get("gripper") or {}
        self.grip_act = m.actuator(gripper.get("act") or robot["grip_act"]).id
        self.grip_open = gripper.get("open", robot.get("grip_open"))
        self.grip_closed = gripper.get("closed", robot.get("grip_closed"))
        self.arm_act = [i for i in range(m.nu) if i != self.grip_act]
        self.arm_jnt = [int(m.actuator_trnid[i, 0]) for i in self.arm_act]
        self.arm_names = [m.joint(j).name for j in self.arm_jnt]
        self.arm_qadr = np.array([m.jnt_qposadr[j] for j in self.arm_jnt])
        self.arm_dadr = np.array([m.jnt_dofadr[j] for j in self.arm_jnt])
        self.arm_lo = np.array([m.jnt_range[j, 0] if m.jnt_limited[j] else -2 * math.pi for j in self.arm_jnt])
        self.arm_hi = np.array([m.jnt_range[j, 1] if m.jnt_limited[j] else 2 * math.pi for j in self.arm_jnt])
        tcp = gripper.get("tcp") or robot["tcp"]
        if tcp[0] == "site":
            site = m.site(tcp[1])
            self.tcp_body, self.tcp_local = int(site.bodyid[0]), np.array(site.pos)
            self.tcp_local_quat = np.array(site.quat)
        else:
            self.tcp_body, self.tcp_local = m.body(tcp[1]).id, np.array(tcp[2], float)
            self.tcp_local_quat = np.array([1.0, 0, 0, 0])
        for name, item in self.objects.items():
            body = m.body(name)
            item["body"] = body.id
            item["qadr"] = int(m.jnt_qposadr[m.body_jntadr[body.id]])
            item["dadr"] = int(m.jnt_dofadr[m.body_jntadr[body.id]])

    # ------------------------------------------------------------------ kinematics

    def tcp(self, data=None):
        """Where the tool point is and which way the tool's axes point, in the world."""
        d = self.data if data is None else data
        quat = quat_mul(d.xquat[self.tcp_body], self.tcp_local_quat)
        return d.xpos[self.tcp_body] + rotate(d.xquat[self.tcp_body], self.tcp_local), quat

    def approach_dir(self, data=None):
        _, quat = self.tcp(data)
        return rotate(quat, self.approach_local)

    def solve(self, pos, down=True, start=None, posture=None, tol=4e-4):
        """Joint angles that put the tool point at pos, pointing down when asked. Returns (angles, error in metres)."""
        m, d = self.model, self.scratch
        d.qpos[:] = self.data.qpos
        q = np.array(self.believed if start is None else start, float)
        posture = self.ready if posture is None else posture
        jacp, jacr = np.zeros((3, m.nv)), np.zeros((3, m.nv))
        weight = self.rot_weight
        err = 1.0
        for _ in range(400):
            d.qpos[self.arm_qadr] = q
            mujoco.mj_kinematics(m, d)
            mujoco.mj_comPos(m, d)
            point, quat = self.tcp(d)
            mujoco.mj_jac(m, d, jacp, jacr, point, self.tcp_body)
            error, rows = [np.asarray(pos, float) - point], [jacp[:, self.arm_dadr]]
            turn = 0.0
            if down and weight > 0:
                now = rotate(quat, self.approach_local)
                want = np.array([0.0, 0.0, -1.0])
                cross = np.cross(now, want)
                if now @ want < -0.95:                      # pointing straight up: any sideways axis will do
                    cross = np.array([1.0, 0.0, 0.0])
                turn = float(np.linalg.norm(cross))
                error.append(weight * cross)
                rows.append(weight * jacr[:, self.arm_dadr])
            e, J = np.concatenate(error), np.vstack(rows)
            err = float(np.linalg.norm(e[:3]))
            if err < tol and turn < 0.01:
                break
            JJt = J @ J.T
            step = J.T @ np.linalg.solve(JJt + 0.01 * np.eye(len(e)), e)
            pinv = J.T @ np.linalg.solve(JJt + 1e-4 * np.eye(len(e)), np.eye(len(e)))
            step += (np.eye(len(q)) - pinv @ J) @ (0.05 * (posture - q))
            biggest = float(np.max(np.abs(step)))
            if biggest > 0.12:
                step *= 0.12 / biggest
            q = np.clip(q + step, self.arm_lo, self.arm_hi)
        return q, err

    # ------------------------------------------------------------------ reset and stepping

    def reset(self):
        m, d = self.model, self.data
        mujoco.mj_resetData(m, d)
        # Start from the maker's own "home" posture when the model has one, then find the cell's ready posture.
        solo = mujoco.MjModel.from_xml_path(self.robot.get("file") or str(MENAGERIE / self.robot["xml"]))
        start = np.zeros(len(self.arm_jnt))
        if solo.nkey:
            for i, name in enumerate(self.arm_names):
                try:
                    start[i] = solo.key_qpos[0][solo.jnt_qposadr[solo.joint(name).id]]
                except KeyError:
                    pass
        for name, angle in (self.robot.get("start") or {}).items():
            start[self.arm_names.index(name)] = angle
        self.believed = start.copy()
        d.qpos[self.arm_qadr] = start
        mujoco.mj_forward(m, d)
        # Which way does the gripper point? Worked out from the model when the table above does not say.
        if self.robot.get("approach") is not None:
            self.approach_local = np.array(self.robot["approach"], float)
        else:
            self.approach_local = self._guess_approach()
        self.rot_weight = 0.35 if len(self.arm_jnt) >= 6 else 0.12
        R = self.reach
        ready_at = np.array(self.spec.get("ready_at") or self.robot.get("ready_at") or [0.40 * R, 0.0, 0.58 * R])
        self.ready = start.copy()
        self.ready, error = self.solve(ready_at, down=self.robot.get("ready_down", True), start=start, posture=start)
        self.ready_error = error
        self.believed = self.ready.copy()
        self.sent = self.ready.copy()
        d.qpos[self.arm_qadr] = self._actual(self.ready)
        d.ctrl[self.arm_act] = self._actual(self.ready)
        d.ctrl[self.grip_act] = self.grip_open
        self.gripper_believed = "open"
        mujoco.mj_forward(m, d)
        self.fault_ref = self.ready.copy()
        self.step(1.0)

    def _guess_approach(self):
        """The tool axis that points from the wrist towards the fingertips, snapped to the nearest of the tool's own axes."""
        d = self.data
        point, quat = self.tcp(d)
        parent = self.model.body_parentid[self.tcp_body]
        away = point - d.xpos[parent]
        if np.linalg.norm(away) < 1e-6:
            return np.array([0.0, 0.0, 1.0])
        local = rotate(quat_inv(quat), away / np.linalg.norm(away))
        axis = np.zeros(3)
        axis[int(np.argmax(np.abs(local)))] = np.sign(local[int(np.argmax(np.abs(local)))])
        return axis

    def _actual(self, believed):
        """What the motors are really told, given what the controller believes it is asking for."""
        out = np.array(believed, float)
        for name in self.fault.get("reversed", []):
            i = self.arm_names.index(name)
            out[i] = 2 * self.fault_ref_of(i) - out[i]
        for name in self.fault.get("dead", []):
            i = self.arm_names.index(name)
            out[i] = self.fault_ref_of(i)
        for name, gain in (self.fault.get("gain") or {}).items():
            i = self.arm_names.index(name)
            out[i] = self.fault_ref_of(i) + gain * (out[i] - self.fault_ref_of(i))
        return np.clip(out, self.arm_lo, self.arm_hi)

    def fault_ref_of(self, i):
        ref = getattr(self, "fault_ref", None)
        return self.ready[i] if ref is None else ref[i]

    def step(self, seconds):
        m, d = self.model, self.data
        for _ in range(max(1, int(round(seconds / m.opt.timestep)))):
            if self.held:
                self._carry()
            mujoco.mj_step(m, d)
        if self.held:
            self._carry()
            mujoco.mj_forward(m, d)

    def _carry(self):
        name, rel_pos, rel_quat = self.held
        item, d = self.objects[name], self.data
        point, quat = self.tcp()
        d.qpos[item["qadr"]:item["qadr"] + 3] = point + rotate(quat, rel_pos)
        d.qpos[item["qadr"] + 3:item["qadr"] + 7] = quat_mul(quat, rel_quat)
        d.qvel[item["dadr"]:item["dadr"] + 6] = 0

    # ------------------------------------------------------------------ moving

    def move_joints(self, target, speed=1.2, settle=0.25, tick=None, really=None):
        """Drive the arm to joint angles (as the controller believes them), smoothly. tick() is called every 40 ms of cell time.

        `really` is where the motors are in fact sent, when that differs from what the controller believes.
        """
        target = np.clip(np.asarray(target, float), self.arm_lo, self.arm_hi)
        really = target if really is None else np.clip(np.asarray(really, float), self.arm_lo, self.arm_hi)
        start, start_sent = self.believed.copy(), self.sent.copy()
        duration = max(0.35, float(max(np.max(np.abs(target - start)), np.max(np.abs(really - start_sent)))) / speed)
        steps = max(1, int(duration / 0.04))
        for k in range(1, steps + 1):
            s = k / steps
            s = s * s * (3 - 2 * s)
            self.believed = start + s * (target - start)
            self.sent = start_sent + s * (really - start_sent)
            self.data.ctrl[self.arm_act] = self._actual(self.sent)
            self.step(0.04)
            if tick:
                tick()
        self.believed, self.sent = target.copy(), really.copy()
        self.data.ctrl[self.arm_act] = self._actual(self.sent)
        for _ in range(max(1, int(settle / 0.04))):
            self.step(0.04)
            if tick:
                tick()

    def move_to(self, pos, down=True, speed=1.2, tick=None):
        target, error = self.solve(pos, down=down)
        self.move_joints(target, speed=speed, tick=tick)
        return error

    def believed_tcp(self):
        """Where the controller believes the tool point is: forward kinematics on the angles it asked for."""
        d = self.scratch
        d.qpos[:] = self.data.qpos
        d.qpos[self.arm_qadr] = self.believed
        mujoco.mj_kinematics(self.model, d)
        return self.tcp(d)[0]

    def jog(self, delta, tick=None):
        """A small straight move of the tool point, in metres, in the robot's own base frame."""
        delta = np.asarray(delta, float)
        down = self.robot.get("ready_down", True)            # a five-joint arm keeps whatever tilt it has; it cannot hold "straight down" everywhere
        target, error = self.solve(self.believed_tcp() + delta, down=down)
        real = delta.copy()
        turn = math.radians(self.fault.get("frame_yaw", 0))            # a base frame set up rotated
        if turn:
            real = np.array([math.cos(turn) * real[0] - math.sin(turn) * real[1],
                             math.sin(turn) * real[0] + math.cos(turn) * real[1], real[2]])
        real = real * np.asarray(self.fault.get("axis_gain", [1, 1, 1]), float)
        if np.allclose(real, delta):
            really = target + (self.sent - self.believed)             # any earlier difference stays as it was
        else:
            d = self.scratch
            d.qpos[:] = self.data.qpos
            d.qpos[self.arm_qadr] = self.sent
            mujoco.mj_kinematics(self.model, d)
            really, _ = self.solve(self.tcp(d)[0] + real, down=down, start=self.sent)
        self.move_joints(target, speed=0.8, settle=1.2, tick=tick, really=really)
        return error

    def set_gripper(self, closed, tick=None):
        if self.fault.get("gripper_stuck"):
            self.gripper_believed = "closed" if closed else "open"
            self.step(0.5)
            return None
        start, goal = float(self.data.ctrl[self.grip_act]), (self.grip_closed if closed else self.grip_open)
        grabbed = None
        if not closed and self.held:
            self.held = None
        for k in range(1, 13):
            self.data.ctrl[self.grip_act] = start + (goal - start) * k / 12
            self.step(0.04)
            if tick:
                tick()
            if closed and not self.held and k >= 6:
                grabbed = self._try_grab()
        self.gripper_believed = "closed" if closed else "open"
        self.step(0.2)
        return grabbed

    def _try_grab(self):
        point, quat = self.tcp()
        best, best_dist = None, 1e9
        for name, item in self.objects.items():
            center = self.data.xpos[item["body"]]
            dist = float(np.linalg.norm(center - point))
            reach = 0.6 * max(item["size"]) + 0.012
            if dist < reach and dist < best_dist:
                best, best_dist = name, dist
        if best is None:
            return None
        item = self.objects[best]
        inv = quat_inv(quat)
        self.held = (best, rotate(inv, self.data.xpos[item["body"]] - point), quat_mul(inv, self.data.xquat[item["body"]]))
        return best

    # ------------------------------------------------------------------ what is reported

    def reported_joints(self):
        """The joint angles the controller reports. An honest controller reads them back; a blind one repeats what it asked for."""
        if self.fault.get("report") == "honest":
            return np.array(self.data.qpos[self.arm_qadr])
        actual, asked = np.array(self.data.qpos[self.arm_qadr]), self._actual(self.sent)
        return self.believed + (actual - asked)          # includes real following error, hides a wiring or setup fault

    def reported_tcp(self):
        d = self.scratch
        d.qpos[:] = self.data.qpos
        d.qpos[self.arm_qadr] = self.reported_joints()
        mujoco.mj_kinematics(self.model, d)
        return self.tcp(d)[0]

    # ------------------------------------------------------------------ objects

    def where(self, name):
        item = self.objects[name]
        return np.array(self.data.xpos[item["body"]])

    def place(self, name, pos, yaw=0.0):
        item, d = self.objects[name], self.data
        d.qpos[item["qadr"]:item["qadr"] + 3] = pos
        d.qpos[item["qadr"] + 3:item["qadr"] + 7] = [math.cos(math.radians(yaw) / 2), 0, 0, math.sin(math.radians(yaw) / 2)]
        d.qvel[item["dadr"]:item["dadr"] + 6] = 0
        mujoco.mj_forward(self.model, d)

    def respawn(self, rng):
        """Lay the loose objects out afresh, as a person reloading the bench would: same objects, new spots."""
        from layouts import scatter
        area = self.spec["area"]
        names = [n for n in self.objects if not self.objects[n].get("foreign")]
        if "grid" in area:                                   # parts in a nest tray: same places, a little untidy
            spots = [[x + rng.uniform(-1, 1) * area.get("jitter", 0), y + rng.uniform(-1, 1) * area.get("jitter", 0)] for x, y in area["grid"]]
            turns = [float(rng.uniform(-8, 8)) for _ in spots]
        else:
            spots = scatter(rng, len(names), area["x"], area["y"], area["gap"])
            turns = [float(rng.uniform(0, 90)) for _ in spots]
        self.held = None
        for name, spot, turn in zip(names, spots, turns):
            half = self.objects[name]["size"][2] / 2
            self.place(name, [float(spot[0]), float(spot[1]), area.get("lift", 0.0) + half + 0.002], turn)
        for name in self.objects:
            if self.objects[name].get("foreign"):
                self.place(name, [5.0, 5.0 + 0.3 * list(self.objects).index(name), 0.3])
        self.step(0.6)

    def inside(self, name, fixture, margin=0.0):
        """Is the object's centre over the fixture's footprint and resting at its level?"""
        f, p = self.fixtures[fixture], self.where(name)
        cx, cy = f["center"]
        sx, sy = f["size"]
        over = abs(p[0] - cx) <= sx / 2 + margin and abs(p[1] - cy) <= sy / 2 + margin
        height = f.get("height", 0.05) if f["kind"] == "bin" else 0.06
        return bool(over and -0.005 <= p[2] <= height + 4 * max(self.objects[name]["size"]))      # a part resting on a pile in the bin is still in it

    def state(self):
        out = {}
        for name in self.objects:
            p = self.where(name)
            out[name] = {"pos": [round(float(v), 4) for v in p], "held": bool(self.held and self.held[0] == name),
                         "in": [f for f in self.fixtures if self.inside(name, f)], "off_bench": bool(p[2] < -0.05)}
        return out

    # ------------------------------------------------------------------ pictures

    def picture(self, name, now_text=None):
        """One JPEG from a camera, with whatever is wrong with that camera applied."""
        cam, fault = self.cameras[name], self.cam_fault.get(name, {})
        if fault.get("dead"):
            raise ConnectionError(f"camera {name} does not answer")
        if fault.get("frozen") and name in self.frozen:
            return self.frozen[name]
        width, height = cam.get("res", [1280, 720])
        key = (width, height)
        if key not in self.renderers:
            self.renderers[key] = mujoco.Renderer(self.model, height=height, width=width)
        renderer = self.renderers[key]
        cam_id = self.model.camera(name).id
        shift = fault.get("moved")                           # the camera was knocked: [dx, dy, dz, pan degrees]
        saved_pos, saved_quat = self.model.cam_pos[cam_id].copy(), self.model.cam_quat[cam_id].copy()
        if shift:
            self.model.cam_pos[cam_id] = saved_pos + np.array(shift[:3])
            if len(shift) > 3 and shift[3]:
                half = math.radians(shift[3]) / 2
                self.model.cam_quat[cam_id] = quat_mul([math.cos(half), 0, 0, math.sin(half)], saved_quat)
            mujoco.mj_forward(self.model, self.data)
        renderer.update_scene(self.data, camera=name)
        pixels = renderer.render()
        if shift:
            self.model.cam_pos[cam_id], self.model.cam_quat[cam_id] = saved_pos, saved_quat
            mujoco.mj_forward(self.model, self.data)
        image = Image.fromarray(pixels)
        effects = {**cam.get("effects", {}), **fault.get("effects", {})}
        if effects.get("gain"):
            image = Image.fromarray(np.clip(np.asarray(image, np.float32) * effects["gain"], 0, 255).astype(np.uint8))
        if effects.get("blur"):
            image = image.filter(ImageFilter.GaussianBlur(effects["blur"]))
        if effects.get("noise"):
            grain = self.rng.normal(0, effects["noise"], (height, width, 1))
            image = Image.fromarray(np.clip(np.asarray(image, np.float32) + grain, 0, 255).astype(np.uint8))
        if effects.get("mono"):
            image = image.convert("L").convert("RGB")
        if fault.get("blocked"):                             # something hanging in front of the lens
            draw = ImageDraw.Draw(image)
            x0, y0, x1, y1 = fault["blocked"]
            draw.rectangle([x0 * width, y0 * height, x1 * width, y1 * height], fill=(22, 22, 24))
        if effects.get("stamp", True) and now_text:
            draw = ImageDraw.Draw(image)
            draw.rectangle([0, height - 18, 10 + 7 * len(now_text), height], fill=(0, 0, 0))
            draw.text((5, height - 15), now_text, fill=(255, 255, 255))
        out = io.BytesIO()
        image.save(out, "JPEG", quality=cam.get("quality", 86))
        jpeg = out.getvalue()
        if fault.get("frozen"):
            self.frozen[name] = jpeg
        return jpeg
