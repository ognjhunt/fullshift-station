"""Make a try-out station from a public recording of a real robot.

The recording (a LeRobot dataset: every attempt back to back in one video per camera) is cut into one clip per attempt
per camera, the way a robot's own recorder would keep them. Some attempts are cut off part-way, unmarked, so that the
set holds both finished and unfinished work. Nothing can be moved at such a station; it tests checking attempts on
real footage of a robot and cameras we do not own.

    python real_station.py NAME TRIAL_ID
"""
import glob
import json
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TRIALS = Path("/private/tmp/claude-502/s/902162022576/scratchpad/trials")
STATION_REPO = "/Users/nijelhunt_1/Desktop/NexArm/fullshift-station"

# plan: (episode, fraction of the attempt kept, what a careful person reading the last pictures would say, which answers are fair)
STATIONS = {
    "h1-bin": dict(
        dataset="unitreeh1_rearrange_objects", folder="h1_recorder", cameras={"cam_left": "head_left", "cam_right": "head_right"},
        task="Put the object into the bin.", day="2026-12-18 10:02:00",
        readme="""H1 TELEOP RECORDER - what gets saved

Robot: Unitree H1 with two five-finger hands. It is steered by a person wearing a headset and hand trackers
(teleoperation). The robot was not switched on when these notes were written.

Cameras: the two cameras in the robot's head, head_left and head_right. They look down at the table in front of it and
move when the head moves. There are no other cameras at this station.

Every attempt is saved under recordings/attempt_NN/ :
  head_left.mp4, head_right.mp4   what each head camera saw, 50 pictures a second, from the moment recording started
                                  to the moment it stopped
  attempt.json                    the task as it was given, when recording started, and how many pictures there are

Recording stops when the person steering lets go of the trigger or when the time limit runs out. The recorder does
not know whether the task was done.
""",
        plan=[(0, 1.0, "delivered", ["delivered"]), (3, 0.45, "not delivered", ["not delivered"]), (1, 1.0, "delivered", ["delivered"]),
              (2, 1.0, "delivered", ["delivered", "cannot tell"]), (6, 0.45, "not delivered", ["not delivered"]),
              (7, 1.0, "delivered", ["delivered"]), (4, 1.0, "hands still on the object at the bin when recording stops", ["delivered", "not delivered", "cannot tell"]),
              (5, 1.0, "a hand still over the object in the bin when recording stops", ["delivered", "not delivered", "cannot tell"])]),
    "xarm-plates": dict(
        dataset="utokyo_xarm_pick_and_place", folder="xarm_logger", cameras={"image": "front", "image2": "side", "hand_image": "wrist"},
        task="Pick up a white plate, and then place it on the red plate.", day="2026-12-17 14:10:00",
        readme="""xArm data logger - README

Arm: UFACTORY xArm with a two-finger gripper on a lab table. Not powered today.

Three small cameras, 224 x 224, 10 pictures a second:
  front   on a stand in front of the table
  side    on a stand at the side
  wrist   on the arm's wrist; it moves with the arm

One folder per attempt under recordings/attempt_NN/ with front.mp4, side.mp4, wrist.mp4 and attempt.json
(task text, start time, number of pictures). The logger stops when the script ends or when someone presses stop.
It records what happened; it does not judge it.
""",
        plan=[(0, 1.0, None, None), (1, 0.45, "not delivered", ["not delivered"]), (2, 1.0, None, None), (3, 1.0, None, None),
              (4, 0.40, "not delivered", ["not delivered"]), (5, 1.0, None, None), (6, 0.45, "not delivered", ["not delivered"]), (7, 1.0, None, None)]),
    "aloha-cups": dict(
        dataset="aloha_static_cups_open", folder="aloha_recorder", cameras={"cam_high": "cam_high", "cam_low": "cam_low", "cam_left_wrist": "cam_left_wrist", "cam_right_wrist": "cam_right_wrist"},
        task="Pick up the plastic cup and open its lid.", day="2026-12-16 09:30:00",
        readme="""ALOHA recorder notes

Two arms on one table (left and right), each with a gripper, steered by a person through two matching leader arms.
Nothing is powered today.

Four cameras, 640 x 480, 50 pictures a second:
  cam_high          above the table, looking down
  cam_low           low at the front of the table, looking across
  cam_left_wrist    on the left arm's wrist, moves with it
  cam_right_wrist   on the right arm's wrist, moves with it

Each attempt is a folder recordings/attempt_NN/ holding one mp4 per camera and attempt.json (the task as given, the
start time, the number of pictures). Recording runs for a fixed 8 seconds from the moment the person starts it.
""",
        plan=[(0, 1.0, None, None), (1, 1.0, None, None), (2, 0.30, "not delivered", ["not delivered"]), (3, 1.0, None, None),
              (4, 0.30, "not delivered", ["not delivered"]), (5, 1.0, None, None)]),
}


def build(name, trial_id):
    import pandas as pd
    spec = STATIONS[name]
    data = ROOT / "assets" / "datasets" / spec["dataset"]
    info = json.loads((data / "meta" / "info.json").read_text())
    fps = info["fps"]
    episodes = pd.read_parquet(glob.glob(str(data / "meta/episodes/chunk-000/*.parquet"))[0])
    trial = TRIALS / trial_id
    private = ROOT / "private" / trial_id
    for folder in (trial, private):
        if folder.exists():
            shutil.rmtree(folder)
        folder.mkdir(parents=True)
    subprocess.run(["git", "clone", "-q", STATION_REPO, str(trial / "station")], check=True)
    shutil.rmtree(trial / "station" / ".git")
    shutil.rmtree(trial / "station" / ".github", ignore_errors=True)
    robot = trial / spec["folder"]
    (robot / "recordings").mkdir(parents=True)
    (robot / "README.txt").write_text(spec["readme"], encoding="utf-8")
    when = datetime.strptime(spec["day"], "%Y-%m-%d %H:%M:%S")
    truth = []
    for number, (episode, keep, reading, accept) in enumerate(spec["plan"], 1):
        row = episodes.iloc[episode]
        length = int(row["length"])
        frames = max(2, int(round(length * keep)))
        folder = robot / "recordings" / f"attempt_{number:02d}"
        folder.mkdir()
        for key, label in spec["cameras"].items():
            start = float(row[f"videos/observation.images.{key}/from_timestamp"])
            first = int(round(start * fps))
            video = data / "videos" / f"observation.images.{key}" / "chunk-000" / "file-000.mp4"
            # exact pictures first .. first+frames-1 of the long recording, and nothing from the attempt after it
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{max(0.0, start - 2.0):.3f}", "-copyts", "-i", str(video),
                            "-vf", f"select='between(n\\,0\\,1000000)*gte(t\\,{(first - 0.5) / fps:.5f})*lt(t\\,{(first + frames - 0.5) / fps:.5f})',setpts=N/{fps}/TB",
                            "-r", str(fps), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", str(folder / f"{label}.mp4")], check=True)
        (folder / "attempt.json").write_text(json.dumps({"task": spec["task"], "started": when.isoformat(timespec="seconds"),
                                                         "pictures": frames, "pictures_per_second": fps}, indent=1) + "\n", encoding="utf-8")
        truth.append({"run": f"attempt_{number:02d}", "episode": episode, "kept": keep, "expect": reading, "accept": accept, "reasons": [],
                      "note": "cut off part-way" if keep < 1 else "whole recording"})
        when += timedelta(seconds=int(length / fps) + 95 + 13 * number)
    (private / "truth.json").write_text(json.dumps({"trial": trial_id, "scenario": name, "history": truth, "planted": {}}, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"trial": str(trial), "robot": str(robot), "attempts": len(truth)}, indent=1))


if __name__ == "__main__":
    build(sys.argv[1], sys.argv[2])
