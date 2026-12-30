"""Passive bridges for existing SDK sessions. No discovery by opening a
device, enabling motors, homing, changing a mode or taking control.
Identity/serial and installed tool are independently checked by the installer.
A sample cannot certify geometry or authorize a motion.
"""

from __future__ import annotations

from dataclasses import dataclass
import math

from .files import Trouble
from .workcell import xarm_reading

SO = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")


@dataclass(frozen=True)
class Feedback:
    radians: tuple
    grip: float | None
    unit: str | None
    stamps: tuple = ()
    simulation: bool | None = None


class PiperFrames:
    """Passively observe a verified PiPER V2 default-ID channel using the
    manufacturer's parser. Feed only received python-can messages. Poll
    with wall time on the same clock as Message.timestamp. The aggregated
    SDK joint timestamp alone cannot identify a silent pair of joints.
    """

    def __init__(self, channel):
        from threading import Lock
        from piper_sdk.protocol.protocol_v2.piper_protocol_v2 import CanIDPiper, C_PiperParserV2, PiperMessage

        if not isinstance(channel, str) or not channel.strip():
            raise ValueError("Identify the assigned CAN channel.")
        self.channel = channel
        self._lock, self._fault = Lock(), False
        self._decoder, self._state = C_PiperParserV2(), PiperMessage()
        self._stamp = {
            group.value: 0.0
            for group in (
                CanIDPiper.ARM_STATUS_FEEDBACK,
                CanIDPiper.ARM_JOINT_FEEDBACK_12,
                CanIDPiper.ARM_JOINT_FEEDBACK_34,
                CanIDPiper.ARM_JOINT_FEEDBACK_56,
                CanIDPiper.ARM_GRIPPER_FEEDBACK,
            )
        }

    def feed(self, frame):
        with self._lock:
            if self._fault:
                raise Trouble("Check the PiPER bus and reconnect locally.")
            try:
                if frame.channel != self.channel or frame.is_error_frame or not frame.is_rx:
                    raise ValueError
                group = frame.arbitration_id
                if group not in self._stamp:
                    return False
                if (
                    frame.is_extended_id
                    or frame.is_remote_frame
                    or frame.is_fd
                    or frame.dlc != 8
                    or len(frame.data) != 8
                    or not math.isfinite(frame.timestamp)
                    or frame.timestamp <= self._stamp[group]
                ):
                    raise ValueError
                if not self._decoder.DecodeMessage(frame, self._state):
                    raise ValueError
                status = self._state.arm_status_msgs
                hand = self._state.gripper_feedback.foc_status
                if (
                    status.err_code
                    or status.arm_status
                    or hand.voltage_too_low
                    or hand.motor_overheating
                    or hand.driver_overcurrent
                    or hand.driver_overheating
                    or hand.sensor_status
                    or hand.driver_error_status
                ):
                    raise ValueError
                self._stamp[group] = frame.timestamp
                return True
            except Exception as error:
                self._fault = True
                raise Trouble("Check the PiPER channel, controller and gripper feedback.") from error

    def sample(self, now, deadline):
        with self._lock:
            stamps = tuple(self._stamp.values())
            if self._fault or any(t <= 0 or not 0 <= now - t <= deadline for t in stamps):
                raise Trouble("Wait for current status, all six PiPER joints and the gripper.")
            joints = self._state.arm_joint_feedback
            return Feedback(
                tuple(math.radians(getattr(joints, f"joint_{i}") / 1000) for i in range(1, 7)),
                self._state.gripper_feedback.grippers_angle / 1_000_000,
                "m",
                stamps,
            )


def _so101(arm):
    if not (arm.is_connected and arm.is_calibrated and arm.config.use_degrees):
        raise Trouble("Check the SO-101 connection, calibration and joint units.")
    if any(
        arm.bus.motors[k].id != i or arm.bus.motors[k].model != "sts3215"
        for i, k in enumerate((*SO, "gripper"), 1)
    ):
        raise Trouble("The SO-101 motors do not match the assigned follower.")
    obs = arm.get_observation()
    return Feedback(tuple(math.radians(obs[k + ".pos"]) for k in SO), obs["gripper.pos"] / 100, "fraction")


def _franka(arm, hand):
    a = arm.read_once()
    if a.current_errors or a.robot_mode.name not in ("Idle", "Move"):
        raise Trouble("Check the Franka controller mode and errors.")
    if hand is None:
        return Feedback(tuple(a.q), None, None, (a.time.to_sec(),))
    g = hand.read_once()
    if not 0 <= g.width <= g.max_width:
        raise Trouble("Check the hand on the Franka arm.")
    return Feedback(tuple(a.q), g.width, "m", (a.time.to_sec(), g.time.to_sec()))


class Reader:
    """Caller supplies the separately verified device identity, physical
    limits in radians and polling deadline in seconds. A disconnect, stale
    sample or fault latches until a new reader is commissioned.
    """

    def __init__(self, family, serial, limits, deadline):
        n = {"fr3": 7, "so101": 5, "piper": 6, "xarm6": 6, "lite6": 6}.get(family)
        if (
            not serial
            or not n
            or len(limits) != n
            or not 0 < deadline <= 2
            or any(not (math.isfinite(a) and math.isfinite(b) and a < b) for a, b in limits)
        ):
            raise ValueError("Missing device identity, limits or polling interval.")
        self.family, self.serial, self.limits, self.deadline = family, serial, tuple(map(tuple, limits)), deadline
        self.last, self.stamps, self.stopped = None, (), False
        self.simulation = None

    def poll(self, arm, serial, now, hand=None):
        if self.stopped:
            raise Trouble("Review the fault and reconnect locally.")
        self.stopped = True
        try:
            if (
                serial != self.serial
                or not math.isfinite(now)
                or self.last is not None
                and not 0 < now - self.last <= self.deadline
            ):
                raise Trouble("Check the device identity or a gap in feedback.")
            if self.family == "fr3":
                f = _franka(arm, hand)
            elif self.family == "so101":
                f = _so101(arm)
            elif self.family == "piper":
                if not isinstance(arm, PiperFrames):
                    raise Trouble("Confirm each PiPER feedback frame on the assigned channel.")
                f = arm.sample(now, self.deadline)
            else:
                stamp, _, _, fault, sim, q, _ = xarm_reading(arm, self.family)
                if fault:
                    raise Trouble("Check the UFACTORY arm and its controller.")
                f = Feedback(tuple(q), None, None, (stamp,), bool(sim))
            if (
                len(f.radians) != len(self.limits)
                or any(not a <= q <= b for q, (a, b) in zip(f.radians, self.limits))
                or f.grip is not None
                and not 0 <= f.grip <= (1 if f.unit == "fraction" else 0.25)
                or any(not math.isfinite(t) or t < 0 for t in f.stamps)
                or self.last is not None
                and f.simulation != self.simulation
                or self.last is not None
                and (
                    len(f.stamps) != len(self.stamps) or any(t <= prior for t, prior in zip(f.stamps, self.stamps))
                )
            ):
                raise Trouble("The feedback repeated or is outside the configured range.")
        except Trouble:
            raise
        except Exception as error:
            raise Trouble("Check the controller and SDK connection.") from error
        self.simulation = f.simulation
        self.stopped, self.stamps, self.last = False, f.stamps, now
        return f

    def close(self):
        self.stopped = True
