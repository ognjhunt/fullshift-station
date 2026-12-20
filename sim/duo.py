"""A cell with two arms on one bench.

Built on the one-armed cell: one arm at a time is "in use" (its joints, gripper, tool point and what the controller
believes about it are swapped in), and every move of the one-armed cell then applies to it. Physics, objects and cameras
are shared. An object in either gripper is carried while anything moves.
"""
import math

import mujoco
import numpy as np

from cell import MENAGERIE, ROBOTS, Cell, quat_inv, quat_mul, rotate

SWAPPED = ("arm_act", "arm_jnt", "arm_names", "arm_qadr", "arm_dadr", "arm_lo", "arm_hi", "grip_act", "tcp_body", "tcp_local",
           "tcp_local_quat", "ready", "believed", "sent", "gripper_believed", "held", "fault", "fault_ref", "ready_error")


class DuoCell(Cell):
    def __init__(self, spec):
        self.sides = {}                    # "left" / "right" -> everything that belongs to that arm
        self.using = None
        super().__init__(spec)

    # ------------------------------------------------------------------ building

    def _build(self):
        env = mujoco.MjSpec.from_string(self._bench_xml())
        gap = self.spec.get("arm_gap", 0.55 * self.reach)
        hold = self.spec.get("gravity_hold", self.robot.get("gravity_hold", 1.0))
        for side, y in (("left", gap), ("right", -gap)):
            arm = mujoco.MjSpec.from_file(self.robot.get("file") or str(MENAGERIE / self.robot["xml"]))
            gripper = self.robot.get("gripper")
            if gripper:
                hand = mujoco.MjSpec.from_file(str(MENAGERIE / gripper["xml"]))
                arm.attach(hand, prefix=gripper["prefix"], site=arm.site(self.robot["attach_site"]))
            for key in list(arm.keys):
                arm.delete(key)
            for body in arm.bodies:
                body.gravcomp = hold
            frame = env.worldbody.add_frame(pos=[0, y, 0])
            env.attach(arm, prefix=f"{side}/", frame=frame)
        return env.compile()

    def _index(self):
        m, robot = self.model, self.robot
        gripper = robot.get("gripper") or {}
        for side in ("left", "right"):
            grip_act = m.actuator(f"{side}/" + (gripper.get("act") or robot["grip_act"])).id
            acts = [i for i in range(m.nu) if m.actuator(i).name.startswith(f"{side}/") and i != grip_act]
            jnts = [int(m.actuator_trnid[i, 0]) for i in acts]
            tcp = gripper.get("tcp") or robot["tcp"]
            if tcp[0] == "site":
                site = m.site(f"{side}/{tcp[1]}")
                tcp_body, tcp_local, tcp_quat = int(site.bodyid[0]), np.array(site.pos), np.array(site.quat)
            else:
                tcp_body, tcp_local, tcp_quat = m.body(f"{side}/{tcp[1]}").id, np.array(tcp[2], float), np.array([1.0, 0, 0, 0])
            self.sides[side] = dict(
                arm_act=acts, arm_jnt=jnts, arm_names=[m.joint(j).name.split("/", 1)[1] for j in jnts],
                arm_qadr=np.array([m.jnt_qposadr[j] for j in jnts]), arm_dadr=np.array([m.jnt_dofadr[j] for j in jnts]),
                arm_lo=np.array([m.jnt_range[j, 0] if m.jnt_limited[j] else -2 * math.pi for j in jnts]),
                arm_hi=np.array([m.jnt_range[j, 1] if m.jnt_limited[j] else 2 * math.pi for j in jnts]),
                grip_act=grip_act, tcp_body=tcp_body, tcp_local=tcp_local, tcp_local_quat=tcp_quat,
                ready=None, believed=None, sent=None, gripper_believed="open", held=None,
                fault=dict((self.spec.get("arm_faults") or {}).get(side) or {}), fault_ref=None, ready_error=0.0)
        self.grip_open = gripper.get("open", robot.get("grip_open"))
        self.grip_closed = gripper.get("closed", robot.get("grip_closed"))
        self.approach_local = np.array(robot.get("approach") or [0, 0, 1], float)
        self.rot_weight = 0.35
        for name, item in self.objects.items():
            body = m.body(name)
            item["body"] = body.id
            item["qadr"] = int(m.jnt_qposadr[m.body_jntadr[body.id]])
            item["dadr"] = int(m.jnt_dofadr[m.body_jntadr[body.id]])
        self.use("left")

    def use(self, side):
        """Make one arm the arm that every move applies to."""
        if self.using:
            for key in SWAPPED:
                self.sides[self.using][key] = getattr(self, key, None)
        for key in SWAPPED:
            setattr(self, key, self.sides[side][key])
        self.using = side
        return self

    # ------------------------------------------------------------------ reset and stepping

    def reset(self):
        m, d = self.model, self.data
        self.using = None                      # nothing in use yet: load each arm's own state fresh
        mujoco.mj_resetData(m, d)
        solo = mujoco.MjModel.from_xml_path(self.robot.get("file") or str(MENAGERIE / self.robot["xml"]))
        gap = self.spec.get("arm_gap", 0.55 * self.reach)
        R = self.reach
        for side, y in (("left", gap), ("right", -gap)):
            self.use(side)
            start = np.zeros(len(self.arm_jnt))
            if solo.nkey:
                for i, name in enumerate(self.arm_names):
                    start[i] = solo.key_qpos[0][solo.jnt_qposadr[solo.joint(name).id]]
            self.believed = self.sent = start.copy()
            self.fault_ref = start.copy()
            d.qpos[self.arm_qadr] = start
        mujoco.mj_forward(m, d)
        for side, y in (("left", gap), ("right", -gap)):
            self.use(side)
            self.ready = self.believed.copy()
            self.ready, self.ready_error = self.solve(np.array([0.40 * R, y, 0.58 * R]), start=self.believed, posture=self.believed)
            self.believed, self.sent, self.fault_ref = self.ready.copy(), self.ready.copy(), self.ready.copy()
            d.qpos[self.arm_qadr] = self._actual(self.ready)
            d.ctrl[self.arm_act] = self._actual(self.ready)
            d.ctrl[self.grip_act] = self.grip_open
        self.use("left")
        mujoco.mj_forward(m, d)
        self.step(1.0)

    def step(self, seconds):
        m, d = self.model, self.data
        self.sides[self.using]["held"] = self.held
        for _ in range(max(1, int(round(seconds / m.opt.timestep)))):
            self._carry_all()
            mujoco.mj_step(m, d)
        self._carry_all()
        mujoco.mj_forward(m, d)

    def _carry_all(self):
        d = self.data
        for side, own in self.sides.items():
            held = self.held if side == self.using else own["held"]
            if not held:
                continue
            name, rel_pos, rel_quat = held
            body, local, local_quat = (self.tcp_body, self.tcp_local, self.tcp_local_quat) if side == self.using else (own["tcp_body"], own["tcp_local"], own["tcp_local_quat"])
            quat = quat_mul(d.xquat[body], local_quat)
            point = d.xpos[body] + rotate(d.xquat[body], local)
            item = self.objects[name]
            d.qpos[item["qadr"]:item["qadr"] + 3] = point + rotate(quat, rel_pos)
            d.qpos[item["qadr"] + 3:item["qadr"] + 7] = quat_mul(quat, rel_quat)
            d.qvel[item["dadr"]:item["dadr"] + 6] = 0

    def _carry(self):
        self._carry_all()
