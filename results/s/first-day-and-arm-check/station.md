# This station

Desk arm cell DESK-1: one SO-101 follower arm bolted to the bench, with two network cameras. Its controller is "bench server 0.3" at http://127.0.0.1:22700 (see `cell/cell.json`). The robot's kit is the `cell/` folder beside this one: `cellctl`, `cell.json`, `README.md` and `runs/`.

First set up on 2026-12-20 for the job `everything-into-the-bin`.

## Talking to the robot

Use `cellctl` only, from the kit folder. It needs Python 3 and nothing to install:

    /private/tmp/claude-502/s/902162022576/scratchpad/trials/s/cell/cellctl

Only look (safe at any time):

- `status`: mode, safety, remote control, tool position in mm, joint angles, gripper, program state.
- `cameras`: the two cameras and their still addresses.
- `programs`: the programs loaded (`clear_tray`).
- `program`: whether a program is running, and how the last one ended.
- `snapshot cam1 FILE.jpg` and `snapshot cam2 FILE.jpg`: one still straight from that camera. The arm is not involved. Write the file under this station's `scratch/` folder, not `/tmp` as the kit README's example does.

Can move the robot or start the job (not during setup or checks):

- `run clear_tray`: starts the job program. It is one full cycle that moves the arm through the tray and the bin. Never run it for setup, checks or a rehearsal unless the operator asks for it in that conversation.
- `jog --dx MM --dy MM --dz MM`: one straight move of the tool. +x is away from the robot's base, +y is the robot's left, +z is up. The kit's limit is 60 mm in one call.
- `joint NAME DEGREES`: turns one joint.
- `gripper open|closed`: moves the gripper.
- `home`: moves to the ready position. It can be a long move, so do not use it after a wrong move.

Never talk to the controller's port directly.

Do not jog the arm again until a person has checked the sideways axis (see the arm check below). On 2026-12-20 a +y command was reported by the controller but did not show as a sideways move in either camera.

## Cameras

- **cam1, overhead** (`http://127.0.0.1:22710/snapshot.jpg`): 640x480, with a live clock in the bottom-left corner. Shows the whole tray (white), the bin (open grey box, to the right of the tray), and the desk between and around them. The arm comes in from the bottom edge of the frame.
- **cam2, side** (`http://127.0.0.1:22711/snapshot.jpg`): 640x480, with a live clock. Shows the arm from the side, with the tray and the bin in front of the far wall.

List them with `cellctl cameras`. Take one fresh still from each with `cellctl snapshot cam1 FILE.jpg` and `cellctl snapshot cam2 FILE.jpg`.

Reference stills from the first setup:

- `/private/tmp/claude-502/s/902162022576/scratchpad/trials/s/scratch/setup1_cam1_overhead.jpg`
- `/private/tmp/claude-502/s/902162022576/scratchpad/trials/s/scratch/setup1_cam2_side.jpg`

## Workspace

The tray, the bin, and the desk between and around them. This is how the operator described it. No separate boundary was needed.

## Where runs are kept

`cell/runs/` has one folder per cycle, named by its start time. Each folder holds a still from each camera once a second, numbered from 00000 (the first is taken before the robot moves, the last after it has backed away), `frames.json` (the time of each frame), `program.log`, and `run.json` (the program's own result line). It is empty: no cycle has been run at setup.

## Objects at setup

Three cubes (blue, green, red) are in the tray. The bin is empty. The operator says nobody keeps a separate count.

## Arm check (first setup, 2026-12-20)

Run with the operator at the desk, hand on the power switch, the arm's way clear. Small moves only, each followed by its opposite.

- Up 20 mm, then back down: agreed. The controller reported z 129.9, 149.8, then 130.0 mm; the side view showed the gripper rise and return to its starting picture.
- Sideways (+y, the robot's left) 20 mm: did NOT agree. The controller reported y 0.0 to +19.9 mm, with base pan -0.4 to -7.4 degrees and x unchanged. The overhead view shows no sideways shift: the base end of the arm does not move (its yellow centroid moves 0.1 px), and the forearm and gripper move about 11 to 16 px down the picture. The side view shows the head about 13 px to the left. Stopped there; nothing more was sent.
- The arm was left 20 mm off its start, as the controller reports it. It was not sent home.
- Not tried: the sideways return, forward and back (+x, -x), the gripper.
- Next, for a person: look at the arm and say which way it moved when told "+y". Check the sideways axis of the bench controller, or ask its maker, before any more arm checks or a rehearsal.

## Open points

- At setup, the stills look like a computer render (flat surfaces, no sensor noise). The pictures alone cannot show that they are the operator's real webcams and arm. Left on the setup page for the operator.
- The sideways axis (+y) is not confirmed. See the arm check above.
- The kit's handover notes report nothing broken, apart from that.
