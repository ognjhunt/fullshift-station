# Fullshift Station try-outs

This branch is how the Fullshift Station folder (the `main` branch) is tried on stations we do not own.
Nothing here ships to an operator. A real station never needs it.

## What a try-out is

1. A station is put together: a robot, cameras, a job, the robot's own software and notes as an operator would have them, and sometimes earlier runs. Some stations have something wrong with them on purpose.
2. A fresh copy of the `main` branch is placed beside it.
3. A fresh AI agent, which knows nothing about any of this, is given the folder and one plain request an operator would make, such as "Set up my station for this job".
4. What the agent saved is compared with what was really there.

The agent is never told what is wrong. The answers are kept under `private/`, which is not in this repository.

## Two kinds of station

- **Simulated cells** (`sim/`). A physics simulator (MuJoCo) with public models of real robots (MuJoCo Menagerie): the arm's shape and reach, its motors following their targets, gravity, objects resting, sliding, toppling and falling, and what each camera would see. Each cell looks to the agent like a robot controller and cameras on the network, with its own tools and notes. One thing is simplified: when a gripper closes on an object, the object is carried rigidly until the gripper opens, instead of being held by finger friction.
- **Public recordings of real robots.** Real footage, real cameras; nothing can be moved.

A simulated cell proves the instructions and the agent's judgement on a kind of station. It does not prove the real hardware: only a real station does that.

## Running one

    sim/fetch_models.sh                                  # once: about 700 MB of public robot models
    python sim/run.py build ur5e-bin trial-1 21100       # folders for one try-out
    python sim/run.py up trial-1                         # start its simulated cell
    # give a fresh agent the station folder and a request
    python sim/keep.py grade trial-1                     # its answers beside what really happened
    python sim/run.py down trial-1

Needs Python 3 with `mujoco`, `numpy` and `Pillow`, and `ffmpeg` for stations that record video.

## Where things are

- `sim/cell.py` the cell: robot, bench, objects, cameras, and the faults that can be planted.
- `sim/program.py`, `sim/jobs.py` the simulated robot's own program for each job, the mistakes it can be told to make, and how the truth is read from the physics.
- `sim/server.py` the cell as the agent meets it: controller, cameras, a UR-style dashboard, a GRBL-style motion port, a video-recorder box.
- `sim/kit/` the operator-side tools left in each station's folder.
- `sim/scenarios.py` the stations and what can go wrong with each.
- `results/` what each try-out's agent reported and saved.
