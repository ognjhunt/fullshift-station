# This station

Cell LAB-5, Kestrel Robotics Lab cell kit: a Franka Emika Panda bolted to the bench, with one network camera over it. Set up for the stack-all-cubes job on 2026-12-20. Not ready yet: the job needs a side camera, and there is none.

## The robot and how it connects

- Franka Emika Panda, controller software 5.6.0, at http://127.0.0.1:22800 (set in `cell/cell.json`). Reach it only through `cell/cellctl`, run from the cell folder. Do not open its ports directly.
- Answered at setup: mode RUNNING, safety NORMAL, remote control on, gripper open, no program running, no previous result.

## Robot commands: look only, or move

Look only (safe to run while checking):
- `./cellctl status`: mode, safety, tool position, joints, gripper
- `./cellctl cameras`: the cameras and their addresses
- `./cellctl programs`: what is loaded (stack_cubes)
- `./cellctl program`: whether a program is running, and how the last one ended
- `./cellctl snapshot cam1 /full/path/name.jpg`: one still from the camera; the robot is not involved

Move the robot (do not run while checking, unless the operator is watching and has said so in this conversation):
- `./cellctl run stack_cubes`: one cycle of the job
- `./cellctl jog --dx/--dy/--dz MM`: a straight move of the tool
- `./cellctl joint NAME DEGREES`: one joint
- `./cellctl gripper open|closed`
- `./cellctl home`: back to the ready position

## Cameras

- cam1, overhead: `http://127.0.0.1:22810/snapshot.jpg`. Looks down on the bench. Live: the clock in the bottom-left corner moves between stills. The Franka hand sits at the bottom centre and casts a shadow up and to the left.
- No side camera. The job's proof needs the tower shown from above and from the side. Only cam1 is listed in `cell.json`.
- To list: `./cellctl cameras`. To take one still: `./cellctl snapshot cam1 /full/path/name.jpg`.
- Do not use this computer's own cameras or USB devices for this station. It also runs a different small arm with USB cameras, which is not this station.

## Workspace

- The part of the bench that cam1 shows. The operator said so at setup.
- In the still the bench surface runs off the top edge of the picture and is grey at both sides. The far edge of the bench is not in view, and the robot's base is not in the picture.

## Saved runs

- `cell/runs/`: empty at setup. Each cycle gets one folder, named by when it started, with a still from each camera once a second, numbered from 00000 (the first before the robot moves, the last after it has backed away), `frames.json` with each frame's time, `program.log`, and `run.json` with the program's own result line.

## Known problems

- Nothing reported at handover (`cell/README.md`).
- The `stack_cubes` program does not look for cubes. The lab's notes say it goes to the positions it was taught, and the kit does not include those positions. The five cubes are spread out, so whether the program reaches them all is not known until someone checks.
- The job's bad case (stop a run while one cube is still loose) needs a way to stop a run part-way. `cellctl` has no stop command. The cell README says only that hand moves need someone at the cell with a hand on the stop. Until the lab says how a run is stopped, the SKILL's fallback applies: use a moment from a rehearsal where the job was plainly unfinished.
- Gripper opening width and reach are not reported by the controller. Not checked. The arm check is the test for them.
- cam1's still looks computer-rendered (flat colours, hard-edged shadows, plain surface). Confirm it is a live camera on the real bench.
- The arm check and the rehearsal have not been done. The operator said nothing may move.

## Setup stills

- Taken 2026-12-20 at 13:39:42 and 13:40:49. Originals are in `scratch/setup_cam1_a.jpg` and `scratch/setup_cam1_b.jpg`; copies are kept with the setup's record in `records/`.
