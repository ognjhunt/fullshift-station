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
- Inside: `cam1/` and `cam2/` stills, numbered from 00000 (taken before the arm moves). They come about every 2 seconds, not every second (checked against frames.json, 20 Dec later); the last frame is at the run's end time. The last frame is taken after the arm has backed away, except when a run stops early.
- `frames.json` gives the time of each frame. `program.log` lists the program's own PICK, PLACE, RELEASE and DONE lines. `run.json` gives its state (finished or stopped) and its result (for example `DONE 5/5`).
- The program does not look at the tray. It goes to taught positions and reports its own count, so the tray and bin must be counted from the pictures.

## Workspace

- The tray, the bin, and the bench around and between them (operator, 20 Dec). Five parts start in the tray each cycle.

## What the site receives

- The site keeps a tally sheet: a count per day, with no unit IDs. It says 3 trays accepted on 19 Dec and 1 on 20 Dec (operator, 20 Dec, later). The job's receipt check applies, and it does not match the pictures. See the update at the end of this file. (Earlier note, now corrected: "the site has no receipt of its own" was wrong.)

## Known issues (as of 20 Dec 2026)

- Of the eight saved cycles (19 Dec 13:05 to 20 Dec 08:58), the agent's answers are three delivered and five not delivered. A person has since decided 20261220-074508 delivered, so the count now shows four delivered (see the update):
  - 20261219-133102: a blue cylinder never left the tray.
  - 20261219-144015: a red cube was dropped on the bench outside the bin at about 14:40:32.
  - 20261220-071230: stopped with a green cube still held over the bin.
  - 20261220-074508: a black cube that was not in the tray is in the bin, from about 07:45:24. The agent's answer is not delivered, because the job's reject list names an object in the bin that was not in the tray. The operator says they dropped the black block into the bin by mistake while the robot was working, and that all five tray parts went in; they decided delivered. In frames 05 to 09 of both cameras I see no person and no hand.
  - 20261220-082055: a green cube was never picked and stayed in the tray.
- The program's DONE 5/5 claim was not supported by the pictures in three cycles (133102, 144015, 071230). Check its own counts against the pictures every time.
- The gripper's picks and drops need checking by the integrator (Northline) before any rehearsal. Nothing has been changed on the robot.

## Not done yet

- Arm check: not done. The operator said nothing may move while they are not at the cell.
- Rehearsal of the job: not done.
- Bad case (one part left in the tray, must be "not delivered"): not staged. Someone at the cell has to place it. The bad-case answer must not be taken from real work cycles.
- Scheduled checks: none set up (not asked for).

## Update, 20 Dec, later (operator's review, count and pack)

- Checked by hand from the saved frames: start and end of all eight cycles, both cameras, plus the bin for 074508 (frames 05 to 09) and 144015 (frames 07 to 09). Every answer above holds, the same as the earlier notes. No duplicate frames across the 308 saved frames, and every frame's file time matches frames.json.
- Decision recorded: 20261220T193323Z-20261220-074508-clear-tray is "delivered" by a person, with the operator's reason. The agent's answer, "not delivered", stays beside it.
- Count after the decision: 19 Dec accepted 2, rejects 2. 20 Dec accepted 2 (one of them by the operator's decision), rejects 2.
- Against the site's tally. 19 Dec: site 3, count 2. The tally has no unit IDs, so the extra unit cannot be named from it. The two 19 Dec units the pictures do not support are 133102 (blue cylinder still on the tray) and 144015 (red cube on the bench outside the bin). One rule that gives both site totals is "tray empty, run finished, no extra object in the bin". Under that rule 144015 is counted. That is an inference from the totals, not something the site has said. 20 Dec: site 1, count 2. The only difference is 074508. Before the decision both were 1.
- Checking an attempt again replaces its count answer and drops a person's decision. This was tested on a copy of the records. Do not re-record an attempt that has a decision. If one is re-recorded, decide it again.
- The station-level question about the black cube, and the "missing" line, still come from the 13:23 look. They stay until a new setup look is saved with fresh stills. The operator's answer is in the record.
- Pack: pack.zip, 56 files, 1.53 MB. It contains the text "cell/runs" from the station's notes, and the eight cycle names, which match the run folders in cell/runs. It has no absolute paths, controller or camera addresses, or user and host names.
- Not done: the arm check, the rehearsal and the bad case. No robot command and no camera command was run for this update.
