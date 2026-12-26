"""Optional hook for an existing controller. It never creates a connection or moves hardware."""
import math
import time
from pathlib import Path

from .files import write_json
from .robot_check import count, publish_status, take_request

_UNSPECIFIED = object()


def publish(folder, profile, *, connected, calibrated, fault, simulated=_UNSPECIFIED,
            connection=None, movement=None, checked_at=None, arm_results=None, protection=None,
            _reply=None, _health=None):
    """Call from the manufacturer's existing loop every 10 seconds with its current check results."""
    hiwonder = profile.get("driver") == "nexarm" and profile.get("calibration") == "manufacturer"
    if not hiwonder and profile.get("driver") not in ("i2rt", "vendor", "anvil"):
        raise ValueError("Use the status file only for an assigned file-based driver.")
    if protection is not None and type(simulated) is not bool:
        # An unattended heartbeat must distinguish real and simulated controllers
        # explicitly, even when published outside the one-shot request handler.
        write_json(Path(folder) / "robot-status.json", {}, private=True)
        raise ValueError("Supply the controller's explicit simulation flag.")
    if simulated is _UNSPECIFIED:
        simulated = False  # Preserve the original supervised publisher contract.
    if any(type(v) is not bool for v in (connected, calibrated, fault, simulated)):
        raise ValueError("Supply explicit boolean status values.")
    extra = {}
    if _reply is not None:
        extra["reply_to"] = _reply
    if _health is not None:
        extra["yam"] = _health
    if protection is not None:
        # Only a live, identified controller can offer unattended checks. The
        # receiver validates all fields, including negative and partial tests.
        extra["protection"] = protection
    if hiwonder:
        # This is an adapter contract, not a claim that the stock ESP32
        # firmware exposes a calibration flag. Do not infer it from pose.
        if (not isinstance(connection, str) or not connection or movement is not None or
                type(checked_at) not in (float, int) or not math.isfinite(checked_at)
                or not 0 < checked_at <= time.time()):
            raise ValueError("Supply the controller connection and time of the manufacturer check.")
        extra.update(connection=connection, checked_at=checked_at)
    elif movement is not None:
        if not isinstance(connection, str) or not connection or not isinstance(movement, dict):
            raise ValueError("Provide a controller connection and a measurement record.")
        extra.update(connection=connection, movement=movement)
    if connection is not None:
        if not isinstance(connection, str) or not connection:
            raise ValueError("Pass the current controller session ID.")
        extra["connection"] = connection
    if arm_results is not None:
        if (not isinstance(arm_results, (list, tuple)) or len(arm_results) != count(profile)
                or any(type(x) is not bool for x in arm_results)):
            raise ValueError("Supply one manufacturer result per assigned arm.")
        extra["arms"] = list(arm_results)
        calibrated = calibrated and all(arm_results)
    elif count(profile) > 1:
        calibrated = False
    publish_status(Path(folder), {
        "id": profile["id"], "driver": profile["driver"], "at": time.time(),
        "connected": connected, "fault": fault, "calibrated": calibrated, "sim": simulated, **extra,
    })


def i2rt(folder, profile, arms, *, calibrated, fault, simulated, connection=None, movement=None,
         protection=None, _reply=None):
    """Read both existing I2RT YAM drivers (or one). A joint read alone cannot prove calibration."""
    if profile.get("driver") != "i2rt":
        raise ValueError("Choose the I2RT profile.")
    try:
        connected = len(arms) == count(profile) and len({id(arm) for arm in arms}) == len(arms)
        if connected and any(type(arm).__module__ == "i2rt.robots.sim_robot"
                             or type(getattr(arm, "motor_chain", None)).__module__ == "i2rt.robots.sim_motor_chain"
                             for arm in arms):
            simulated = True
        for arm in arms if connected and not (fault or simulated) else ():
            joints = arm.get_joint_pos()
            connected = connected and len(joints) >= 6 and all(math.isfinite(float(x)) for x in joints)
    except Exception:
        connected = False
    results = calibrated if isinstance(calibrated, (tuple,list)) else None
    publish(folder, profile, connected=connected, calibrated=all(results) if results else calibrated,
            arm_results=results, fault=fault, simulated=simulated, connection=connection, movement=movement,
            protection=protection, _reply=_reply)


def on_check(folder, profile, inspect, *, yam_arms=None):
    """Optional hook in a trusted local controller loop. Never run an untrusted job command.

    inspect() reads the manufacturer's current result for all assigned arms. It must
    not move, reset or re-zero a device. Continue publishing health every 10 seconds.
    """
    token = take_request(Path(folder), profile)
    if not token:
        return False
    try:
        data = inspect()
        if not isinstance(data, dict) or "simulated" not in data:
            raise ValueError("The controller must explicitly report simulation status.")
        if yam_arms is not None:
            i2rt(folder, profile, yam_arms, _reply=token, **data)
        else:
            publish(folder, profile, _reply=token, **data)
    except Exception:
        # A failed inspection supersedes an earlier pass even if its file has time left.
        write_json(Path(folder) / "robot-status.json", {}, private=True)
        raise
    return True
