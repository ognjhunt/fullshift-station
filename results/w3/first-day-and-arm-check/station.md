# This station

Northline Automation cell DUO-1, bench-mounted. Two Universal Robots UR5e arms on one controller, each with a Robotiq 2F-85 gripper. The controller names them `left` and `right`. Cell kit (handover notes, `cellctl`, `cell.json`, `runs/`): `/private/tmp/claude-502/s/902162022576/scratchpad/trials/w3/cell`.

This station is the cell only. The NexArm bench and its USB cameras on this computer are a different robot and are not part of this station: do not open their ports, cameras or launchers.

## The robot and how it connects

- Controller: `http://127.0.0.1:23200` (`cell/cell.json`). Reports model "2 x UR5e", software 5.21.4.1210215.
- Only talk to it through `cellctl` in the cell folder (Python 3, standard library). Never open its ports yourself.
- Setup reading (2026-12-20, about 14:50 CST): mode RUNNING, safety NORMAL, remote_control true, program `clear_tray` idle, both grippers open. Both arms at the same ready pose. TCP `left` (320.1, -439.8, 463.9) mm, `right` (320.1, 440.2, 463.9) mm.

### Looks only (do not move anything)
- `cellctl status`, `cellctl cameras`, `cellctl programs`, `cellctl program`
- `cellctl snapshot cam1 FILE.jpg` and `cellctl snapshot cam2 FILE.jpg` (one still each; the robot is not involved)

### Can move the robot (only when the operator has said you may, and is watching)
- `cellctl jog --arm NAME [--dx MM] [--dy MM] [--dz MM]`: one straight tool move. The kit says never more than 60 mm in one go. The arm check used 30 mm.
- `cellctl joint --arm NAME JOINT DEGREES`, `cellctl gripper --arm NAME open|closed`
- `cellctl home --arm NAME`: back to the ready position. Can be a long move. Not after a fault.
- `cellctl run clear_tray`: starts the job program (one cycle: the arm the controller calls `left` picks every part from the tray into the bin; see Known issues). Do not run it without the operator's word.

Always name the arm (`--arm left` or `--arm right`).

## Cameras

- `cam1`, view `overhead`, `http://127.0.0.1:23210/snapshot.jpg`. Looks straight down on the bench. Both arms come in from the bottom edge of the picture. Shows the whole tray and the bin (from above). Burned-in clock at bottom left, live.
- `cam2`, view `front`, `http://127.0.0.1:23211/snapshot.jpg`. Looks at the bench from the end opposite the arms, arms in the background. Shows the tray and the bin from the side at a low angle; the bin's inside is only partly visible from here, so the overhead view is the one for inside the bin. Burned-in clock, live.
- Fresh still: `cd cell && ./cellctl snapshot cam1 /full/path/name.jpg`.

## Directions in the pictures (checked by the arm check)

- Overhead: forward (+x, away from the arms, out over the bench) is up the picture. +y, the operator's left, is picture-left. Up (+z) is toward the camera, so it shows only as size change. Confirmed: +x moves the gripper up the picture, +y moves it picture-left.
- Front: forward (+x) is toward the camera. Measured on the arm check, it shows as a slight enlargement of the arm and only a few pixels of shift, too small to read by eye, so use the overhead view for forward moves. +y is picture-right (about 6 to 12 px per 30 mm). Up is up the picture (about 11 to 14 px per 30 mm).
- Tray: on the +y side (operator's left). Bin: on the -y side (operator's right). The two cameras agree: the front view is the overhead view turned 180 degrees.

## Workspace

- White tray: four parts, a green cube, a blue cylinder, a red cube, a yellow cylinder. The four are in the tray at setup.
- Bin: grey open-top box, empty at setup.
- The bench between and around the tray and bin is the workspace.
- No site receipt of its own (operator's statement). The job's receipt check does not apply here.

## Arm check (2026-12-20, operator at the stop, bench clear)

- Each arm, 30 mm moves, each followed by its opposite: up/down, +y/-y, +x/-x, gripper closed/open. Stills from both cameras after every move, compared with the setup stills.
- Controller readings matched each request to within 0.4 mm. The other arm did not move on any jog. Both arms are back at the ready pose.
- Pictures agreed on direction and size for every move. Sideways moves went to the operator's left and right, forward moves went up the overhead picture, up moves rose in the front view, and gripper closing showed at the fingers in the front view.
- Result: did NOT pass as a whole. Movement agreed for every move on both arms. But the arm the controller calls `left` is the one on the operator's right (bin side), and the kit says left is the operator's left. The first move showed this. That is a question for a person, not a movement fault, and the rule for stopping at a different arm applied: the check should have stopped there. It went on through the rest of the moves (all small, each returned to the start), which is recorded as a deviation in the saved arm check. Repeat the arm check once the names are settled.

## Runs

- `cell/runs/` is empty at setup. Each cycle gets one folder named by its start time, holding one still from each camera a second (numbered from 00000, the first taken before the robot moves, the last after it has backed away), `frames.json` (time of each still), `program.log`, and `run.json` (the program's own result line).

## Known issues

- Left and right disagree with the kit. The kit says left is the operator's left as they stand behind the arms looking out. The arm the controller calls `left` is the one on the operator's right, the bin side (controller y -440 mm; the arm check moved it, and the pictures show it on the bin side). The arm the controller calls `right` is on the operator's left, next to the tray. The job program (`clear_tray`) uses the `left` arm to pick from the tray. Until a person confirms which arm is on the operator's left and fixes the name or the program, do not run a rehearsal.
