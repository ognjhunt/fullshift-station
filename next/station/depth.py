"""Real eyes for an agent: Intel RealSense cameras that see colour and distance. Never tried on real ones yet.

    cameras = Depth({"above": "serial", "wrist": "serial", "wrist2": "serial"}, reach, read, above=matrix)

The wrist cameras sit where the maker's model of the arm has them, so where the arm is tells where they are. The
camera above is measured once with `measure`: the same few corners, seen by it and by a wrist camera.
"""

import io
import threading
import time

from .arms import LAYOUTS

SIZE, RATE = (640, 480), 15
ON_ARM = {"wrist": "left_camera", "wrist2": "right_camera"}


class Depth:
    """`read` gives the pose of both arms, and `above` is the 3 x 4 matrix that `measure` found, or None."""

    words = LAYOUTS["wrists"]["words"]  # the only layout for real cameras so far

    def __init__(self, serials, reach, read, above=None):
        import numpy as np
        import pyrealsense2 as rs

        if set(serials) != {"above", *ON_ARM} or len(set(serials.values())) != 3:
            raise ValueError("Name the serial number of the camera above and of both wrist cameras.")
        self.np, self.rs, self.reach, self.read = np, rs, reach, read
        self.above = None if above is None else np.array(above, dtype=float).reshape(3, 4)
        self.views, self.lock = ("above", "wrist", "wrist2"), threading.Lock()
        self.newest, self.kept, self.pipes, self.running = {}, {}, [], True
        for view, serial in serials.items():
            config = rs.config()
            config.enable_device(str(serial))
            config.enable_stream(rs.stream.color, *SIZE, rs.format.rgb8, RATE)
            config.enable_stream(rs.stream.depth, *SIZE, rs.format.z16, RATE)
            pipe = rs.pipeline()
            pipe.start(config)
            self.pipes.append(pipe)
            threading.Thread(target=self._watch, args=(view, pipe), name=view, daemon=True).start()
        until = time.monotonic() + 10
        while len(self.newest) < 3:
            if time.monotonic() > until:
                self.close()
                raise ValueError(f"No picture from: {', '.join(v for v in self.views if v not in self.newest)}.")
            time.sleep(0.05)

    def _watch(self, view, pipe):
        align = self.rs.align(self.rs.stream.color)
        while self.running:
            try:
                frames = align.process(pipe.wait_for_frames(2000))
                colour, depth = frames.get_color_frame(), frames.get_depth_frame()
                if not colour or not depth:
                    continue
                taken = time.monotonic()  # a little after the picture itself. One that sticks gets no new time at all
                lens = colour.profile.as_video_stream_profile().get_intrinsics()
                shot = (taken, self.np.asanyarray(colour.get_data()).copy(),
                        self.np.asanyarray(depth.get_data()) * float(depth.get_units()), (lens.fx, lens.fy, lens.ppx, lens.ppy))
                with self.lock:
                    self.newest[view] = shot
            except RuntimeError:
                time.sleep(0.2)  # its picture grows old meanwhile, and that stops the arms

    def alive(self):
        with self.lock:
            shots = dict(self.newest)
        return min(shot[0] for shot in shots.values()), {view: self._jpeg(shot[1]) for view, shot in shots.items()}

    def look(self):
        pose = self.read()  # the arms rest while an agent looks
        with self.lock:
            shots = dict(self.newest)
        self.kept = {view: (*shot, pose) for view, shot in shots.items()}
        return {view: self._jpeg(shot[1]) for view, shot in shots.items()}

    def peek(self, view):
        with self.lock:
            shot = self.newest[view]
        return self._jpeg(shot[1])

    def seen(self, view, x, y):
        """The point at this pixel of the newest look, from the camera itself: right, down and ahead of it."""
        if view not in self.kept or not (0 <= x < SIZE[0] and 0 <= y < SIZE[1]):
            return None
        _, _, depth, (fx, fy, cx, cy), _ = self.kept[view]
        x, y = int(x), int(y)
        near = depth[max(y - 2, 0) : y + 3, max(x - 2, 0) : x + 3]
        near = near[(near > 0.05) & (near < 3)]
        if near.size < 6:  # shiny, black and see-through things give no distance
            return None
        far = float(self.np.median(near))
        return self.np.array([(x - cx) / fx * far, (y - cy) / fy * far, far])

    def spot(self, view, x, y):
        point = self.seen(view, x, y)
        if point is None:
            return None
        if view in ON_ARM:
            place, axes = self.reach.frame(self.kept[view][4], ON_ARM[view])
        elif self.above is None:
            raise ValueError("The camera above has not been measured yet. Use a wrist camera for exact places.")
        else:
            place, axes = self.above[:, 3], self.above[:, :3]
        return tuple(float(v) for v in place + axes @ point)

    def _jpeg(self, picture):
        from PIL import Image

        out = io.BytesIO()
        Image.fromarray(picture).save(out, "JPEG", quality=85)
        return out.getvalue()

    def close(self):
        self.running = False
        for pipe in self.pipes:
            try:
                pipe.stop()
            except RuntimeError:
                pass


def measure(pairs):
    """Where a camera is, from [(point as it sees it, place in the cell)], and how far off the worst one is.

    Four or more corners that are not in one line, best at different heights. Returns a 3 x 4 matrix and metres.
    """
    import numpy as np

    seen, places = (np.array([p[k] for p in pairs], dtype=float).reshape(-1, 3) for k in (0, 1))
    if len(seen) < 4:
        raise ValueError("Use at least four corners.")
    a, b = seen - seen.mean(axis=0), places - places.mean(axis=0)
    if np.linalg.svd(a, compute_uv=False)[1] < 0.05:
        raise ValueError("These corners are nearly in one line. Take some further apart.")
    u, _, v = np.linalg.svd(a.T @ b)
    turn = v.T @ np.diag([1, 1, np.sign(np.linalg.det(v.T @ u.T))]) @ u.T
    move = places.mean(axis=0) - turn @ seen.mean(axis=0)
    worst = float(np.linalg.norm(seen @ turn.T + move - places, axis=1).max())
    return np.hstack([turn, move[:, None]]).tolist(), worst
