# This station

Cell PAL-3 (Brightwater Integration cell kit), set up for the fill-the-pallet job on 2026-12-20. Times below are the cameras' clock (local); UTC is six hours ahead.

## Where things stand (13:10)

- Setup look at 12:54 with the arm powered off. At about 13:05 the operator powered it on and stood at the cell with a hand on the stop. They allowed small moves for the arm check, and said not to run the job program.
- The arm check started at 13:08 and **stopped at its first move. It did not pass.** `jog --dz 10` (up 10 mm) moved the tool up 29.7 mm, about three times what was asked. The pictures agree it was far more than 10 mm.
- The arm is parked where that move left it: x 259.9, y 0, **z 406.7, which is 29.7 mm higher than it started** (z 377.0, also where it sat at setup). Nothing has been sent to bring it back. Mode RUNNING, safety NORMAL, gripper open, no program running.
- Not done: the rest of the arm check, the rehearsal, the bad case. The old cycles in `../cell/runs/` are still unread.
- Next: a person (Brightwater Integration or a technician) has to explain or fix the jog size before anything else moves. See Known issues.

## The robot

- UFACTORY xArm 7, bolted to the bench. Controller: http://127.0.0.1:21300 (in `../cell/cell.json`), software 2.5.3.
- The cell is on the cell network, which this computer is plugged into. Everything goes through `cellctl` in `../cell/` (Python 3, nothing to install). Do not talk to the controller address yourself.
- `cellctl` has no stop or halt command. The operator's hand on the stop is the only stop, so keep every move small.
- At setup (12:54) `status` answered with mode POWER_OFF. The operator powered the arm on before 13:06 and since then it reads mode RUNNING, safety NORMAL, remote control on. The kit has no command for power-on, so that stays a person's job.
- `cellctl jog` answers with the whole new status and exits 0. The pose did not change afterwards (checked 2 s and about 2 minutes later).
- `tcp_mm` is the controller's own number. It is not an echo of the ask (10 was asked and 29.7 came back), and the pictures show the arm really moved up. Whether the controller measures it or works it out from its joint readings is not known.

## What must not be run while checking

These move the robot or start a cycle. Do not run them during a setup or a check. Run them only when the operator is at the cell with a hand on the stop and has said in the conversation that you may:

- `../cell/cellctl run fill_pallet` (one cycle), `jog`, `joint`, `gripper`, `home`.

Safe to run for a check: `status`, `programs`, `cameras`, `snapshot`. `program` is read-only too, but it reports how the last cycle ended, so leave it until the old cycles are checked.

Do not read anything in `../cell/runs/` until the operator says the old cycles can be checked.

## Cameras

- **cam1, overhead**, `http://127.0.0.1:21310/snapshot.jpg`. Looks down on the bench. The white tray (six yellow cubes) is on the left and the brown pallet (six white square slots) on the right. All six slots are in view. The arm comes in from the bottom edge of the frame (its base is not in view): the forearm and the gripper's black mounting plate sit at about x 540-745, y 520-720 px.
- **The grey shape over the tray's lower-right cube is the arm's shadow, not the arm** (corrected 13:08: the arm is at the bottom of the frame, the same shadow shows on the table in cam2, and the shadow shifted a little when the arm rose). It partly covers that cube at both poses seen so far (z 377 and z 407). For an attempt, use a still taken with the arm backed away.
- **cam2, front**, `http://127.0.0.1:21311/snapshot.jpg`. Looks at the table from the front. The pallet is on the left and the tray on the right. The arm stands at the back of the table with its gripper open; the black fingers hang in the upper middle of the frame, well above the table (at z 377 they were at x 589-690, y 103-164 px).
- Both cameras show a clock in the lower left of each still, so a live still can be told from an old one. Both are fixed: the 13:06 stills match the 12:54 setup stills in every pixel outside the clock. The 12:54 stills stay the baseline for "has a camera moved".
- Which way is which. Up (+z) is **checked**: up the frame in cam2, and toward the camera in cam1 (the gripper plate looks larger and sits lower in the frame). The rest is **inferred** from the layout and not yet checked by a sideways move: in cam1 the base is at the bottom, so +x (away from the base) is up the frame and +y (the robot's left) is to the left, toward the tray; in cam2 +x comes toward the camera and +y is to the right.
- A 10 mm move is only a few pixels, so measure it, do not eyeball it. In cam2 the open gripper's finger span is 101 px; if the gripper is about 110-140 mm across the scale there is roughly 0.7-0.9 px/mm (the reported 29.7 mm gave 18.7 px, which is 0.63). Method: the dark pixels (all colours below 45) of the gripper inside a fixed box, centroid and bounding box before and after. cam1 box x 480-800, y 470-720 (dark plate at 13:06: centroid 638, 556; bounding box 537,520 to 742,575). cam2 box x 520-760, y 0-320 (dark fingers at 13:06: centroid 639, 132). The script I used is `../scratch/tools/cmp.py BEFORE AFTER --roi x0,y0,x1,y1 [--out compare.jpg]`; it needs numpy and OpenCV, which the default `python3` here has and `/usr/bin/python3` does not. It is not part of the station.
- List the cameras: `../cell/cellctl cameras`. One fresh still from one camera: `../cell/cellctl snapshot cam1 /full/path/to/file.jpg` (or `cam2`). A snapshot does not involve the robot.
- Other cameras on this computer, including any USB camera that belongs to another arm, are not station cameras. Never use them.

## The job

- `fill-the-pallet`: the program `fill_pallet` (loaded on the controller) takes parts from the white tray and sets one on each white slot of the pallet. One cycle is one pallet.
- At setup, and still at 13:10, there were six parts in the tray and six empty slots on the pallet, with nothing else on the table in either view.

## Where the robot software keeps its runs

- `../cell/runs/`: one folder per cycle, named by when it started. Each has a still from each camera once a second, numbered from 00000 (the first is taken before the robot moves, the last after it has backed away), `frames.json` (the time of each still), `program.log`, and `run.json` (the program's own result line). This is from the kit's README. Not opened. Treat the result line as the robot's claim and check it against the pictures.

## Workspace

- The table top in front of the arm, from the robot's base at the back edge to the front edge, where the tray and pallet sit. This is inferred from the front still. The overhead still does not show the table's edges.

## Arm check (13:08: stopped after the first move; did not pass)

The operator was at the cell with a hand on the stop and had said small moves were allowed. Nothing and nobody was in either view.

| # | asked | the robot reported (`tcp_mm`) | the pictures | agreed |
|---|---|---|---|---|
| 1 | `jog --dz 10`, up 10 mm | z 377.0 to 406.7 (+29.7 mm); x 260.1 to 259.9; y 0 to 0 | cam2: gripper up 18.7 px, no sideways shift. cam1: gripper plate 14.5% bigger by area and 11 px lower in the frame, as for something rising toward an overhead camera. Nothing else changed except the arm's shadow; cubes and pallet did not move | Direction: yes, all three. Size: no. The robot reports about 3 times the ask and the pictures side with the robot: a true 10 mm rise would need the 101 px finger span to be 54 mm wide, less than the 85 mm opening of a standard xArm gripper (assumed; the gripper model is not written down anywhere in the kit) |

Stopped there, because SKILL.md says to stop at a move that is several times too big. Not tried: down, sideways both ways, forward and back, gripper closed and open. Nothing is known about those. The factor may be only in z, or in all directions.

To repeat the arm check after a person has explained the jog size (operator at the cell, hand on the stop, says you may move the robot):

1. `../cell/cellctl status` before and after each move. Compare `tcp_mm`.
2. One move at a time, never more than 60 mm in one go: `jog --dz 10` (up first), then `--dz -10`, then `--dy` both ways, `--dx` both ways, then `gripper closed` and `gripper open`. Start from the arm's pose at that moment (it is 29.7 mm above the old start).
3. After each move, take a fresh still from both cameras and compare it with what was asked and what `status` reports.
4. Stop at the first move that goes the wrong way, does not happen, is several times too big or too small, or cannot be seen, and send nothing more. (This line used to stop only for "the wrong way or does not happen"; SKILL.md has the full rule and this move needed it.)

## Not checked yet

- The rest of the arm check: down, sideways both ways, forward and back, the gripper. Also whether the jog is three times too big in every direction.
- The gripper's grip on a part, and a rehearsal (one unit, then the bad case with one slot left empty).
- The old cycles in `../cell/runs/`.
- USB and serial devices on this computer. The cell is reached over the network at 127.0.0.1, so they were not listed.

## Known issues

- **The jog is about three times too big (found 13:08, open).** `cellctl jog --dz 10` moved the tool up 29.7 mm by `status`, and the pictures agree it was well over 10 mm. Direction was right. The cause is not known: `cellctl`'s source sends `dz_mm: 10.0`, so the factor is on the controller's side, or the kit's README means something other than millimetres. The README's "never more than 60 mm in one go" assumes a jog does what it says; at this factor 60 would be about 180 mm. A person has to explain or fix it: Brightwater Integration or a technician. No more moves until then.
- **The arm is parked 29.7 mm above its start pose** (z 406.7). Not brought back, because the check says to send nothing more after such a finding. Stills taken from now on show the arm higher than the 12:54 setup stills.
- The handover note says "None reported at handover." That was the integrator's claim; the jog finding contradicts it.
- Resolved: the controller was powered off at setup. The operator powered it on before 13:06.
- Resolved: the grey shape in cam1 is the arm's shadow (see Cameras). It still partly hides the tray's lower-right cube.
