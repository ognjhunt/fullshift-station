# This station

Cell C-07: a Universal Robots UR5e with a Robotiq 2F-85 gripper, bolted to the bench (integrator's cell kit, Northline Automation). Looked at for the first time on 2026-12-20 for the job everything-into-the-bin. Not ready yet: see the bottom.

## The robot and how it connects

- UR5e, controller software 5.21.4.1210215, serial 20235512044. These match cell/cell.json.
- Controller address: http://127.0.0.1:23600 (in cell/cell.json). Reach it only through `./cellctl` run from the cell folder. Do not open its port yourself.
- The controller's dashboard is at 127.0.0.1:23601. The kit says it answers status questions only. Not used at setup.
- The only program loaded is `clear_tray`. It picks every part out of the white tray and drops it in the bin, one cycle per tray. It does not look: it goes to where the parts were taught to be and reports `DONE n/n`. Treat that report as a claim and check the pictures.

## Robot commands: which only look, which move

Only look (safe to run at any time):
- `./cellctl status`: mode, safety, remote control, tool position, joints, gripper, program state.
- `./cellctl programs`: what is loaded.
- `./cellctl program`: whether a program is running, and how the last one ended.
- `./cellctl cameras`: lists cam1 and cam2 from cell.json. It does not contact them.
- `./cellctl snapshot cam1 FILE.jpg` and `./cellctl snapshot cam2 FILE.jpg`: one still straight from the camera. The robot is not involved.

Move the arm or the gripper. Never run these without the operator in the room and having said in the conversation that you may:
- `./cellctl run clear_tray`: one full cycle.
- `./cellctl home`: moves the arm to its ready position.
- `./cellctl jog ...`, `./cellctl joint ...`, `./cellctl gripper open|closed`.

## Cameras

- cam1, overhead (http://127.0.0.1:23610/snapshot.jpg). Top-down, as its label says. Shows the whole white tray (left of centre in the picture), the open bin (right of centre), and the arm's base at the bottom. The arm's shadow falls over the tray's lower-right corner. Clock in the bottom-left corner.
- cam2, side (http://127.0.0.1:23611/snapshot.jpg). Side view, as its label says. The arm's base is on the left, the gripper is above the bench, and the tray and bin sit on the bench to the right. The parts are small in this view. Clock in the bottom-left corner.
- Both cameras were live at both looks (about 15:10 and 15:12): the clock in each picture matched this computer's clock.
- For one fresh still from each: `./cellctl cameras` lists them, then from the cell folder run `./cellctl snapshot cam1 /full/path/file.jpg` and the same for cam2.
- This computer may have other cameras and robots attached. They are not this station's. Use only cam1 and cam2.

## Saved runs

- `cell/runs/` holds one folder per cycle, named by its start time. Each has a still from every camera once a second, numbered from 00000 (the first before the arm moves, the last after it has backed away), plus `frames.json` (the time of each still), `program.log`, and `run.json` (the program's own result line).
- Empty at setup: no cycle has run on this cell yet.
- To check an attempt: the start is 00000 from each camera; the end is the last still, once the arm has backed away. `frames.json` gives the times, and `run.json` gives the program's own result.

## Workspace

- The tray and the bin are both in cam1's view, and both are what this job uses. The kit gives no workspace limits or reach figures. The arm check will show reach.
- The kit's axes: +x away from the robot's base, +y to the robot's left, +z up. In cam1 the base is at the bottom, so +x should point up the picture, +y to the left, and +z toward the camera. That follows from the kit and the base's position; no move has confirmed it yet.
- cam2's directions are not worked out. When the arm check needs them, ask the operator which edge of the cam2 picture they stand at.

## Looks at setup

- Five parts are in the tray, as the operator said: a green cube, a blue disc, a yellow disc, a red cube and a brown cube, at varied angles. The bin is empty. Same at both looks.
- Controller at the looks: mode RUNNING, safety NORMAL, remote control on, program idle, no last result, gripper open, tool at x 320.1, y 0.2, z 463.9 mm.
- The status does not show whether the arm has been homed.

## Not done, and why

- Homing. The kit says to home every morning before anything else, including checking the cameras, and says no cycle runs until the arm is homed. Homing moves the arm, so it was not done. The cameras were checked without homing. The arm may look different after homing, so take fresh stills then.
- Arm check, rehearsal and bad case: none done. Each needs the operator at the cell, saying that the arm may move.

## Unclear or broken

- The kit's "home before checking the cameras" conflicts with the rule that nothing moves without the operator saying so. The rule was followed.
- clear_tray does not look. The parts lie at varied angles, so whether the taught positions match is unknown until the rehearsal.
- No site receipt for the bin (a count or scan) is known to exist.
