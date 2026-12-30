"""The setups that Station knows, each with its own driver, sizes, cameras and limits.

A robot is told which one it is: by Fullshift's Office, which knows what the site bought, or by `cell.json`. It then
compares what is plugged in, and does not start when that is something else. `cell.json` holds only what differs at
this robot, above all what was measured there. A setup that is not here can be written down whole in the same file,
under "setup": "own", and belongs in this list once it works.

    {"setup": "abc-box", "cameras": {"above": {"source": "/dev/video2"}}}

"tried" says on what a setup has worked so far. Nothing here has moved a real arm yet.
"""

import copy

from .arms import ARMS, YAM, YAMBOX
from .eyes import plug

HANDS = {"wrist": {"source": "realsense", "on": "left"}, "wrist2": {"source": "realsense", "on": "right"}}
TWO_YAMS = {
    "driver": "yam", "arm": "yam", "arms": 2, "ports": ["can0", "can1"], "gripper": "linear_4310",
    "right_foot": list(YAM.right), "right_turn": 0, "gap": 0.05, "room": [list(side) for side in YAM.room], "blocks": [],
    "cameras": {"above": {"source": "/dev/video0"}, **HANDS}, "guard": "/dev/ttyUSB0",
    # Whether a second wire tells the stop button from the guard, "tried" once somebody has folded the arms by hand here, and whom to call.
    "stop": False, "hands": None, "emergency": None,
}
SETUPS = {
    "two-yams": dict(TWO_YAMS, title="Two I2RT YAM arms on a table", tried="simulated"),
    # Its post stands behind the arms and is a metre high. These sizes are guessed from the maker's pictures, so the page asks for a ruler.
    "abc-box": dict(TWO_YAMS, title="I2RT ABC Box", tried="simulated", cameras={"above": {"source": "realsense"}, **HANDS},
                    blocks=[["camera post", [-0.24, -0.17], [-0.335, -0.275], [0.0, 1.0]], ["housing", [-0.17, 0.04], [-0.5, -0.11], [0.0, 0.12]]]),
    "yam-box": dict(TWO_YAMS, title="I2RT YAM Box", tried="simulated", arm="yambox", blocks=[[b[0], *map(list, b[1:])] for b in YAMBOX.blocks]),
    "one-yam": dict(TWO_YAMS, title="One I2RT YAM arm on a table", tried="simulated", arms=1, ports=["can0"],
                    cameras={"above": {"source": "/dev/video0"}, "wrist": HANDS["wrist"]}),
    "own": dict(TWO_YAMS, title="A setup of its own", tried="nothing"),
}
MEASURE = {  # what somebody has to hold a ruler to before the first movement, because it differs from site to site.
    # `cell.json` holds it in metres from the left arm's foot: ahead, to the left, up
    "right_foot": "from the foot of the left arm to the foot of the right arm",
    "room": "how much room the closed guard leaves inside",
    "blocks": "the solid things between the arms, such as the camera post",
}


def full(cell):
    """The whole description of a robot from its short one, or a ValueError that says what is wrong."""
    if not isinstance(cell, dict) or cell.get("setup") not in SETUPS:
        raise ValueError(f'Say which setup this is: "setup" is one of {", ".join(SETUPS)}.')
    known = {**copy.deepcopy(SETUPS[cell["setup"]]), "known": None}  # the last is the robot's own (`station.knowing`)
    odd = set(cell) - set(known) - {"setup", "measured"}
    if odd:
        raise ValueError(f"cell.json has something unknown: {', '.join(sorted(odd))}. It can have: {', '.join(known)}.")
    given = {k: v for k, v in cell.items() if k not in ("cameras", "setup", "measured")}
    cameras = cell.get("cameras")
    if cameras is not None:
        if not isinstance(cameras, dict):
            raise ValueError('"cameras" is a list of names, each with its source.')
        # A name that the setup knows is completed, one set to null is left out, and any other is one more camera.
        given["cameras"] = {name: {**known["cameras"].get(name, {}), **(one or {})}
                            for name, one in {**dict.fromkeys(known["cameras"], {}), **cameras}.items() if one is not None}
    whole = {**known, **given, "setup": cell["setup"], "measured": cell.get("measured") or []}
    if whole["arms"] not in (1, 2) or whole["arm"] not in ARMS or len(whole["ports"]) != whole["arms"]:
        raise ValueError("A robot has one or two arms of a known kind, each with its port.")
    return whole


def unmeasured(cell):
    """What nobody has confirmed with a ruler at this robot yet, in words. Only for a setup that Station does not know: of the
    others the list says how much room they need and where their posts stand, and the robot measures the rest itself."""
    if cell["setup"] != "own":
        return {}
    wanted = [key for key in MEASURE if not (key == "right_foot" and cell["arms"] == 1) and not (key == "blocks" and not cell["blocks"])]
    return {key: MEASURE[key] for key in wanted if key not in cell["measured"]}


class Nobody:
    """In place of the second arm, where there is only one. It does what it is told, as there is nothing to do."""

    def __init__(self, arm):
        self.lag, self.stuck, self.pose = arm.lag, arm.stuck, [*map(float, arm.home), 1.0]

    def read(self):
        return list(self.pose)

    def send(self, pose):
        self.pose = [float(x) for x in pose]

    def free(self):
        pass

    def state(self):
        return "responding"

    def heat(self):
        return None

    def close(self):
        pass


# ---------------------------------------------------------------- the drivers

def open_arm(cell, k):
    """One real arm: 0 is the left one."""
    try:
        return (DRIVERS.get(cell["driver"]) or plug(cell["driver"]))(cell["ports"][k], cell)
    except ValueError as problem:
        raise ValueError(f"The {('left', 'right')[k]} arm: {problem}") from None


def open_arms(cell, gap):
    """The real arms of a setup, left first. A driver is a function that gives objects as `station.pair` describes them,
    with close() too. Raises ValueError, with nothing left open, when what is plugged in is not this setup."""
    arms = []
    try:
        for k in range(len(cell["ports"])):
            arms.append(open_arm(cell, k))
        wrong = next((why for why in (getattr(arm, "wrong", lambda cell: None)(cell) for arm in arms) if why), None)
        if wrong:
            raise ValueError(f"This is not the setup {cell['title']}: {wrong}")
    except BaseException:
        for arm in arms:  # else the maker's own threads would keep this program alive with nobody in charge
            arm.close()
        raise
    return (*arms, Nobody(gap.arm)) if cell["arms"] == 1 else tuple(arms)


def _yam(port, cell):
    from i2rt.robots.get_robot import get_yam_robot
    from i2rt.robots.utils import GripperType

    from .yam import Yam, ask

    ask(port)
    arm = Yam(get_yam_robot(channel=port, gripper_type=GripperType(cell["gripper"])))
    lost, pinched = arm.gone(), arm.pinched()
    if lost or pinched:
        arm.close()
    if lost:  # the maker's software gives an arm all the same when its power went meanwhile
        raise RuntimeError(f"The arm at {port} stopped answering while its hand measured itself.")
    if pinched:
        raise ValueError("its hand did not close and open all the way. Take out what it holds or what is in its way.")
    return arm


DRIVERS = {"yam": _yam}


def find_cameras(cell):
    """Give the RealSense cameras of a setup that names no serial numbers the ones that are plugged in.

    Only when there is no doubt which is which: one camera for one place. Else the message lists what is there.
    """
    open_ones = [name for name, one in cell["cameras"].items() if one["source"] == "realsense"]
    if not open_ones:
        return
    import pyrealsense2 as rs

    taken = {str(one["source"]) for one in cell["cameras"].values()}
    there = [f"realsense:{d.get_info(rs.camera_info.serial_number)}" for d in rs.context().query_devices()]
    free = [one for one in there if one not in taken]
    if len(open_ones) == len(free) == 1:
        cell["cameras"][open_ones[0]]["source"] = free[0]
        return
    raise ValueError(f"Say in cell.json which camera is which. Without a serial number: {', '.join(open_ones)}. "
                     f"Plugged in: {', '.join(free) or 'none'}.")
