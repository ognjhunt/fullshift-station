"""Optional hook for an existing controller. It never creates a connection or moves hardware."""
import math
import time
from pathlib import Path

from .files import write_json


def publish(folder, profile, *, connected, calibrated, fault, simulated=False):
    """Call from the manufacturer's existing loop every 10 seconds with its current check results."""
    if profile.get("driver") not in ("i2rt", "vendor"):
        raise ValueError("Use the status file only for an assigned file-based driver.")
    if any(type(v) is not bool for v in (connected, calibrated, fault, simulated)):
        raise ValueError("Supply explicit boolean status values.")
    write_json(Path(folder) / "robot-status.json", {
        "id": profile["id"], "driver": profile["driver"], "at": time.time(),
        "connected": connected, "fault": fault, "calibrated": calibrated, "sim": simulated,
    }, private=True)


def i2rt(folder, profile, arms, *, calibrated, fault, simulated):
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
    publish(folder, profile, connected=connected, calibrated=calibrated, fault=fault, simulated=simulated)
