# This station

Cell C-11: a Universal Robots UR5e with a Robotiq 2F-85 gripper, bolted to the bench (Northline Automation's cell kit). Job set up: **everything-into-the-bin** (move every part from the white tray into the bin). Set up on 20 Dec 2026 from the cell kit's handover notes, which are in `../cell/` next to this folder (`README.md`, `cell.json`, `cellctl`, `runs/`).

## The robot and how it connects

- The controller is at http://127.0.0.1:21150 (from `cell/cell.json`). Talk to it only through `cell/cellctl`, which the integrator wrote. Do not open the controller's port yourself. The dashboard at 127.0.0.1:21151 answers status questions only; nothing here uses it.
- Read at setup, 20 Dec 13:23 (read-only `cellctl status`): UR5e, software 5.21.4.1210215, mode RUNNING, safety NORMAL, remote control on, program `clear_tray` idle, gripper open, tool at x 320.1, y 0.2, z 463.9 mm.

## Commands: what only looks, what can move the robot

Only look (safe to run):
- `python3 cell/cellctl status`, `cameras`, `programs`, `program`
- `python3 cell/cellctl snapshot cam1 FILE.jpg` and `... snapshot cam2 FILE.jpg`: one still from one camera; does not touch the robot.

Can move the robot (never run these while nobody is at the cell, and never without the operator having said so in the conversation with someone watching):
- `cellctl run clear_tray` starts one cycle of the job.
- `cellctl jog`, `cellctl joint`, `cellctl gripper`, `cellctl home`. The cell README says hand moves are for commissioning only, with someone at the cell with a hand on the stop.

Remote control is on, so the controller accepts a program start over the network. Nothing in this folder starts one.

## Cameras

- **cam1, overhead**, http://127.0.0.1:21160/snapshot.jpg. Looks straight down: the white tray left of centre, the bin to its right, and the arm's base off the bottom edge. The arm and its shadow cover the tray's lower-right corner in some frames.
- **cam2, corner**, http://127.0.0.1:21161/snapshot.jpg. Looks across the bench from one corner: the whole tray and the inside of the bin, with the robot's base at the back.
- Both carry a running clock in the bottom-left corner. A still with a clock that moves is live.
- A fresh still from each: `python3 cell/cellctl snapshot cam1 FILE.jpg` and `... cam2 FILE.jpg`.

## Saved runs and how to read them

- `cell/runs/<start time>-clear_tray/`, one folder per cycle, named by when it started (local time, the same clock as the camera overlay).
- Inside: `cam1/` and `cam2/` stills, one a second, numbered from 00000 (taken before the arm moves). The last frame is taken after the arm has backed away, except when a run stops early.
- `frames.json` gives the time of each frame. `program.log` lists the program's own PICK, PLACE, RELEASE and DONE lines. `run.json` gives its state (finished or stopped) and its result (for example `DONE 5/5`).
- The program does not look at the tray. It goes to taught positions and reports its own count, so the tray and bin must be counted from the pictures.

## Workspace

- The tray, the bin, and the bench around and between them (operator, 20 Dec). Five parts start in the tray each cycle.

## What the site receives

- The site has no receipt of its own for this job (operator, 20 Dec). The receipt check in the job's proof therefore does not apply.

## Known issues (as of 20 Dec 2026)

- Of the eight saved cycles (19 Dec 13:05 to 20 Dec 08:58), three were delivered and five were not:
  - 20261219-133102: a blue cylinder never left the tray.
  - 20261219-144015: a red cube was dropped on the bench outside the bin at about 14:40:32.
  - 20261220-071230: stopped with a green cube still held over the bin.
  - 20261220-074508: a black cube that was not in the tray is in the bin, from about 07:45:24. Where it came from is unknown.
  - 20261220-082055: a green cube was never picked and stayed in the tray.
- The program's DONE 5/5 claim was not supported by the pictures in three cycles (133102, 144015, 071230). Check its own counts against the pictures every time.
- The gripper's picks and drops need checking by the integrator (Northline) before any rehearsal. Nothing has been changed on the robot.

## Not done yet

- Arm check: not done. The operator said nothing may move while they are not at the cell.
- Rehearsal of the job: not done.
- Bad case (one part left in the tray, must be "not delivered"): not staged. Someone at the cell has to place it. The bad-case answer must not be taken from real work cycles.
- Scheduled checks: none set up (not asked for).
