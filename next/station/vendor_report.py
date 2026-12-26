"""Optional hook for an existing controller. It never creates a connection or moves hardware."""
import math
import time
from pathlib import Path

from .files import write_json


def publish(folder, profile, *, connected, calibrated, fault, simulated=False,
            connection=None, movement=None, checked_at=None):
    """Call from the manufacturer's existing loop every 10 seconds with its current check results."""
    hiwonder = profile.get("driver") == "nexarm" and profile.get("calibration") == "manufacturer"
    if not hiwonder and profile.get("driver") not in ("i2rt", "vendor") and not (
            profile.get("driver") == "anvil" and profile.get("movement") == "instrument"):
        raise ValueError("Use the status file only for an assigned file-based driver.")
    if any(type(v) is not bool for v in (connected, calibrated, fault, simulated)):
        raise ValueError("Supply explicit boolean status values.")
    extra = {}
    if hiwonder:
        # This is an adapter contract, not a claim that the stock ESP32
        # firmware exposes a calibration flag. Do not infer it from pose.
        if (not isinstance(connection, str) or not connection or movement is not None or
                type(checked_at) not in (float, int) or not math.isfinite(checked_at)
                or not 0 < checked_at <= time.time()):
            raise ValueError("Supply the controller connection and time of the manufacturer check.")
        extra = {"connection":connection, "checked_at":checked_at}
    elif movement is not None:
        if not isinstance(connection, str) or not connection or not isinstance(movement, dict):
            raise ValueError("Provide a controller connection and a measurement record.")
        extra = {"connection": connection, "movement": movement}
    write_json(Path(folder) / "robot-status.json", {
        "id": profile["id"], "driver": profile["driver"], "at": time.time(),
        "connected": connected, "fault": fault, "calibrated": calibrated, "sim": simulated, **extra,
    }, private=True)


def i2rt(folder, profile, arms, *, calibrated, fault, simulated, connection=None, movement=None):
    """Read both existing I2RT YAM drivers (or one). A joint read alone cannot prove calibration."""
    if profile.get("driver") != "i2rt":
        raise ValueError("Choose the I2RT profile.")
    try:
        connected = len(arms) in (1, 2)
        for arm in arms:
            joints = arm.get_joint_pos()
            connected = connected and len(joints) >= 6 and all(math.isfinite(float(x)) for x in joints)
    except Exception:
        connected = False
    publish(folder, profile, connected=connected, calibrated=calibrated, fault=fault, simulated=simulated,
            connection=connection, movement=movement)
