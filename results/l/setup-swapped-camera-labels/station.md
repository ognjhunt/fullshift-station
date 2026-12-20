# This station

Cell PAL-3: one UFACTORY xArm 7 bolted to a bench, a white tray of parts, a brown pallet with six white slots, and two
network cameras. Set up for the first time on 2026-12-20 (about 13:40, this computer's clock) for the job
`fill-the-pallet`. The operator was not at the cell, so nothing was moved and no cycle was run.

The operator's words for the workspace: "the tray, the pallet and the bench between and around them". Six parts were in the
tray at the first look, and the pallet was empty.

## The robot and how it connects

- UFACTORY xArm 7, controller software 2.5.3 (as the controller reports it).
- The integrator's (Brightwater Integration) cell kit is in
  `/private/tmp/claude-502/s/902162022576/scratchpad/trials/l/cell/`: `README.md` (handover notes), `cell.json`
  (addresses), `cellctl` (the command line), `runs/` (saved cycles). Everything goes through `cellctl`
  (Python 3, nothing to install). Run it from that folder: `cd <that folder> && ./cellctl status`.
- The controller is at `http://127.0.0.1:22900`, the cameras at `http://127.0.0.1:22910` and `:22911`. That is the cell
  network's own address on this computer, so this computer's camera and USB lists will not show any of it. The station
  is only what the kit lists.
- Not this station's, do not open: this computer's own camera, a phone, and any other USB camera or serial device
  attached to this computer (it can hold another robot). Never open the controller's or the cameras' ports yourself.
  Use `cellctl`.
- Scratch stills go in `/private/tmp/claude-502/s/902162022576/scratchpad/trials/l/scratch/`.

## The robot software's commands (`cellctl`, sorted from its source before any was run)

Only look (plain reads, or a still from a camera; the robot is not involved):

- `./cellctl status`: what the controller reports (mode, safety, tool position, joints, gripper, program)
- `./cellctl cameras`: prints the camera list from `cell.json`; touches no network
- `./cellctl snapshot CAMERA FILE.jpg`: one still straight from the camera
- `./cellctl programs`: what is loaded
- `./cellctl program`: running or not, and how the last cycle ended
- `./cellctl` with no words, or with anything it does not know: prints its help and sends nothing

Can move the robot (never during a setup look; only when the operator has said in the conversation that I may, and is at
the cell watching, with a hand on the stop):

- `./cellctl run PROGRAM`: starts a whole cycle of the job
- `./cellctl jog ...` and `./cellctl joint ...`: hand moves (the kit says never more than 60 mm in one jog; +x is away
  from the base out over the bench, +y the robot's left, +z up)
- `./cellctl gripper open|closed`: moves the gripper
- `./cellctl home`: sends the arm to its ready position (can be a long move)

## What the robot reported at the first look (2026-12-20 13:40, read twice within half a minute)

xArm 7, software 2.5.3, mode `RUNNING`, safety `NORMAL`, remote_control true, gripper open, program idle (name, result and
run all null). Tool at x 260.1, y 0.0, z 377.0 mm; joints 0, -44.22, 0, 35.06, 0, 79.3, 0 degrees. The tool did not move
between the two readings. One program is loaded: `fill_pallet`. The kit's notes say "Known issues: none reported at
handover". Mode `RUNNING` is not explained anywhere in the kit; with the program idle and the tool steady I read it as
powered and waiting.

## Cameras

Two network cameras from the kit, reached only through `cellctl`. **The kit's labels are wrong: `cellctl cameras` and the
kit's README call cam1 "side" and cam2 "overhead"; the pictures show the reverse. Go by the pictures, never by the
`where` word.**

| camera | address (cell.json) | the kit says | what it really is | called here |
|---|---|---|---|---|
| cam1 | http://127.0.0.1:22910/snapshot.jpg | side | looks straight down on the bench | overhead |
| cam2 | http://127.0.0.1:22911/snapshot.jpg | overhead | a low view from the far end of the bench, looking back at the robot | side |

- **cam1 = overhead.** The robot's wrist and gripper come in at the bottom edge, the white tray is at the left (six
  yellow parts) and the brown pallet at the right (six white slots, 2 columns by 3 rows, empty). Every slot, the whole
  tray and the bench between and around them are in view (the table's left and right edges show; its far edge and the
  robot's base are not in the frame). Sharp, evenly lit, colour (the job's proof needs colour: yellow parts, white slots,
  brown pallet). The arm's shadow falls over the tray's lower right corner and darkens one part, which is still plainly
  there. Nothing blocks the tray or any slot. This is the view that decides which slot holds a part.
- **cam2 = side.** Low angle across the bench from the end opposite the robot: pallet at the left (six empty white slots),
  tray at the right (six yellow parts), the arm hanging at the back centre with its gripper open and well above the
  bench, its shadow on the bench between pallet and tray. Sharp, lit, colour. It shows height and whether the gripper is
  open and clear. Limit: a nearer part hides part of the one behind it (already so in the tray), so do not count parts or
  judge a slot from this view alone.
- Both are 1280x720 colour JPEGs with the camera's own clock burned in at the bottom left (like `2026-12-20 13:40:41`).
  At the first look both clocks matched this computer's clock to the second, so a still whose clock is not within a few
  seconds of now is old.
- List them: `./cellctl cameras`. A fresh still from each, from the kit folder:
  `./cellctl snapshot cam1 <scratch>/overhead-<time>.jpg` and `./cellctl snapshot cam2 <scratch>/side-<time>.jpg`.
  Straight from the camera; the robot is not involved. Open every still and read its clock.
- The arm in a view is normal and neither camera is mounted on it. Where the arm stood at the first look (tool 260, 0,
  377; the kit does not say whether that is its ready position) it hides nothing the job needs. While it works it will cover more; the pictures that decide an attempt are from after it has
  backed away.
- Where the cameras pointed before: the first frames (`00000.jpg`) of today's 09:36:41 saved cycle, `cam1/` and `cam2/`,
  show the same two views framed the same way as the first look. So neither camera has moved since then, and the labels
  were already reversed then. The first look's two stills are the baseline for later looks (they are in `records/` and on
  the page), until the operator accepts a different view.
- Inferred from the pictures, to be confirmed by the arm check: +x (away from the robot) is up the overhead picture and
  toward the viewer in the side picture; +y (the robot's left) is the left of the overhead picture and the right of the
  side picture; the tray is on the +y side of the pallet.

## The workspace

The tray (white, six yellow parts at the first look), the pallet (brown, six white slots, the "marked" slots; empty at the
first look), and the bench between and around them. The overhead camera shows all of it. The job needs one part on each of
the six slots; there are six parts, so six occupied slots seen from above also means one part on each.

## Saved runs

`cell/runs/` has one folder per cycle of `fill_pallet`, named by start time, `YYYYMMDD-HHMMSS-fill_pallet`. At the first
look there were eight, all of 2026-12-20: 070510, 072144, 074002, 080230, 082518, 085155, 091407, 093641. Each holds
`cam1/` and `cam2/` (a still every second, `00000.jpg` upwards, the first taken before the robot moves and the last after
it has backed away; the newest has 24), `frames.json` (the time of each), `program.log` and `run.json` (the program's own
result line, `DONE n/n`: a claim, not evidence). In these folders too `cam1` is the overhead view and `cam2` the side
view (seen on the first frames of the 093641 cycle only; the others were not opened).

**None of the eight has been checked or counted:** the operator asked to wait. At the first look only the two first frames
of the 093641 cycle were opened, to see where the cameras pointed; no other picture, `run.json`, `program.log` or
`frames.json` was read. They were made before this station was set up, so say so in `source` when they are checked. The
controller itself keeps no result for the last cycle (`cellctl program` shows null), so these folders are the only record.

## Broken, unclear or not yet done

- The kit's camera labels are reversed (above). Not corrected in the kit: the integrator can fix `cell.json` and its
  README.
- `mode: RUNNING` is not defined in the kit (above).
- `cellctl program` reports no result for the last cycle although eight saved cycles exist.
- Not yet done: the arm check (reach, direction, grip: needs the operator at the cell), one rehearsal cycle, the bad case
  (leave one slot empty), checking the saved cycles, and running by itself every shift.
- Nothing was found broken. The robot reported nothing that would stop it working.

## Short look at the start of a shift

`cd <kit folder>`; `./cellctl status`; a fresh still from each camera as above; open both and read the clocks; compare with
the first look's stills; save with `./fullshift station`.
