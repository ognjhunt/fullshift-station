"""Optional SDK exerciser. This module constructs only Anvil's own simulated
world and never accepts a hardware handle, external address or CAN port.
Run with anvil-robotics[sim]==2.2.0 in a separate environment.
"""

import math
from contextlib import contextmanager

from .files import Trouble


class OpenYam:
    def __init__(self, runtime, controller, count):
        self.runtime, self.controller, self.count = runtime, controller, count
        self.last, self.closed, self.owned = -1, False, False

    def read(self):
        if self.closed:
            raise Trouble("The simulated controller is disconnected.")
        r = self.runtime
        s = r.latest()
        if (
            r.fault()
            or s.ticks <= self.last
            or len(s.arms) != self.count
            or any(s.unreachable)
            or any(s.status_faults)
            or not all(s.measured)
            or s.limit_clamped_since_activation
            or not all(map(math.isfinite, s.q))
            or any(len(a.joints) != 6 or a.gripper is None or not math.isfinite(a.gripper.opening_m) for a in s.arms)
        ):
            raise Trouble("Check the OpenYAM feedback, drive limits and clock.")
        self.last = s.ticks
        return s

    def claim(self):
        if self.closed or self.owned or self.runtime.active() is not None:
            raise Trouble("This controller is already in use or disconnected.")
        self.runtime.activate(self.controller)
        self.owned = True

    def step(self, q, openings):
        from anvil.control import GripperCommand, JointCommand

        rt = self.runtime
        if self.closed or not self.owned or rt.active() != self.controller.name or rt.fault():
            raise Trouble("Station does not own the active controller.")
        if (
            len(openings) != self.count
            or len(q) != self.count * 7
            or not all(math.isfinite(v) for v in q)
            or not all(0 <= v <= 0.04 for v in openings)
        ):
            raise Trouble("Check the simulated targets and grippers.")
        cmd = JointCommand(q, [0.0] * len(q), [GripperCommand(x) for x in openings])
        rt.check_command(cmd)
        rt.send_command(cmd)
        rt.advance(1)
        feedback = self.read()
        # Limit guards are part of the vendor controller. Report any
        # saturation so a caller never mistakes a target for achieved travel.
        self.limited = feedback.guards_fired_since_activation_actuators
        return feedback

    def stop(self):
        if self.owned and self.runtime.active() == self.controller.name:
            self.runtime.deactivate()
        self.owned = False
        self.closed = True


@contextmanager
def simulation(count):
    from anvil.workcell import WorkcellConfig
    from anvil.control import JointController
    from anvil.control.runtime import Runtime
    from anvil.hw import SimHw
    from anvil.sim import World

    config = {1: WorkcellConfig.OPENYAM_V2_SINGLE, 2: WorkcellConfig.OPENYAM_V2_BIMANUAL}[count]
    world = World(robot=config.robot, lockstep_hz=500)
    try:
        # Start at the last manufacturer home row, away from the folded
        # shipping limits. Release this simulated fixture before testing travel.
        pose = {
            a.first_actuator + i: math.radians(angle)
            for a in config.robot.arms
            for i, angle in enumerate(a.description.home["rows"][-1]["q_deg"])
        }
        world.hold({j.name: pose[j.actuator] for j in config.robot.urdf_joints() if j.actuator in pose})
        hw = SimHw(world)
        hw.enable()
        rt = Runtime(hw, [JointController(config.robot)], rate_hz=500, stepped=True)
        try:
            rt.start()
            rt.advance(3)
            world.hold({})
            session = OpenYam(rt, rt.controller(JointController), count)
            try:
                yield session
            finally:
                session.stop()
        finally:
            rt.stop()
    finally:
        world.close()
