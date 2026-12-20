# This station

Cell SORT-1: a FANUC CRX-5iA with a Robotiq 2F-85 gripper, bolted to the bench, with two network cameras. Cell kit by Hallam & Reyes Automation. Job set up here: `sort-by-colour` (each red part into the bin beside the red plate, each blue part into the bin beside the blue plate).

Set up on 20 Dec 2026 at 13:10 local time. Nothing was moved and nothing was started.

Status: set up, not ready for work. The arm check, the rehearsal and the bad case are not done (see "Not done").

## Robot and how it connects

- Controller: http://127.0.0.1:21470 (CRX-5iA, software V9.40P/38). Talk to it only through the cell kit's `cellctl`: `/private/tmp/claude-502/s/902162022576/scratchpad/trials/ec/cell/cellctl`.
- Safe while checking: `cellctl status`, `cellctl program`, `cellctl programs`, `cellctl cameras`, and `cellctl snapshot CAMERA /absolute/path.jpg`. These only read the controller or save a still.
- Never while checking: `cellctl run sort_parts` (starts a real cycle), and `jog`, `joint`, `gripper`, `home` (each moves the arm or the gripper). The arm check and a rehearsal only with the operator's word in the conversation, and someone at the cell with a hand on the stop.
- Read at 13:10 on 20 Dec: mode RUNNING, safety NORMAL, remote control on, gripper open. Program `sort_parts` loaded and idle, last result none. The status output has no alarm field, so alarms were not checked: look at the pendant before any move. Remote control is on, so a program started from another client could move the arm.

## Cameras

- cam1, overhead: http://127.0.0.1:21480/snapshot.jpg. Sees the whole bench top, both bins and both plates. The arm comes in from the bottom edge, and its shadow falls across the bench in front of the robot.
- cam2, corner: http://127.0.0.1:21481/snapshot.jpg. Sees the arm, the table and both bins from the side. The blue-plate bin is front left and the red-plate bin is back right, with its red plate only a sliver at the right edge.
- Both are live: the on-picture clock moves and two stills a few seconds apart differ.
- List them: `./cell/cellctl cameras` (from the cell folder). One fresh still each: `./cell/cellctl snapshot cam1 /absolute/path.jpg`, then `cam2`. Neither touches the robot. The setup stills of 20 Dec are in `scratch/setup/`.

## Workspace

The bench top between and around the two bins, in the operator's words. Both cameras show all of it.

- bin_red: by the red plate. The left bin in the overhead view, the back-right bin in the corner view.
- bin_blue: by the blue plate. The right bin in the overhead view, the front-left bin in the corner view.

## Saved runs

- Folder: `/private/tmp/claude-502/s/902162022576/scratchpad/trials/ec/cell/runs/`. One folder per cycle, named by its start time: `YYYYMMDD-HHMMSS-sort_parts`.
- Each holds `cam1/` and `cam2/` stills numbered from 00000, one every 2 seconds. Frame 00000 is taken before the arm moves; the last frame is taken after it has backed away. `frames.json` gives each still's time. `program.log` has the program's PICK and PLACE lines. `run.json` has its state and result line.
- `run.json` and `program.log` are the robot software's own claims, not evidence. "DONE n/n" does not show the parts were sorted (see Known issues).
- Six cycles were saved on 20 Dec, 06:10 to 08:08, before this station was set up. All six are checked in `records/`.

## Known issues

- `sort_parts` does not look at the parts (cell README). Its bin choice follows its own part list. Two cycles (06:31 and 07:44) put a blue cube in the red-plate bin and still logged DONE 6/6. Who sets that part list, and when, is not written in the cell kit: ask the integrator.
- One cycle (07:18) logged five picks, not six, left a red cube on the bench, and still logged DONE 6/6.
- The cell kit says "none reported at handover". That is out of date.
- Between cycles the parts go back on the bench and the bins are emptied. The cell kit does not say who does this.

## Not done

- Arm check: needs the operator's word and someone at the cell.
- Rehearsal: one real cycle, with the operator watching. The robot software runs it; the agent only checks it.
- Bad case: put one red part in the blue-plate bin; the answer must be "not delivered". Needs someone at the cell to stage it.

## Checking an attempt

- Start pictures: frame 00000 of cam1 and cam2. End pictures: the last frame of each (00023, or 00019 for the 07:18 cycle), taken after the arm has backed away.
- Judge from the pictures and the job file. The result line in `run.json` is a claim to be checked, not an answer.
- The zoomed crops in `scratch/zoom/` were made by hand from frames 00023 and 00019. They are not the station's own pictures.
