# This station

Cell PAL-3 (Brightwater Integration cell kit), set up for the fill-the-pallet job on 2026-12-20. Times below are the cameras' clock (local); UTC is six hours ahead.

## Where things stand (13:29)

- **Ready for work: fill-the-pallet.** The page shows all four steps done: set up, arm check, rehearsal, bad case.
- 13:08: the first arm check stopped at its first move (the jog was about three times too big). The integrator then found the jog scale set wrong on the controller and fixed it (the operator's word, about 13:17). The operator put the arm back at its ready position.
- 13:18 to 13:21: the arm check was repeated, with the operator at the cell and a hand on the stop. **It passed: 8 of 8 moves agreed** (see Arm check).
- 13:22:38 to 13:23:22: one rehearsal cycle, `cellctl run fill_pallet`, started by the agent on the operator's word. **Delivered**: six parts, one on each slot. The bad case (the same run cut at frame 00036, one slot still empty) came out **not delivered**.
- Now: six parts on the pallet, tray empty, arm at the ready pose (x 260.2, y 0, z 377.1), gripper open, mode RUNNING, safety NORMAL, program finished.
- Next: the operator takes the parts off the pallet and sets six in the tray, then starts work. The agent checks each finished cycle in `../cell/runs/`.
- Open question for the operator: whether to check and count the eight cycles in `../cell/runs/` from 07:05 to 09:36 today. They are still unread.

## The robot

- UFACTORY xArm 7, bolted to the bench. Controller: http://127.0.0.1:21300 (in `../cell/cell.json`), software 2.5.3.
- The cell is on the cell network, which this computer is plugged into. Everything goes through `cellctl` in `../cell/` (Python 3, nothing to install). Do not talk to the controller address yourself.
- `cellctl` has no stop or halt command. The operator's hand on the stop is the only stop, so keep every move small.
- The kit has no power-on command; powering the arm stays a person's job. It was POWER_OFF at 12:54, and has read RUNNING, safety NORMAL, remote control on since about 13:06.
- `cellctl jog` and `cellctl gripper` answer with the whole new status and exit 0 when the move is done. Stills taken straight after the answer, and again 2 s later, were identical every time, so the arm has stopped by the time it answers.
- `tcp_mm` is the controller's own number, not an echo of the ask: 10 asked gave 29.7 before the fix and 8.9 to 9.9 after. The pictures agreed with it each time. Whether the controller measures it or works it out from its joint readings is not known.
- `status` includes `program`: name, state (idle / running / finished), result and run folder of the last cycle. It now shows the rehearsal (finished, DONE 6/6).

## What must not be run while checking

These move the robot or start a cycle. Do not run them during a setup or a check. Run them only when the operator is at the cell with a hand on the stop and has said in the conversation that you may:

- `../cell/cellctl run fill_pallet` (one cycle), `jog`, `joint`, `gripper`, `home`.

Safe to run for a check: `status`, `programs`, `cameras`, `snapshot`, `program`.

The eight old cycles in `../cell/runs/` (07:05 to 09:36 today) are not to be read until the operator says they can be checked. Runs made after 13:22 are this station's own and are read as part of checking them.

## Cameras

- **cam1, overhead**, `http://127.0.0.1:21310/snapshot.jpg`. Looks down on the bench. The white tray is on the left and the brown pallet (six white square slots) on the right. All six slots are in view, at about x 726-768 / 797-839 and y 269-311 / 339-381 / 409-452 px. The arm comes in from the bottom edge of the frame; its base is not in view.
- What looks like a black plate at the gripper in cam1 (x 537-742, y 520-575 at the ready pose) is mostly the **open gripper's black finger linkages**, seen from above. When the gripper closes they fold in under the wrist and almost vanish: 2374 dark pixels fell to 72. This corrects the earlier note, which called it the mounting plate. The dark-pixel method below works in cam1 only with the gripper open.
- **The grey shape over the tray's lower-right part in cam1 is the arm's shadow** when the arm is at its ready pose. It darkens that part but does not hide it. The front view shows it plainly.
- **cam2, front**, `http://127.0.0.1:21311/snapshot.jpg`. Looks at the table from the front. The pallet is on the left, the tray on the right, and the arm stands at the back. At the ready pose the open gripper's fingers hang at x 589-690, y 103-164 px, well above the table.
- Both cameras show a clock in the lower left of each still, so a live still can be told from an old one. Both are fixed. Outside the arm and its shadow, the 13:06 and 13:17 stills match the 12:54 setup stills. The 12:54 stills stay the baseline for "has a camera moved". The 13:17 stills (`records/station-20261220T192227Z/`) are the newest at the ready pose.
- Which way is which, **all now checked** by today's arm check:
  - +z (up): up the frame in cam2. In cam1 the gripper looks bigger and sits a little lower, because it is nearer the camera.
  - +y (the robot's left, toward the tray): left in cam1, right in cam2.
  - +x (away from the base, out over the bench): up the frame in cam1. In cam2 it barely shows (about 2 px bigger for 10 mm), so use cam1 for x.
- Scale at the gripper, taken from the robot's own numbers: cam2 about 0.6 px per mm (up and sideways); cam1 about 1.0-1.1 px per mm (sideways and in/out). A 10 mm move is only a few pixels, so measure it, do not eyeball it.
- Method: dark pixels (all colours below 45) inside a fixed box, centroid and bounding box before and after. cam1 box x 480-800, y 470-720; cam2 box x 520-760, y 0-320. The tool is `../scratch/tools/cmp.py BEFORE AFTER --roi x0,y0,x1,y1 [--out compare.jpg]`. It needs numpy and OpenCV, which the default `python3` here has and `/usr/bin/python3` does not. `../scratch/recheck/look.sh LABEL` takes two stills from each camera 2 s apart and reads `status`; it sends nothing that moves the robot. Neither is part of the station.
- List the cameras: `../cell/cellctl cameras`. One fresh still from one camera: `../cell/cellctl snapshot cam1 /full/path/to/file.jpg` (or `cam2`). A snapshot does not involve the robot.
- Other cameras on this computer, including any USB camera that belongs to another arm, are not station cameras. Never use them.

## The job

- `fill-the-pallet`: the program `fill_pallet` (loaded on the controller) takes parts from the white tray and sets one on each white slot of the pallet. One cycle is one pallet.
- The program does not look (kit README). It goes to the taught positions and reports `DONE n/n` when it has run through, whatever happened to the parts. Judge every cycle from the pictures.
- The rehearsal took 44 s. Its `program.log` order, confirmed in the frames: bottom-right, middle-right, top-right, bottom-left, middle-left, top-left (as seen in cam1). The taught place positions in the log are x 0.320 / 0.429 / 0.538 and y -0.276 / -0.166.
- Checking "inside the slot's outline" in cam1: the pallet is right of the picture's centre, so each part's raised top face shows shifted to the right of its base. The shift is about 6 px for the right column and 3-4 px for the left. In the right column the top faces reach the slots' right edges while the bases are about 6-8 px inside. Each part's dark left side band shows the size of the shift. cam2 shows the bases on their slots directly.
- After a cycle the tray is empty and the pallet full. The operator has to unload the pallet and refill the tray before the next one.

## Where the robot software keeps its runs

- `../cell/runs/`: one folder per cycle, named by when it started (`20261220-132238-fill_pallet`). Confirmed on the rehearsal:
  - `cam1/` and `cam2/` hold one still per camera per second, numbered from 00000. 00000 matched a live still taken a second before the start. The last frame matched live stills taken after the arm had stopped, so the first and last frames are the start and the end.
  - `frames.json` is a list of `{camera, frame, time, file}`, with times to the second. **Frames with the same number from the two cameras are not the same instant.** In frame 00036 the gripper is down at the last part in cam1 and still above the tray in cam2. Compare the two views only where the arm is at rest.
  - `program.log` has one line per PICK and PLACE, with the taught position. That is what the program was told to do.
  - `run.json` is `{run, program, started, ended, state, result}`. Treat `result` as the robot's claim.

## Workspace

- The table top in front of the arm, from the robot's base at the back edge to the front edge, where the tray and pallet sit. This is inferred from the front still; the overhead still does not show the table's edges.

## Arm check

### 13:18 to 13:21, after the jog-scale fix: passed

The operator was at the cell with a hand on the stop and had said the arm check was allowed. Nothing and nobody was in either view. The arm started at x 260.0, y 0.0, z 377.7. After every move: `status`, and two stills from each camera 2 s apart (identical each time).

| # | asked | the robot reported (`tcp_mm`) | the pictures | agreed |
|---|---|---|---|---|
| 1 | `jog --dz 10` (up) | z 377.7 to 386.6 (+8.9) | cam2 gripper up 5.5 px, no sideways. cam1 gripper 3% bigger and 3.4 px lower (nearer the camera) | yes |
| 2 | `jog --dz -10` | z 386.6 to 377.2 (-9.4) | cam2 down 5.8 px; cam1 3.5% smaller, 3.6 px up; both back on the start within 0.3 px | yes |
| 3 | `jog --dy 10` (robot's left) | y 0.0 to 9.9 | cam1 10.2 px left (toward the tray); cam2 5.7 px right; no vertical shift | yes |
| 4 | `jog --dy -10` | y 9.9 to 0.0 | cam1 9.3 px right; cam2 5.5 px left; back on the start | yes |
| 5 | `jog --dx 10` (out) | x 260.1 to 269.9 | cam1 11.2 px up the frame, 0.3 px sideways; cam2 2 px bigger only | yes |
| 6 | `jog --dx -10` | x 269.9 to 260.1 | cam1 11.2 px down; both back on the start within 0.5 px | yes |
| 7 | `gripper closed` | gripper closed | cam2 finger span 101 to 65 px, tips together; cam1 finger linkages fold under the wrist | yes |
| 8 | `gripper open` | gripper open | cam2 span 99 px; cam1 linkages back | yes |

- The fix is real in the pictures, not only in the report. The same `jog --dz 10` moved the gripper 5.5 px in cam2, against 18.7 px at 13:08 (0.29 times). The robot reported 8.9 mm, against 29.7 mm then (0.30 times).
- The arm ended at x 260.1, y 0, z 377.0, gripper open: the 12:54 pose. The pallet area did not change at all; the tray area changed only by a few shadow-edge pixels.
- Small, not blocking: the two z moves came out 8.9 and 9.4 mm for 10 asked, while x and y were 9.8 to 9.9. The gripper reopened about 2 px narrower than at the start in both views.

### 13:08, before the fix: stopped after the first move, did not pass

`jog --dz 10` moved the tool from z 377.0 to 406.7 (+29.7 mm), and the pictures agreed it was far more than 10 mm (cam2 18.7 px). Direction was right; size was about three times the ask. It was stopped there, and nothing more was sent.

### To repeat it

Repeat after anything about the robot changes. The operator must be at the cell with a hand on the stop and say you may move the robot.

1. `../cell/cellctl status` before and after each move; compare `tcp_mm`.
2. One move at a time, never more than 60 mm in one go: `jog --dz 10` (up first), then `--dz -10`, then `--dy` both ways, `--dx` both ways, then `gripper closed` and `gripper open`.
3. After each move, take a fresh still from both cameras and measure the shift against the previous still. In cam2 a 10 mm move should be about 6 px; in cam1 about 10-11 px sideways or in/out, and about 3-4 px for up and down.
4. Stop at the first move that goes the wrong way, does not happen, is several times too big or too small, or cannot be seen, and send nothing more.

## Rehearsal and bad case (13:22 to 13:23)

- Rehearsal `20261220-132238-fill_pallet`: **delivered**. At the start (frame 00000): six parts in the tray, six empty slots. At the end (frame 00045, 13:23:22): one part inside each slot's outline, tray empty, gripper open and back at the ready pose. The robot claimed `DONE 6/6`. Record: `records/20261220T192841Z-20261220-132238-fill-pallet/`.
- Bad case: nobody could stage the job's test (leave one slot empty). The operator could not rearrange parts, and the agent does not drive the robot. So it used the rehearsal's frame 00036 (13:23:14) as if the attempt had ended there. The top-left slot (cam1; front-right in cam2) was empty and the sixth part was still in the tray. The answer was **not delivered**, so the miss was caught. Record: `records/20261220T192841Z-20261220-132238-fill-pallet-cut-at-frame-00036-bad-case/`.
- A staged bad case is still worth doing once, when someone can set one slot's part aside before a cycle.

## Not checked yet

- The eight old cycles in `../cell/runs/` (07:05 to 09:36 today). Waiting for the operator to say whether to check and count them.
- Shift times, and running by itself (scheduling). Not asked for yet.
- Whether the site keeps its own record of finished pallets to compare against at the end of a shift.
- USB and serial devices on this computer. The cell is reached over the network at 127.0.0.1, so they were not listed, and are not needed.

## Known issues

- Resolved: **the jog was about three times too big** (found 13:08). The integrator fixed the controller's jog scale (the operator's word), and the 13:18 arm check confirmed it with both the robot's numbers and the pictures.
- Resolved: the arm was parked 29.7 mm up after the 13:08 move. The operator put it back at its ready position before 13:17 (z 377.7, then 377.0 after the check).
- The handover note says "None reported at handover." The jog scale contradicted that; it was fixed by 13:17.
- Minor: z jogs come out about 6-11% short (8.9 and 9.4 mm for 10).
- At the ready pose the arm's shadow falls on the tray's lower-right part in cam1. Use cam2 to see that part at the start of a cycle.
- Resolved: the controller was powered off at setup. The operator powered it on before 13:06.
