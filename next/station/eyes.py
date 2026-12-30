"""Real eyes: any cameras, any number of them, wherever they stand. `cell.json` lists them by a short name.

    "above": {"source": "/dev/video0"}                        any USB camera
    "hall":  {"source": "rtsp://192.168.1.20/stream"}         a network camera
    "wrist": {"source": "realsense:128422271347", "on": "left"}     one that also measures distance, on the left hand
    "odd":   {"source": "my_camera:open"}                     your own: a function that returns an object with read(),
                                                              which gives (RGB array, metres array or None, (fx, fy, cx, cy) or None)

`words` may say how it stands, for an AI ("looks across the table from the left"). `measured` is written by the
robot's page: where a camera that stands still is, found by clicking the same few points twice. So is `inside`: the
part of its picture that Fullshift may see when the arms have stopped (`station.past`).

Every camera is good for looking. One can also say where a thing is when it is one of these:
- on a hand and measures distance: where the arm is tells where the camera is
- stands still and was measured. If it shows no distances, it gives the place on the table behind a pixel
Never tried with real cameras on real arms yet.
"""

import importlib
import io
import re
import threading
import time

RATE, TALL = 15, 480
ON = {"left": "left_camera", "right": "right_camera"}
KNOWN = {"above": "looks down on the table. Up in the picture is ahead and left is left",
         "wrist": "is on the left hand", "wrist2": "is on the right hand"}


class Eyes:
    """`cameras` as above. `read` gives the pose of both arms and `reach` says where their hands' cameras then are."""

    def __init__(self, cameras, reach, read, table=0.0):
        import numpy as np

        self.np, self.reach, self.read, self.table = np, reach, read, table
        if not isinstance(cameras, dict) or not cameras or not all(
            re.fullmatch(r"[a-z][a-z0-9]{0,15}", name) and isinstance(one, dict) and str(one.get("source") or "")
            and set(one) <= {"source", "on", "words", "measured", "inside"} and one.get("on") in (None, "left", "right")
            and ("inside" not in one or part(one["inside"])) for name, one in cameras.items()):
            raise ValueError('List at least one camera by a short name, each with a "source".')
        if len({str(one["source"]) for one in cameras.values()}) != len(cameras):
            raise ValueError("Two cameras have the same source.")
        self.cameras, self.views = {name: dict(one) for name, one in cameras.items()}, tuple(cameras)
        self.newest, self.kept, self.lock, self.running, self.open = {}, {}, threading.Lock(), True, {}
        try:
            for name, one in cameras.items():
                try:
                    self.open[name] = _open(one["source"])
                except Exception as problem:  # whatever its library raises
                    raise ValueError(f'The camera "{name}" ({one["source"]}) does not open: {problem}') from None
                threading.Thread(target=self._watch, args=(name, self.open[name]), name=name, daemon=True).start()
            until = time.monotonic() + 12
            while len(self.newest) < len(cameras):
                if time.monotonic() > until:
                    raise ValueError(f"No picture from: {', '.join(v for v in self.views if v not in self.newest)}.")
                time.sleep(0.05)
        except BaseException:
            self.close()
            raise

    def _watch(self, name, camera):
        while self.running:
            try:
                picture, depth, lens = camera.read()
            except Exception:  # whatever its library raises. Its picture grows old meanwhile, and that stops the arms
                time.sleep(0.2)
                continue
            with self.lock:  # the time is a little after the picture itself. A camera that sticks gets no new one at all
                self.newest[name] = (time.monotonic(), picture, depth, lens)

    @property
    def words(self):
        """What an AI is told of the cameras."""
        lines = [f'"{name}" ' + str(one.get("words") or KNOWN.get(name) or
                                    (f"is on the {one['on']} hand" if one.get("on") else "stands still in the cell")) + "." for name, one in self.cameras.items()]
        flat = [name for name in self.views if self._flat(name)]
        if flat:
            lines.append(f"In {_and(flat)} `where` gives the place on the table behind that pixel. A tall thing stands a little nearer to the camera than that.")
        still = [name for name in self.views if self.tells(name) and not self.cameras[name].get("on")]
        if still and any(one.get("on") and self.tells(name) for name, one in self.cameras.items()):
            lines.append(f"A place from {_and(still)} can be a few centimetres off. Before a hand closes on a thing, bring it over the thing, look, "
                         "and ask `where` again in the picture of that hand's own camera.")
        blind = [name for name in self.views if not self.tells(name)]
        if blind:
            lines.append(f"`where` does not work in {_and(blind)}: these only show how things look.")
        return "The cameras: " + " ".join(lines)

    # ------------------------------------------------------------ looking

    def alive(self):
        with self.lock:
            shots = dict(self.newest)
        return min(shot[0] for shot in shots.values()), {view: _jpeg(shots[view][1]) for view in self.views}

    def look(self):
        rested = time.monotonic() + 0.1  # a picture is older than the moment it came in, and must not show a hand on its way
        while time.monotonic() < rested + 1:
            with self.lock:
                shots = dict(self.newest)
            if min(shot[0] for shot in shots.values()) >= rested:
                break
            time.sleep(0.01)
        pose = self.read()  # the arms rest while an agent looks
        self.kept = {view: (*shots[view], pose) for view in self.views}
        return {view: _jpeg(shots[view][1]) for view in self.views}

    def peek(self, view):
        with self.lock:
            shot = self.newest[view]
        return _jpeg(shot[1])

    # ------------------------------------------------------------ telling where

    def _shape(self, view):
        measured = self.cameras[view].get("measured")
        return len(measured[0]) if measured else 0

    def _flat(self, view):
        return not self.cameras[view].get("on") and self._shape(view) == 3

    def tells(self, view):
        """Whether `spot` works for this camera."""
        with self.lock:
            depth = self.newest[view][2] is not None
        return depth and bool(self.cameras[view].get("on")) or self._flat(view) or depth and self._shape(view) == 4

    def unmeasured(self):
        """The cameras that stand still and could say where things are, once somebody has clicked a few points."""
        return [view for view in self.views if not self.cameras[view].get("on") and not self.tells(view)]

    def seen(self, view, x, y):
        """The point at this pixel of the newest look, from the camera itself: right, down and ahead of it, in metres."""
        if view not in self.kept:
            return None
        _, picture, depth, lens, _ = self.kept[view]
        if depth is None or lens is None or not (0 <= x < picture.shape[1] and 0 <= y < picture.shape[0]):
            return None
        fx, fy, cx, cy = lens
        x, y = int(x), int(y)
        near = depth[max(y - 2, 0) : y + 3, max(x - 2, 0) : x + 3]
        near = near[(near > 0.05) & (near < 3)]
        if near.size < 6:  # shiny, black and see-through things give no distance
            return None
        far = float(self.np.median(near))
        return self.np.array([(x - cx) / fx * far, (y - cy) / fy * far, far])

    def spot(self, view, x, y):
        """The place in the cell that this pixel of the newest look shows, or None where the camera cannot tell."""
        if not self.tells(view):
            able = [one for one in self.views if self.tells(one)]
            raise ValueError(f'"{view}" cannot say where things are. ' + (f"Use {_and(able)}." if able else "No camera here can. Go by sight, in small steps."))
        one, np = self.cameras[view], self.np
        if self._flat(view):
            _, picture, *_ = self.kept[view]
            if not (0 <= x < picture.shape[1] and 0 <= y < picture.shape[0]):
                return None
            a, b, c = np.array(one["measured"], dtype=float) @ np.array([x, y, 1.0])
            return (float(a / c), float(b / c), self.table) if c > 1e-9 else None
        point = self.seen(view, x, y)
        if point is None:
            return None
        if one.get("on"):
            place, axes = self.reach.frame(self.kept[view][4], ON[one["on"]])
        else:
            matrix = np.array(one["measured"], dtype=float)
            place, axes = matrix[:, 3], matrix[:, :3]
        return tuple(float(v) for v in place + axes @ point)

    def learn(self, view, marks):
        """Find out where a camera stands from [((x, y) in its newest look, place in the cell)]. Returns how far off the
        worst mark is, in metres, and keeps nothing that is more than 1.5 cm off."""
        if view not in self.views or self.cameras[view].get("on"):
            raise ValueError("Only a camera that stands still is measured like this.")
        with self.lock:
            depth = self.newest[view][2] is not None
        if depth:
            pairs = [(self.seen(view, *at), place) for at, place in marks]
            if any(point is None for point, _ in pairs):
                raise ValueError("This camera cannot tell the distance of one of these points. Take duller ones.")
            matrix, worst = measure(pairs)
            if worst > 0.015 and len(marks) > 4 and all(abs(place[2] - self.table) < 0.01 for _, place in marks):
                # Too far away for its distances: a D405 is made for 7 to 50 cm. Then the table tells more than they do.
                matrix, worst = flat([(at, place[:2]) for at, place in marks])
        else:
            matrix, worst = flat([(at, place[:2]) for at, place in marks])
        if worst > 0.015:
            raise ValueError(f"These points do not fit together: one is {worst * 100:.1f} cm off. Take them again, one by one.")
        self.cameras[view]["measured"] = matrix
        return worst

    def close(self):
        self.running = False
        for camera in self.open.values():
            try:
                camera.close()
            except Exception:
                pass


# ---------------------------------------------------------------- the kinds of cameras

def _open(source):
    source = str(source)
    if source.startswith("realsense:"):
        return RealSense(source.partition(":")[2])
    if re.fullmatch(r"[A-Za-z_][\w.]*:[A-Za-z_]\w*", source) and not source.startswith(("rtsp:", "http:", "https:", "file:")):
        return plug(source)()
    return Video(source)


def plug(name):
    """A function of the installer's own, named as module:function in cell.json."""
    module, _, function = name.partition(":")
    try:
        return getattr(importlib.import_module(module), function)
    except (ImportError, AttributeError) as problem:
        raise ValueError(f"{name} cannot be loaded ({problem}).") from None


class Video:
    """Any USB or network camera that OpenCV can open."""

    def __init__(self, source):
        import cv2

        self.cv2 = cv2
        self.film = cv2.VideoCapture(int(source) if source.isdigit() else source)
        self.film.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        if not self.film.isOpened():
            raise ValueError(f"The camera {source} does not open.")

    def read(self):
        good, picture = self.film.read()
        if not good:
            raise OSError("no picture")
        tall, wide = picture.shape[:2]
        if tall > TALL:  # an AI needs no more, and every picture costs time
            picture = self.cv2.resize(picture, (round(wide * TALL / tall), TALL), interpolation=self.cv2.INTER_AREA)
        return picture[:, :, ::-1].copy(), None, None

    def close(self):
        self.film.release()


class RealSense:
    """Any Intel RealSense, by its serial number: colour and distance, laid over each other."""

    def __init__(self, serial):
        import numpy as np
        import pyrealsense2 as rs

        config = rs.config()
        config.enable_device(serial)
        config.enable_stream(rs.stream.color, 640, TALL, rs.format.rgb8, RATE)
        config.enable_stream(rs.stream.depth, 640, TALL, rs.format.z16, RATE)
        self.np, self.pipe, self.align = np, rs.pipeline(), rs.align(rs.stream.color)
        self.pipe.start(config)

    def read(self):
        frames = self.align.process(self.pipe.wait_for_frames(2000))
        colour, depth = frames.get_color_frame(), frames.get_depth_frame()
        if not colour or not depth:
            raise OSError("no picture")
        lens = colour.profile.as_video_stream_profile().get_intrinsics()
        return (self.np.asanyarray(colour.get_data()).copy(), self.np.asanyarray(depth.get_data()) * float(depth.get_units()),
                (lens.fx, lens.fy, lens.ppx, lens.ppy))

    def close(self):
        self.pipe.stop()


# ---------------------------------------------------------------- where a camera stands

def measure(pairs):
    """Where a camera is that measures distance, from [(point as it sees it, place in the cell)], and how far off the
    worst one is. Four or more points that are not in one line. Returns a 3 x 4 matrix and metres."""
    import numpy as np

    seen, places = (np.array([p[k] for p in pairs], dtype=float).reshape(-1, 3) for k in (0, 1))
    _enough(np, seen)
    a, b = seen - seen.mean(axis=0), places - places.mean(axis=0)
    u, _, v = np.linalg.svd(a.T @ b)
    turn = v.T @ np.diag([1, 1, np.sign(np.linalg.det(v.T @ u.T))]) @ u.T
    move = places.mean(axis=0) - turn @ seen.mean(axis=0)
    worst = float(np.linalg.norm(seen @ turn.T + move - places, axis=1).max())
    return np.hstack([turn, move[:, None]]).tolist(), worst


def flat(pairs):
    """From pixels to the table, for a camera that shows no distances: [((x, y) in the picture, (x, y) on the table)].

    Five or more. How far off the worst one is comes from all the others without it, or a wrong click would bend
    everything a little and hide. Returns a 3 x 3 matrix and metres.
    """
    import numpy as np

    at, places = (np.array([p[k] for p in pairs], dtype=float).reshape(-1, 2) for k in (0, 1))
    _enough(np, places, 5)
    worst = 0.0
    for n in range(len(at)):
        others = np.arange(len(at)) != n
        x, y, w = _plane(np, at[others], places[others]) @ np.r_[at[n], 1]
        worst = max(worst, float(np.hypot(x / w - places[n][0], y / w - places[n][1])) if w > 1e-9 else 9.0)
    return _plane(np, at, places).tolist(), worst


def _plane(np, at, places):
    def even(points):  # numbers of one size, or the sum below goes wrong
        middle, wide = points.mean(axis=0), points.std() or 1.0
        return np.array([[1 / wide, 0, -middle[0] / wide], [0, 1 / wide, -middle[1] / wide], [0, 0, 1]])

    a, b, ones = even(at), even(places), np.ones(len(at))
    rows = []
    for (x, y), (u, v) in zip((np.c_[at, ones] @ a.T)[:, :2], (np.c_[places, ones] @ b.T)[:, :2]):
        rows += [[-x, -y, -1, 0, 0, 0, u * x, u * y, u], [0, 0, 0, -x, -y, -1, v * x, v * y, v]]
    _, sizes, v = np.linalg.svd(np.array(rows))
    if sizes[7] < 1e-6 * sizes[0]:
        raise ValueError("Too many of these points are in one line. Take some further apart.")
    matrix = np.linalg.inv(b) @ v[-1].reshape(3, 3) @ a
    return matrix / (matrix @ np.r_[at.mean(axis=0), 1])[2]


def part(box):
    """Whether these are the left, upper, right and lower edge of a part of a picture, each from 0 to 1."""
    return (isinstance(box, (list, tuple)) and len(box) == 4 and all(type(x) in (int, float) and 0 <= x <= 1 for x in box)
            and box[2] - box[0] >= 0.1 and box[3] - box[1] >= 0.1)


def _enough(np, points, least=4):
    if len(points) < least:
        raise ValueError(f"Use at least {least} points.")
    if np.linalg.svd(points - points.mean(axis=0), compute_uv=False)[1] < 0.05:
        raise ValueError("These points are nearly in one line. Take some further apart.")


def _and(names):
    names = [f'"{name}"' for name in names]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _jpeg(picture):
    from PIL import Image

    out = io.BytesIO()
    Image.fromarray(picture).save(out, "JPEG", quality=85)
    return out.getvalue()
