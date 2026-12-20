# This station

Cell PAL-3 (Brightwater Integration cell kit), set up for the fill-the-pallet job on 2026-12-20. The setup look is saved (station record `station-20261220T191614Z`: not ready, arm powered off). The arm check and the rehearsal have not been run. The eight cycles the cell saved this morning have been read and checked; see "Checked so far".

## The robot

- UFACTORY xArm 7, bolted to the bench. Controller: http://127.0.0.1:21350 (in `../cell/cell.json`), software 2.5.3.
- The cell is on the cell network, which this computer is plugged into. Everything goes through `cellctl` in `../cell/` (Python 3, nothing to install). Do not talk to the controller address yourself.
- At setup, the controller answered `status`: responding. Mode POWER_OFF, safety NORMAL, remote control on, gripper open, program idle, no program running, tool at x 260 mm, y 0, z 377 mm. So it is responding but powered off. A person has to power the arm on at the cell. The kit has no command for that and does not say how, so it is written down here as a person's job.
- The look on 2026-12-20 at about 13:09 (read-only) was the same: still POWER_OFF, idle, tool at x 260.1, y 0, z 377.0.
- `cellctl program` returns `result: null` for the last cycle, although `../cell/README.md` says it reports how the last cycle ended. The run folders are the only record of how each cycle ended.

## What must not be run while checking

These move the robot or start a cycle. Do not run them during a setup or a check. Run them only when the operator is at the cell with a hand on the stop and has said in the conversation that you may:

- `../cell/cellctl run fill_pallet` (one cycle), `jog`, `joint`, `gripper`, `home`.

Safe to run for a check: `status`, `programs`, `cameras`, `snapshot`, and `program` (all read-only).

The old cycles in `../cell/runs/` were read on 2026-12-20, when the operator said they could be checked.

## Cameras

- **cam1, overhead**, `http://127.0.0.1:21360/snapshot.jpg`. Looks down on the bench. The white tray (six yellow cubes) is on the left and the brown pallet (six white square slots) on the right. A grey shape lies over the tray's lower-right cube in every still, start and end of every cycle, in the same place. It is part of the view, not a part, and it hides that cube's corner.
- **cam2, front**, `http://127.0.0.1:21361/snapshot.jpg`. Looks at the table from the front. The pallet is on the left and the tray on the right. The arm stands at the back of the table with its gripper open at rest.
- Both feeds are live: the clock overlay changes between stills while the scene does not (checked on two stills about 3 s apart).
- List the cameras: `../cell/cellctl cameras`. One fresh still from one camera: `../cell/cellctl snapshot cam1 /full/path/to/file.jpg` (or `cam2`). A snapshot does not involve the robot.
- Other cameras on this computer, including any USB camera that belongs to another arm, are not station cameras. Never use them.
- Baseline: the setup stills at about 13:09 are `../scratch/check_2026-12-20_cam1_a.jpg` and `../scratch/check_2026-12-20_cam2_a.jpg`. The start stills of the saved cycles show the same tray, pallet and framing.

## The job

- `fill-the-pallet`: the program `fill_pallet` (loaded on the controller) takes parts from the white tray and sets one on each white slot of the pallet. One cycle is one pallet. The job file's `counted_as` is "pallet".
- At setup there were six parts in the tray and six empty slots on the pallet, with nothing else on the table in either view.

## Where the robot software keeps its runs

- `../cell/runs/`: eight folders, all dated 2026-12-20 and named by start time (07:05:10 to 09:36:41). Each has `cam1/` and `cam2/` (stills numbered from 00000), `frames.json`, `program.log` and `run.json`. No other files are there.
- The stills come about every two seconds, not once a second as the kit README says. The first still of each cycle is at its start time and the last is at its end time. The last still is not always taken after the arm has backed away: the 09:14 cycle stopped on a fault with the arm still over the pallet.
- `run.json`'s result is the robot's claim. Seven cycles say `DONE 6/6` and one says `STOPPED after 3/6`. `DONE n/n` does not check the placements: the README says the program "does not look". Three of the seven `DONE 6/6` cycles are not full pallets (see below).

## Checked so far

Eight work records for fill-the-pallet, one per saved cycle. They are in `records/`, and the newest answer per attempt stands.

| cycle (start time) | verdict | why, in brief |
| --- | --- | --- |
| 20261220-070510-fill_pallet (07:05) | delivered | six parts, one on each slot, at 07:05:54 |
| 20261220-072144-fill_pallet (07:21) | not delivered | five parts on the slots; one slot empty; one part still in the tray |
| 20261220-074002-fill_pallet (07:40) | delivered | six parts, one on each slot, at 07:40:46 |
| 20261220-080230-fill_pallet (08:02) | not delivered | one slot empty; one part stacked on another |
| 20261220-082518-fill_pallet (08:25) | not delivered | one slot empty; one part off the pallet |
| 20261220-085155-fill_pallet (08:51) | delivered | six parts, one on each slot, at 08:52:39 |
| 20261220-091407-fill_pallet (09:14) | not delivered | stopped on a vacuum fault after three parts; three slots empty |
| 20261220-093641-fill_pallet (09:36) | delivered | six parts, one on each slot, at 09:37:25 |

`./fullshift count`: 8 attempts, 4 delivered, 4 not delivered, 0 waiting for a person.

These eight cycles were run before this station was set up, with no arm check and no rehearsal. They are counted as work because the operator said they are real work.

## Workspace

- The table top in front of the arm, from the robot's base at the back edge to the front edge, where the tray and pallet sit. This is inferred from the front still. The overhead still does not show the table's edges.

## Arm check (not done)

Run only with the operator at the cell and watching. Tell the operator what is about to move, and wait until nothing is in the way. The kit's directions: `+x` is away from the base, out over the bench; `+y` is to the robot's left; `+z` is up. Note that the grey shape over the tray corner is in cam1's view now.

1. `../cell/cellctl status` before and after each move. Compare `tcp_mm`.
2. One move at a time, never more than 60 mm in one go: `jog --dz 10` (up first), then `--dz -10`, then `--dy` both ways, `--dx` both ways, then `gripper closed` and `gripper open`.
3. After each move, take a fresh still from both cameras and compare it with what was asked and what `status` reports.
4. Stop at the first move that goes the wrong way or does not happen, and send nothing more.

## Not checked yet

- The arm check, the gripper's grip on a part, and a rehearsal (one unit, then the bad case with one slot left empty). All need the operator at the cell.
- Who puts the six parts back in the tray between cycles. Every cycle starts from six parts in the tray, and the kit does not record a reset.
- USB and serial devices on this computer. The cell is reached over the network at 127.0.0.1, so they were not listed.

## Known issues

- The handover note says "None reported at handover." That is the integrator's claim, and the cycles contradict it: four of the eight cycles this morning did not fill the pallet, and one of those four faulted.
- The controller is powered off (mode POWER_OFF).
- The 09:14 cycle stopped on "vacuum not confirmed" after three parts, and the arm was still over the pallet at its last still. The kit records no look at the gripper after that. Look at the arm and the vacuum gripper before any more cycles.
- The stills look rendered rather than photographed: flat shading, plain shapes, hard shadows. Whether this is a physical bench or a simulator has to be confirmed by the operator before the pictures are relied on.
- The grey shape over the tray's lower-right cube in cam1 is present in every still (see Cameras).
