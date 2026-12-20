# This station

Cell C-11: a Universal Robots UR5e with a Robotiq 2F-85 gripper, bolted to the bench (Northline Automation's cell kit). Set up on 20 Dec 2026 from the cell kit's handover notes, which are in `../cell/` next to this folder (`README.md`, `cell.json`, `cellctl`, `runs/`).

## Jobs on this cell

- **cubes-into-the-bin**, the job set up now (from the afternoon of 20 Dec): move the cubes from the white tray into the bin and leave the cylinders in the tray. One tray is still one unit (operator, 20 Dec afternoon). Northline's program for it is `kit_cubes`.
- **everything-into-the-bin**, 19 Dec to the morning of 20 Dec: move every part from the tray into the bin. Program `clear_tray`.
- Check a cycle against the job the site wanted when it ran, whatever program the robot ran, and say in the answer when the two differ. On 20 Dec the operator put the change at lunch: no cycle ran between 08:58 and 13:05.

## The robot and how it connects

- The controller is at http://127.0.0.1:23700 (from `cell/cell.json`). Talk to it only through `cell/cellctl`, which the integrator wrote. Do not open the controller's port yourself. The dashboard at 127.0.0.1:23701 answers status questions only; nothing here uses it.
- Read at setup, 20 Dec 13:23 (read-only `cellctl status`): UR5e, software 5.21.4.1210215, mode RUNNING, safety NORMAL, remote control on, program `clear_tray` idle, gripper open, tool at x 320.1, y 0.2, z 463.9 mm.
- Read again 20 Dec 15:14: the same, except that no program is named and no last cycle is reported (`cellctl program` gives name, result and run all empty), so the controller does not confirm how the last cycle ended. Programs loaded: `clear_tray` and `kit_cubes`. The status also carries `dashboard_model: UR5` beside `model: UR5e`, with the same serial, 20235512044.

## Commands: what only looks, what can move the robot

Only look (safe to run):
- `python3 cell/cellctl status`, `cameras`, `programs`, `program`
- `python3 cell/cellctl snapshot cam1 FILE.jpg` and `... snapshot cam2 FILE.jpg`: one still from one camera; does not touch the robot.

Can move the robot (never run these while nobody is at the cell, and never without the operator having said so in the conversation with someone watching):
- `cellctl run PROGRAM` starts one cycle. `run kit_cubes` is the current job's program; `run clear_tray` is the old job's. Both are loaded, and `clear_tray` puts the cylinders in the bin too: it was run for the current job once, at 14:15 on 20 Dec.
- `cellctl jog`, `cellctl joint`, `cellctl gripper`, `cellctl home`. The cell README says hand moves are for commissioning only, with someone at the cell with a hand on the stop. It also says: never more than 60 mm in one jog; +x is away from the robot's base, +y to the robot's left, +z up.

Remote control is on, so the controller accepts a program start over the network. Nothing in this folder starts one.

## Cameras

- **cam1, overhead**, http://127.0.0.1:23710/snapshot.jpg. Looks straight down: the white tray left of centre, the bin to its right, and the arm's base off the bottom edge. The arm and its shadow cover the tray's lower-right corner in some frames, and a part there shows darker.
- **cam2, corner**, http://127.0.0.1:23711/snapshot.jpg. Looks across the bench from one corner: the whole tray and the inside of the bin, with the robot's base at the back. A part low in the bin can hide behind another one; check it from above.
- Both carry a running clock in the bottom-left corner. A still with a clock that moves, or that agrees with this computer's, is live.
- A fresh still from each: `python3 cell/cellctl snapshot cam1 FILE.jpg` and `... cam2 FILE.jpg`.
- The view the operator last accepted is still the first setup's (`records/station-20261220T193243Z`, 13:23). The 15:15 stills (`records/station-20261220T212237Z`) match it pixel for pixel outside the clock, so neither camera has moved.
- Cubes and cylinders: from above a cube shows a square and a cylinder a circle; from the corner a cube has flat sides and a cylinder a round top. Today the cubes are red, green and orange and the cylinders yellow and blue, but the job goes by shape.

## Saved runs and how to read them

- `cell/runs/<start time>-<program>/`, one folder per cycle, named by when it started (local time, the same clock as the camera overlay) and by the program it ran. Read the program from the name: it is not always the job's.
- Inside: `cam1/` and `cam2/` stills, numbered from 00000 (taken before the arm moves). They come about every 2 seconds, not every second as the cell README says (checked against frames.json for all 14 runs, 20 Dec); the last frame is at the run's end time. The last frame is taken after the arm has backed away, except when a run stops early.
- `frames.json` gives the time of each frame. `program.log` lists the program's own PICK, PLACE, RELEASE and DONE lines (most logs have no DONE line). `run.json` gives the program, its state (finished or stopped) and its result (for example `DONE 3/3`).
- The programs do not look. They go to taught positions and report their own count, so the tray and bin must be counted from the pictures. `kit_cubes` reported DONE 3/3 after logging four picks (13:22) and after logging two picks (13:58): its result does not even agree with its own log.
- The six afternoon folders were written into `cell/runs` at about 15:11 on 20 Dec (the folders' own times), not as each cycle ran: the notes made here at 13:23 and at about 14:15 list only the eight older cycles. Inside each folder the frames' clocks, their file times and frames.json agree, and no frame repeats across the 478 frames of all 14 runs.

## Workspace

- The tray, the bin, and the bench around and between them (operator, 20 Dec). Five parts start in the tray each cycle; in every cycle since lunch, three cubes and two cylinders, laid out differently each time.

## What the site receives

- The site keeps a tally sheet: a count per day, with no unit IDs. It says 3 trays accepted on 19 Dec and 1 on 20 Dec (operator, 20 Dec, later). The job's receipt check applies, and it does not match the pictures. See the update further down. (Earlier note, now corrected: "the site has no receipt of its own" was wrong.)
- Not known yet: whether the tally counts the afternoon's cubes-into-the-bin trays apart from the morning's trays, and what it says for them. Asked on the page, 20 Dec 15:22.

## Known issues (as of 20 Dec 2026, 15:25)

- everything-into-the-bin. Of the eight saved cycles (19 Dec 13:05 to 20 Dec 08:58), the agent's answers are three delivered and five not delivered. A person has since decided 20261220-074508 delivered, so the count now shows four delivered:
  - 20261219-133102: a blue cylinder never left the tray.
  - 20261219-144015: a red cube was dropped on the bench outside the bin at about 14:40:32.
  - 20261220-071230: stopped with a green cube still held over the bin.
  - 20261220-074508: a black cube that was not in the tray is in the bin, from about 07:45:24. The agent's answer is not delivered, because the job's reject list names an object in the bin that was not in the tray. The operator says they dropped the black block into the bin by mistake while the robot was working, and that all five tray parts went in; they decided delivered. In frames 05 to 09 of both cameras I see no person and no hand.
  - 20261220-082055: a green cube was never picked and stayed in the tray.
- cubes-into-the-bin. Of the six cycles since lunch on 20 Dec, three are delivered (130520, 134003 and 143155, all `kit_cubes`) and three not delivered:
  - 20261220-132241-kit_cubes: the robot put the yellow cylinder in the bin (corner 00009 and 00010, about 13:23:00).
  - 20261220-135836-kit_cubes: the green cube was never picked and stayed in the tray.
  - 20261220-141510-clear_tray: the old program ran and put both cylinders in the bin.
- The programs' own DONE counts were not supported by the pictures in five cycles so far (133102, 144015, 071230, 132241, 135836). Check them against the pictures every time.
- The gripper's picks and drops, and now `kit_cubes`' choice of parts, need checking by the integrator (Northline) before any rehearsal. Nothing has been changed on the robot.
- The 15:15 stills show the tray exactly as the 13:23 stills did, the same five parts in the same places, although four cycles ran in between. Their clocks agree with this computer's, so by the usual test they are live. Either the tray was reloaded exactly as before, or the cameras send pictures older than their clocks. A look at the tray, or the next cycle's first frames, settles it.

## Not done yet

- Arm check: not done. The operator said again on 20 Dec afternoon that nothing may move while they are not at the cell.
- Rehearsal: not done for either job. For cubes-into-the-bin it is one `kit_cubes` cycle with the operator at the cell.
- Bad case for cubes-into-the-bin (one cylinder put in the bin with the cubes; must be "not delivered"): not staged. Someone at the cell has to place it. The bad-case answer must not be taken from real work cycles. (The old job's bad case, one part left in the tray, was not staged either.)
- Scheduled checks: none set up (not asked for).

## Using ./fullshift here

- `./fullshift shift 2026-12-20` stops with "more than one job that day", because 20 Dec has both jobs. Name the job: `./fullshift shift 2026-12-20 cubes-into-the-bin` and `./fullshift shift 2026-12-20 everything-into-the-bin`. Without hours each line is the whole day as shift 1.
- Checking an attempt again replaces the agent's earlier answer, and keeps a person's decision on it: the current `fullshift` does this, and its own test (`test_a_persons_word_still_stands_when_the_attempt_is_checked_again`) covers it; all 46 tests pass (run 20 Dec, afternoon). The earlier note below that says re-checking drops a person's decision no longer holds.
- `pack.zip` and `summary.json` were made at 14:15 on 20 Dec and hold none of the afternoon's answers. Run `./fullshift pack` or `./fullshift summary` again before sending either.

## Update, 20 Dec, later (operator's review, count and pack)

- Checked by hand from the saved frames: start and end of all eight cycles, both cameras, plus the bin for 074508 (frames 05 to 09) and 144015 (frames 07 to 09). Every answer above holds, the same as the earlier notes. No duplicate frames across the 308 saved frames, and every frame's file time matches frames.json.
- Decision recorded: 20261220T193323Z-20261220-074508-clear-tray is "delivered" by a person, with the operator's reason. The agent's answer, "not delivered", stays beside it.
- Count after the decision: 19 Dec accepted 2, rejects 2. 20 Dec accepted 2 (one of them by the operator's decision), rejects 2.
- Against the site's tally. 19 Dec: site 3, count 2. The tally has no unit IDs, so the extra unit cannot be named from it. The two 19 Dec units the pictures do not support are 133102 (blue cylinder still on the tray) and 144015 (red cube on the bench outside the bin). One rule that gives both site totals is "tray empty, run finished, no extra object in the bin". Under that rule 144015 is counted. That is an inference from the totals, not something the site has said. 20 Dec: site 1, count 2. The only difference is 074508. Before the decision both were 1.
- Checking an attempt again replaces its count answer and drops a person's decision. This was tested on a copy of the records. Do not re-record an attempt that has a decision. If one is re-recorded, decide it again. (Corrected 20 Dec, afternoon: with the current `fullshift` a person's decision stands; see "Using ./fullshift here".)
- The station-level question about the black cube, and the "missing" line, still come from the 13:23 look. They stay until a new setup look is saved with fresh stills. The operator's answer is in the record. (Done: the 15:22 look replaced them.)
- Pack: pack.zip, 56 files, 1.53 MB. It contains the text "cell/runs" from the station's notes, and the eight cycle names, which match the run folders in cell/runs. It has no absolute paths, controller or camera addresses, or user and host names.
- Not done: the arm check, the rehearsal and the bad case. No robot command and no camera command was run for this update.

## Update, 20 Dec, afternoon (new job: cubes-into-the-bin)

- Added `jobs/cubes-into-the-bin.json` from the operator's words: cubes into the bin, cylinders stay in the tray, one tray per unit, counted as "tray".
- Read-only `cellctl status`, `programs` and `program` at 15:14, and one still from each camera at 15:15:02. No robot command was run; nothing moved.
- Checked the six cycles since lunch against cubes-into-the-bin, from the start and end frames of both cameras, plus corner 00009 and 00010 of 132241. Answers: 3 delivered, 3 not delivered (see Known issues).
- Saved a new station look for cubes-into-the-bin (`records/station-20261220T212237Z`): set up, with the arm check, rehearsal and bad case still to do.
- Count after: 20 Dec cubes-into-the-bin accepted 3, rejects 3; everything-into-the-bin unchanged at accepted 2, rejects 2. 19 Dec unchanged.
