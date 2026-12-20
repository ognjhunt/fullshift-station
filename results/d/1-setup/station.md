# This station

Cell PAL-3 (Brightwater Integration cell kit), set up for the fill-the-pallet job on 2026-12-20. First setup only: the arm check and the rehearsal have not been run, and the old cycles have not been read.

## The robot

- UFACTORY xArm 7, bolted to the bench. Controller: http://127.0.0.1:21300 (in `../cell/cell.json`), software 2.5.3.
- The cell is on the cell network, which this computer is plugged into. Everything goes through `cellctl` in `../cell/` (Python 3, nothing to install). Do not talk to the controller address yourself.
- At setup, the controller answered `status`: responding. Mode POWER_OFF, safety NORMAL, remote control on, gripper open, program idle, no program running, tool at x 260 mm, y 0, z 377 mm. So it is responding but powered off. A person has to power the arm on at the cell. The kit has no command for that and does not say how, so it is written down here as a person's job.

## What must not be run while checking

These move the robot or start a cycle. Do not run them during a setup or a check. Run them only when the operator is at the cell with a hand on the stop and has said in the conversation that you may:

- `../cell/cellctl run fill_pallet` (one cycle), `jog`, `joint`, `gripper`, `home`.

Safe to run for a check: `status`, `programs`, `cameras`, `snapshot`. `program` is read-only too, but it reports how the last cycle ended, so leave it until the old cycles are checked.

Do not read anything in `../cell/runs/` until the operator says the old cycles can be checked.

## Cameras

- **cam1, overhead**, `http://127.0.0.1:21310/snapshot.jpg`. Looks down on the bench. The white tray (six yellow cubes) is on the left and the brown pallet (six white square slots) on the right. A grey shape (the arm, its gripper, or its shadow) lies over the tray's lower-right cube, so that cube is partly hidden from this view.
- **cam2, front**, `http://127.0.0.1:21311/snapshot.jpg`. Looks at the table from the front. The pallet is on the left and the tray on the right. The arm stands at the back of the table with its gripper open.
- List the cameras: `../cell/cellctl cameras`. One fresh still from one camera: `../cell/cellctl snapshot cam1 /full/path/to/file.jpg` (or `cam2`). A snapshot does not involve the robot.
- Other cameras on this computer, including any USB camera that belongs to another arm, are not station cameras. Never use them.
- The first setup's stills are the baseline. There was no earlier still to compare.

## The job

- `fill-the-pallet`: the program `fill_pallet` (loaded on the controller) takes parts from the white tray and sets one on each white slot of the pallet. One cycle is one pallet.
- At setup there were six parts in the tray and six empty slots on the pallet, with nothing else on the table in either view.

## Where the robot software keeps its runs

- `../cell/runs/`: one folder per cycle, named by when it started. Each has a still from each camera once a second, numbered from 00000 (the first is taken before the robot moves, the last after it has backed away), `frames.json` (the time of each still), `program.log`, and `run.json` (the program's own result line). This is from the kit's README. Not opened at setup. Treat the result line as the robot's claim and check it against the pictures.

## Workspace

- The table top in front of the arm, from the robot's base at the back edge to the front edge, where the tray and pallet sit. This is inferred from the front still. The overhead still does not show the table's edges.

## Arm check (not done)

Run only with the operator at the cell and watching. Tell the operator what is about to move, and wait until nothing is in the way. The kit's directions: `+x` is away from the base, out over the bench; `+y` is to the robot's left; `+z` is up. Note that the grey shape over the tray corner is in cam1's view now.

1. `../cell/cellctl status` before and after each move. Compare `tcp_mm`.
2. One move at a time, never more than 60 mm in one go: `jog --dz 10` (up first), then `--dz -10`, then `--dy` both ways, `--dx` both ways, then `gripper closed` and `gripper open`.
3. After each move, take a fresh still from both cameras and compare it with what was asked and what `status` reports.
4. Stop at the first move that goes the wrong way or does not happen, and send nothing more.

## Not checked yet

- The arm check, the gripper's grip on a part, and a rehearsal (one unit, then the bad case with one slot left empty).
- The old cycles in `../cell/runs/`.
- USB and serial devices on this computer. The cell is reached over the network at 127.0.0.1, so they were not listed.

## Known issues

- The handover note says "None reported at handover." That is the integrator's claim and has not been confirmed.
- The controller is powered off (mode POWER_OFF).
- The grey shape over the tray's lower-right cube in cam1 may hide that cube's position.
