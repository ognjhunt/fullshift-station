"""The setups that Station knows, each with its own driver, sizes, cameras and limits.

A robot is told which one it is: by Fullshift's Office, which knows what the site bought, or by `cell.json`. It then
compares what is plugged in, and does not start when that is something else. `cell.json` holds only what differs at
this robot, above all what was measured there. A setup that is not here can be written down whole in the same file,
under "setup": "own", and belongs in this list once it works.

    {"setup": "abc-box", "cameras": {"above": {"source": "/dev/video2"}}}

"tried" says on what a setup has worked so far. Nothing here has moved a real arm yet.
"""

import contextlib
import copy
import os

from .arms import ARMS, YAM, YAMBOX
from .eyes import find, plug
from .field import CONTRACT

ANY = "realsense", "usb"  # as a source: some camera of this kind that is plugged in. Which one it is, the program finds out
HANDS = {"wrist": {"source": "realsense", "on": "left"}, "wrist2": {"source": "realsense", "on": "right"}}
TWO_YAMS = {
    "driver": "yam", "arm": "yam", "arms": 2, "ports": ["can0", "can1"], "gripper": "linear_4310",
    "right_foot": list(YAM.right), "right_turn": 0, "gap": 0.05, "room": [list(side) for side in YAM.room], "blocks": [],
    "cameras": {"above": {"source": "usb"}, **HANDS}, "guard": "/dev/ttyUSB0",
    # Whether a second wire tells the stop button from the guard, "tried" once somebody has folded the arms by hand here, and whom to call.
    "stop": False, "hands": None, "emergency": None,
}


def _simulated(arm, title, **more):
    """Arms that Station can simulate and has no driver for. They stand as `station.arms` says."""
    one = ARMS[arm]
    count = 1 if one.alone else 2
    return {**TWO_YAMS, "title": title, "tried": "simulated", "driver": "none", "arm": arm, "arms": count, "ports": ["left", "right"][:count],
            "gripper": one.grippers[0], "right_foot": list(one.right), "right_turn": one.turn,
            "room": [list(side) for side in one.room], "blocks": [[b[0], *map(list, b[1:])] for b in one.blocks], **more}


USB = {"above": {"source": "/dev/video0"}, "wrist": {"source": "/dev/video1", "on": "left"}, "wrist2": {"source": "/dev/video2", "on": "right"}}
SETUPS = {
    "two-yams": dict(TWO_YAMS, title="Two I2RT YAM arms on a table", tried="simulated",
                     cameras={"above": {"source": "realsense"}, **HANDS}),
    # Its post stands behind the arms and is a metre high. These sizes are guessed from the maker's pictures, and no page asks for them:
    # somebody from Fullshift has to measure one real box before its arms move.
    "abc-box": dict(TWO_YAMS, title="I2RT ABC Box", tried="simulated", cameras={"above": {"source": "realsense"}, **HANDS},
                    blocks=[["camera post", [-0.24, -0.17], [-0.335, -0.275], [0.0, 1.0]], ["housing", [-0.17, 0.04], [-0.5, -0.11], [0.0, 0.12]]]),
    "yam-box": dict(TWO_YAMS, title="I2RT YAM Box", tried="simulated", arm="yambox", blocks=[[b[0], *map(list, b[1:])] for b in YAMBOX.blocks]),
    "one-yam": dict(TWO_YAMS, title="One I2RT YAM arm on a table", tried="simulated", arms=1, ports=["can0"],
                    cameras={"above": {"source": "usb"}, "wrist": HANDS["wrist"]}),
    # To practise with. The cameras that benchmarks use with them are of other makers, so these are only places to start from.
    "two-ur5e": _simulated("ur5e", "Two Universal Robots UR5e arms", cameras=USB),
    "two-piper": _simulated("piper", "Two AgileX PiPER arms on a table"),
    "two-arx": _simulated("arx", "Two ARX L5 arms on a table"),
    "aloha": _simulated("aloha", "ALOHA 2: two ViperX 300 S arms face to face", cameras={"above": {"source": "realsense"}, **HANDS}),
    "two-lite6": _simulated("lite6", "Two UFACTORY Lite 6 arms on a table"),
    "droid": _simulated("fr3", "One Franka FR3 as in DROID and RoboArena", cameras={
        "left": {"source": "/dev/video0"}, "right": {"source": "/dev/video2"}, "wrist": USB["wrist"]}),
    "fr3-duo": _simulated("fr3duo", "Franka FR3 Duo", cameras=USB),
    "two-so101": _simulated("so101", "Two SO-101 arms on a table", cameras=USB),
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
        self.lag, self.stuck, self.pose = arm.lag, arm.stuck, [*map(float, arm.start[arm.row.arms[1]])]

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

def driver_of(cell):
    """What opens the arms of a setup: a driver of ours, or the one that `cell.json` names. Else a ValueError."""
    if cell["driver"] == "none":
        raise ValueError(f"Station has no driver for this setup yet ({cell['title']}), so it does not start real arms. "
                         f"It can be practised: python -m station.robot --practice --arms {cell['arm']}")
    return DRIVERS.get(cell["driver"]) or plug(cell["driver"])


def open_arm(cell, k):
    """One real arm: 0 is the left one."""
    driver = driver_of(cell)
    try:
        return driver(cell["ports"][k], cell)
    except ValueError as problem:
        raise ValueError(f"The {('left', 'right')[k]} arm: {problem}") from None


def open_arms(cell, gap, beside=contextlib.nullcontext):
    """The real arms of a setup, left first. A driver is a function that gives objects as `station.pair` describes them,
    with close() too. Raises ValueError, with nothing left open, when what is plugged in is not this setup. `beside(k)` is
    a context for the time in which arm k is opened and its hand closes and opens."""
    arms = []
    try:
        for k in range(len(cell["ports"])):
            with beside(k):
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
    # Vendor startup can move the gripper before Station obtains the first frame.
    raise ValueError("Real arm movement is disabled until the installation and first path have independent clearance.")


DRIVERS = {"yam": _yam, "none": None}


def find_cameras(cell):
    """The cameras to open, as `station.eyes` takes them, and the places of the setup of which nobody knows yet which camera
    is there: those that name none, and those whose camera is not plugged in any more while a new one is. The new cameras are
    called unsorted1, unsorted2 and so on until that is known (`station.whichcam`). Raises ValueError when one is missing."""
    from . import whichcam
    from .knowing import name

    cameras = cell["cameras"]
    if cell.get("setup") == CONTRACT["tray"]["setup"]:
        # Never fall through to arbitrary UVC or a newly enumerated wrist.
        import pyrealsense2 as rs
        devices = [(d.get_info(rs.camera_info.serial_number), d.get_info(rs.camera_info.name))
                   for d in rs.context().query_devices()]
        return tray_cameras(cameras, devices)
    there, sources = [], [str(one["source"]) for one in cameras.values()]
    if any(source.startswith("realsense") for source in sources):
        try:
            import pyrealsense2 as rs

            there = [f"realsense:{d.get_info(rs.camera_info.serial_number)}" for d in rs.context().query_devices()]
        except ImportError:
            if "realsense" in sources:
                raise
            there = sources
    lost = [place for place, source in zip(cameras, sources) if source.startswith("realsense:") and source not in there
            or source.startswith("/dev/") and not os.path.exists(source)]
    places = [place for place, source in zip(cameras, sources) if source in ANY or place in lost]
    if not places:
        return cameras, []
    free = [one for one in there if one not in sources]
    if len(free) < len(places):
        taken = set(map(os.path.realpath, sources))
        free += find(but=lambda path: os.path.realpath(path) in taken or whichcam.OWN.search(whichcam.name(path)) or "realsense" in whichcam.name(path).lower())
    if len(free) < len(places):
        if len(lost) == len(places) == 1:
            raise ValueError(f"I do not see the camera {name(lost[0])} any more. Look at its cable.")
        raise ValueError(f"This robot has {len(cameras)} cameras, and I see {len(cameras) - len(places) + len(free)}. Look at the cable of each camera.")
    return {**{place: one for place, one in cameras.items() if place not in places},
            **{f"unsorted{n}": {"source": source} for n, source in enumerate(free, 1)}}, places

def tray_cameras(cameras, devices):
    """Only the overhead role is unambiguous on first discovery. Bind both wrists locally."""
    models = CONTRACT["tray"]["cameras"]
    if set(cameras) != set(models) or len({s for s, _ in devices if s}) != len(devices):
        raise ValueError("Confirm three distinct RealSense cameras and their roles.")
    found, used, places = {}, set(), []
    for role, model in models.items():
        source = cameras[role]["source"]
        if source == "realsense":
            places.append(role)
            continue
        if source in used or not any(source == f"realsense:{s}" and name.split()[-1:] == [model]
                                     for s, name in devices):
            raise ValueError(f"Check the {model} on {role}. Rebind a replacement locally and recheck alignment.")
        found[role] = cameras[role]
        used.add(source)
    for model in sorted(set(models.values())):
        needed = [role for role in places if models[role] == model]
        free = [f"realsense:{s}" for s, name in devices
                if name.split()[-1:] == [model] and f"realsense:{s}" not in used]
        if len(free) != len(needed):
            raise ValueError(f"Check the number and identity of {model} cameras.")
        for source in free:
            found[f"unsorted{len(found)+1}"] = {"source": source}
    return found, places
