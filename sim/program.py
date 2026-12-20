"""The simulated robot's own program: it attempts a job in a cell, step by step, and the cameras record it.

This stands in for the operator's robot software. It is deliberately not clever: it is told where the
objects are, and it can be told to make the mistakes real programs make (miss a pick, let go early,
stop part-way, report "done" regardless). What actually happened is read from the physics afterwards.
"""
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np


class Recorder:
    """Saves a still from each camera every `every` seconds of cell time, and keeps the program's own log."""

    def __init__(self, cell, cameras, started, every=1.0, on_frame=None):
        self.cell, self.cameras, self.started, self.every = cell, list(cameras), started, every
        self.t0 = cell.data.time
        self.next_at = 0.0
        self.frames = []              # (camera, index, seconds into the run, jpeg bytes or None when the camera gave nothing)
        self.count = 0
        self.log = []
        self.on_frame = on_frame
        self.on_tick = None           # called every 40 ms of cell time: lets a live cell answer requests while a program runs

    def elapsed(self):
        return self.cell.data.time - self.t0

    def clock(self):
        return self.started + timedelta(seconds=self.elapsed())

    def say(self, text):
        self.log.append((self.clock(), text))

    def tick(self):
        if self.elapsed() + 1e-9 >= self.next_at:
            self.capture()
            self.next_at += self.every
        if self.on_tick:
            self.on_tick()

    def capture(self):
        stamp = self.clock().strftime("%Y-%m-%d %H:%M:%S")
        for cam in self.cameras:
            try:
                jpeg = self.cell.picture(cam, stamp)
            except ConnectionError:
                jpeg = None
            self.frames.append((cam, self.count, self.elapsed(), jpeg))
        self.count += 1
        if self.on_frame:
            self.on_frame()


class Program:
    def __init__(self, cell, recorder):
        self.cell, self.rec = cell, recorder
        R = cell.reach
        self.safe_z = cell.spec.get("safe_z") or cell.robot.get("safe_z") or 0.34 * R + 0.04
        self.stopped = False
        self.placed = 0
        self.picked = 0

    # -- small moves ---------------------------------------------------------------------------------

    def go(self, pos, speed=1.3):
        return self.cell.move_to(pos, tick=self.rec.tick, speed=speed)

    def lift(self):
        here = self.cell.believed_tcp()
        self.go([here[0], here[1], self.safe_z])

    def top_of(self, name):
        item = self.cell.objects[name]
        return self.cell.where(name)[2] + item["size"][2] / 2

    def grip_height(self, name):
        """Hold a part at its middle, but never drive the fingertips into what it rests on."""
        item = self.cell.objects[name]
        centre = self.cell.where(name)[2]
        if self.cell.robot.get("grasp") == "top":             # a suction cup sits on the part's top face
            return centre + item["size"][2] / 2 + 0.001
        floor = centre - item["size"][2] / 2
        return max(centre, floor + self.cell.spec.get("finger_drop", 0.016))

    def pick(self, name, miss=False):
        p = self.cell.where(name).copy()
        size = self.cell.objects[name]["size"]
        if miss:                                              # comes down beside it and closes on air
            p[0] += 1.6 * max(size)
        self.rec.say(f"PICK {name}")
        self.go([p[0], p[1], self.safe_z])
        self.go([p[0], p[1], self.grip_height(name) + 0.06])
        self.go([p[0], p[1], self.grip_height(name)], speed=0.6)
        got = self.cell.set_gripper(True, tick=self.rec.tick)
        self.lift()
        if got:
            self.picked += 1
        return got

    def release(self):
        self.cell.set_gripper(False, tick=self.rec.tick)

    def place(self, pos, release_above=0.0):
        """Carry to above pos, come down so the held part's underside is release_above over pos, and let go."""
        held = self.cell.held
        half = self.cell.objects[held[0]]["size"][2] / 2 if held else 0.02
        offset = float(held[1] @ self.cell.approach_local) if held else 0.0     # how far the part's centre hangs below the tool point
        z = pos[2] + release_above + half + offset
        self.go([pos[0], pos[1], self.safe_z])
        self.go([pos[0], pos[1], z + 0.05])
        self.go([pos[0], pos[1], z], speed=0.5)
        self.release()
        if held:
            self.placed += 1
        self.lift()

    def into(self, fixture, jitter=0.18):
        f = self.cell.fixtures[fixture]
        cx, cy = f["center"]
        sx, sy = f["size"]
        x = cx + self.cell.rng.uniform(-jitter, jitter) * sx
        y = cy + self.cell.rng.uniform(-jitter, jitter) * sy
        rim = f.get("height", 0.0) if f["kind"] == "bin" else 0.0
        self.rec.say(f"PLACE in {fixture}")
        self.place([x, y, f.get("top", 0.0)], release_above=rim + 0.01 if rim else 0.004)

    def onto(self, name, off=(0.0, 0.0)):
        p = self.cell.where(name)
        self.rec.say(f"PLACE on {name}")
        self.place([p[0] + off[0], p[1] + off[1], self.top_of(name)], release_above=0.003)

    def surface(self, xy):
        """How high the bench's own furniture is at a spot: a pallet board or a slot plate is a little above the bench."""
        top = 0.0
        for fixture in self.cell.fixtures.values():
            if fixture["kind"] != "pad":
                continue
            cx, cy = fixture["center"]
            sx, sy = fixture["size"]
            if abs(xy[0] - cx) <= sx / 2 and abs(xy[1] - cy) <= sy / 2:
                top = max(top, fixture.get("top", 0.0))
        return top

    def at(self, xy):
        self.rec.say(f"PLACE at {xy[0]:.3f},{xy[1]:.3f}")
        self.place([xy[0], xy[1], self.surface(xy)], release_above=0.004)

    def home(self):
        self.cell.move_joints(self.cell.ready, tick=self.rec.tick)

    def wait(self, seconds):
        for _ in range(max(1, int(seconds / 0.04))):
            self.cell.step(0.04)
            self.rec.tick()

    # -- running a script ----------------------------------------------------------------------------

    def run(self, steps):
        """steps: a list of dicts, each one thing the program does or one thing that happens to the cell."""
        self.rec.capture()                                    # the start, before anything moves
        self.rec.next_at = self.rec.every
        for step in steps:
            do = step["do"]
            if do == "pick":
                self.pick(step["object"], miss=step.get("miss", False))
            elif do == "into":
                self.into(step["fixture"], jitter=step.get("jitter", 0.18))
            elif do == "onto":
                self.onto(step["object"], off=step.get("off", (0.0, 0.0)))
            elif do == "at":
                self.at(step["xy"])
            elif do == "release":                             # lets go wherever it is
                self.rec.say("RELEASE")
                self.release()
            elif do == "carry_to":                            # moves over a spot at carrying height and stays there
                self.go([step["xy"][0], step["xy"][1], step.get("z", self.safe_z)])
            elif do == "home":
                self.home()
            elif do == "wait":
                self.wait(step["s"])
            elif do == "say":
                self.rec.say(step["text"])
            elif do == "appear":                              # something arrives that the robot did not bring
                self.cell.place(step["object"], step["pos"], step.get("yaw", 0.0))
            elif do == "vanish":
                self.cell.place(step["object"], [5.0 + self.cell.rng.uniform(0, 1), 5.0, 0.3])
            elif do == "knock":                               # a shove, as from a sleeve or a cable
                item = self.cell.objects[step["object"]]
                self.cell.data.qvel[item["dadr"]:item["dadr"] + 3] = step["velocity"]
            elif do == "camera":                              # a camera fault that starts part-way
                self.cell.cam_fault.setdefault(step["name"], {}).update(step["fault"])
            elif do == "stop":                                # the program ends here, wherever the arm is
                self.rec.say(step.get("text", "STOPPED"))
                self.stopped = True
                break
            else:
                raise ValueError(f"unknown step {do!r}")
        if not self.stopped:
            self.wait(1.5)                                    # let things settle with the arm backed away
        self.rec.capture()                                    # the end


class StillsRun:
    """A run saved the way the integrator's kit does: one folder per run, numbered stills per camera, the program's own log."""

    def __init__(self, folder, name, job, started):
        self.folder, self.name, self.job, self.started = Path(folder), name, job, started
        self.folder.mkdir(parents=True, exist_ok=True)
        self.index, self.done = [], 0
        self.note("running", None, None)

    def note(self, state, ended, claim):
        text = json.dumps({"run": self.name, "program": self.job, "started": self.started.isoformat(timespec="seconds"),
                           "ended": ended.isoformat(timespec="seconds") if ended else None, "state": state, "result": claim}, indent=1)
        (self.folder / "run.json").write_text(text + "\n", encoding="utf-8")

    def write_new(self, recorder):
        for cam, number, seconds, jpeg in recorder.frames[self.done:]:
            when = self.started + timedelta(seconds=seconds)
            entry = {"camera": cam, "frame": number, "time": when.isoformat(timespec="seconds"), "file": None}
            if jpeg is not None:
                path = self.folder / cam / f"{number:05d}.jpg"
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(jpeg)
                os.utime(path, (when.timestamp(), when.timestamp()))
                entry["file"] = f"{cam}/{number:05d}.jpg"
            self.index.append(entry)
        self.done = len(recorder.frames)
        (self.folder / "frames.json").write_text(json.dumps(self.index, indent=1) + "\n", encoding="utf-8")
        (self.folder / "program.log").write_text("".join(f"{when:%H:%M:%S} {text}\n" for when, text in recorder.log), encoding="utf-8")

    def finish(self, recorder, claim, state="finished"):
        self.write_new(recorder)
        ended = recorder.clock()
        self.note(state, ended, claim)
        for path in (self.folder / "frames.json", self.folder / "program.log", self.folder / "run.json"):
            os.utime(path, (ended.timestamp(), ended.timestamp()))
        return ended


def save_stills(recorder, folder, claim, name, job, started, state="finished"):
    run = StillsRun(folder, name, job, started)
    return run.finish(recorder, claim, state)


def ffmpeg_exe():
    import shutil
    found = shutil.which("ffmpeg")
    if found:
        return found
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def save_clips(recorder, folder, name, started, fps):
    """Write a run the way a video recorder does: one MP4 per camera channel, nothing else. Returns when it ended."""
    import subprocess
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    ended = recorder.clock()
    for cam in recorder.cameras:
        frames = [jpeg for c, _, _, jpeg in recorder.frames if c == cam and jpeg is not None]
        if not frames:
            continue
        path = folder / f"{name}_{cam}.mp4"
        process = subprocess.Popen([ffmpeg_exe(), "-v", "error", "-y", "-f", "image2pipe", "-framerate", str(fps), "-c:v", "mjpeg", "-i", "-",
                                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "24", "-movflags", "+faststart", str(path)],
                                   stdin=subprocess.PIPE)
        for jpeg in frames:
            process.stdin.write(jpeg)
        process.stdin.close()
        process.wait()
        os.utime(path, (ended.timestamp(), ended.timestamp()))
    return ended
