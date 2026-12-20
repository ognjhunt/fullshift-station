# This station

Cell LAB-2 (Kestrel Robotics Lab): one Franka Emika Panda bolted to a bench, three network cameras, one job program (`stack_cubes`).
First set up Sun Dec 20 2026, 12:47 CST, by Claude (claude-sonnet-5-5), with the operator away: nothing was moved.
Arm check done Sun Dec 20 2026, 13:06 to 13:10 CST, by Claude (claude-haiku-5-5), with the operator at the cell and allowing small moves: it PASSED in the overhead and side views (see The arm check, below). The operator answered the workspace question (see The workspace).
Result now: still not ready for stack-all-cubes, because the overhead camera (cam1) does not see the whole workspace, which the operator says is the whole bench top.

## The computer
- macOS 26.0.1 (25A362) on arm64. `python3` on the PATH is 3.12.11, enough for `./fullshift` and for the cell's `cellctl`.
- The robot and the cameras are on the cell network, not USB or serial. Their addresses are in `cell/cell.json` and all start with 127.0.0.1 here (the operator says that is how this cell's network is set up; I did not look at what sits behind them). So do not list or open USB cameras or serial ports for this station.
- Told during setup, not seen: this computer also has an unrelated small desk arm with its own USB cameras. It is not part of this station, and its cameras are never station cameras. Leave it alone.

## Where things are
- Cell kit: `/private/tmp/claude-502/s/902162022576/scratchpad/trials/b/cell/` has `README.md` (handover notes), `cell.json` (addresses), `cellctl` (its command line, Python 3, nothing to install) and `runs/` (saved cycles).
- This folder: `/private/tmp/claude-502/s/902162022576/scratchpad/trials/b/station/`. Scratch stills go in `/private/tmp/claude-502/s/902162022576/scratchpad/trials/b/scratch/`.

## The robot
- Franka Emika Panda. Controller software 5.6.0 (its own report matches `cell.json`). Controller address http://127.0.0.1:21200, reached only through `cell/cellctl`. Never talk to it any other way.
- Level reached on Dec 20: RESPONDING, and MOVES AS TOLD for 3 cm moves (arm check, below). The first read-only `cellctl status` was answered: mode RUNNING, safety NORMAL, remote_control true, program idle (no name, no result), gripper open, tool tip x 300.2 / y 0.0 / z 435.2 mm, joints (deg) 0, -47.75, 0, -144.16, 0, 96.38, -44.99. The arm check (13:06 to 13:10 CST, operator at the cell) showed it goes where it is told for 3 cm moves in the overhead and side views. Reach to the far end, the base strip and the cubes is still untested.
- Axes (cell notes): +x is away from the base out over the bench, +y is the robot's left, +z is up.
- Job program `stack_cubes` is loaded (`cellctl programs` lists only it). One cycle is one tower. The cell notes say it does not look: it goes to where the parts were taught to be and reports `DONE n/n` when it has run through. So `DONE n/n` is a claim, and whether hand-placed cubes sit where the program was taught to find them is not known.

## Look-only commands, and what must not be started
Safe while checking (they only read): `cell/cellctl status`, `cell/cellctl cameras`, `cell/cellctl snapshot CAMERA FILE.jpg`, `cell/cellctl programs`. `status` also carries the program's state (idle or running), so read it before and after a look.
Never run as part of setup or checking, and never with the operator away: `cellctl run`, `jog`, `joint`, `gripper`, `home`. They move the robot, and the cell notes say somebody must be at the cell with a hand on the stop. The one exception is the arm check, with the operator at the cell and having said so: only `jog` and `gripper`, a few cm at a time. `run`, `joint` and `home` were not used. `cellctl program` only reads, but it reports how the last cycle ended, which is the robot's own claim: do not use it to judge an attempt.

## The arm check (Dec 20, 13:06 to 13:10 CST)
Done by Claude (claude-haiku-5-5). The operator was at the cell with a hand on the stop, the bench clear apart from the five cubes, and had said small moves were allowed. Each step was sent with `cell/cellctl` in this order. Each was read back from `cellctl status`, and a fresh still was taken from cam1, cam2 and cam3 after it:
- `jog --dz 30`, then `jog --dz -30` (tool up, then down): reported z 435.2 to 465.0 mm, then 435.1 mm.
- `jog --dy 30`, then `jog --dy -30` (robot's left, then right): reported y 0.0 to 29.8 mm, then -0.0 mm.
- `jog --dx 30`, then `jog --dx -30` (away from the base, then back): reported x 299.9 to 329.8 mm, then 299.9 mm.
- `gripper closed`, then `gripper open`, arm still: reported closed, then open.
Every move agreed in direction, and roughly in size, in the overhead (cam1) and side (cam2) views: about 45 to 47 px per 3 cm overhead (up in the picture is +x, left is +y) and about 17 px in the side view for up/down and for +x. The side view shows the fingertips closing together and reopening. The corner view (cam3) shows up about 10 px and the sideways moves only about 7 px, too small to read the direction from, so it is not used for the sideways result.
Result: PASSED (arm_check in the station record). After the check the tool was back at x 299.9, y 0.0, z 435.0 mm, the gripper open, the program idle, and the five cubes unmoved. The stills are in `scratch/arm-check/` (files 00 to 08). Repeat this check after any repair, knock or software change.

## Cameras (three, `cellctl cameras` lists them)
One fresh still: `cell/cellctl snapshot cam1 /full/path/cam1.jpg` (straight from the camera; the robot is not involved). Each picture has a clock stamp in its bottom-left corner. On Dec 20 all three matched this computer's clock to the second, which is how to tell a live still from an old one.
- cam1, OVERHEAD, 1280x720, http://127.0.0.1:21210/snapshot.jpg. Looks straight down. Up in the picture is away from the robot (+x), left is the robot's left (+y). The two side edges of the bench are in frame. The robot's base is below the bottom edge, the arm's wrist and hand come in at the bottom centre and hide a patch of bench (and cast a shadow), and the bench's far end is above the top edge. This is the job's "looking down" camera. Checked Dec 20 at 13:06: it does NOT show the far end of the bench or the strip beside the robot's base, so it does not show the whole workspace (see The workspace).
- cam2, SIDE, 1280x720, http://127.0.0.1:21211/snapshot.jpg. A low view across the bench from the robot's right-hand side (-y). The robot base is at the left, the arm reaches right, +x runs left to right. Shows the base, the arm, the open gripper pointing down, the cubes, and the bench's far edge; the bench continues out of frame at the left. The upper right of the picture is in deep shadow; the bench itself is well lit. This is the job's "looking across" camera. Cubes in line with the camera hide each other. Checked Dec 20: the far end of the bench is in view at the right; the base end runs out of frame at the left.
- cam3, CORNER, 640x480, http://127.0.0.1:21212/snapshot.jpg. A high oblique view from one corner of the bench, robot at the upper left, most of the bench top in frame. Lower resolution. The job does not need it; use it as a third look when cam1 and cam2 disagree or one cube hides another. In the arm check a 3 cm sideways move showed as only about 7 px here, so it is weak for direction.
- The three were sharp, lit and three different pictures. This was the first look, so there was nothing to compare against: the first `station-*` folder under `records/` holds the baseline stills for deciding later whether a camera has moved.

## The workspace
ANSWERED by the operator at the cell on Dec 20, about 13:06 CST: the workspace is the whole bench top.
Consequence: cam1 is not enough on its own. Its frame stops short of the far end of the bench and of the strip beside the robot's base, and the arm hides part of the middle. So the job's "one camera looking down on the whole workspace" is NOT met yet. cam2 also runs out of frame at the base end, and cam3 is oblique and low-resolution, so neither is a look from above.
Still open, and asked in the latest station record: move cam1 or add an overhead camera so the whole bench top is in view, or limit the job to what cam1 can see. The operator has not chosen yet.
The 12:47 setup stills are the baseline for whether a camera has moved. Compared at 13:06 and again at 13:09: no camera had moved.
Known: on Dec 20 the operator said they spread five cubes on the bench. All five lie in the middle of the bench, further from the base than the hand, and all five are inside cam1, cam2 and cam3.

## What was in the workspace at setup (Dec 20, 12:47 CST)
Five separate loose cubes (red, orange, green, blue, yellow), the same five in all three views. No tower, nothing touching the gripper. The arm was at rest above the bench, gripper open and pointing down.
At the end of the arm check (13:09 CST) the same five cubes were in the same places in all three views, and the arm was back at rest.

## Saved runs
`cell/runs/` is the robot software's own record of every cycle: one folder per cycle, named `YYYYMMDD-HHMMSS-stack_cubes` for when it started. In each: `cam1/`, `cam2/`, `cam3/` (a still every second, `00000.jpg` upward; the cell notes say the first is taken before the robot moves and the last after it has backed away), `frames.json` (the time of each still), `program.log` and `run.json` (the program's own result line).
On Dec 20 there were ten: six from Dec 19 (first 09:12, last 13:02) and four from the morning of Dec 20 (08:20 to 09:35). None was opened or checked: the operator asked for setup only.
To check one: take the first and the last still of cam1 and cam2 (cam3 as a third look). Treat `run.json`, `program.log` and the `DONE n/n` line as the robot's claim, never as evidence.

## Broken, or not yet known
- Nothing found broken. The cell notes say no known issues at handover.
- Overhead coverage: the workspace is the whole bench top and cam1 does not show all of it (see The workspace). This blocks the station from being set up as ready.
- Not tested: that it reaches every cube and the top of a five-cube tower (the arm check moved the tool only 3 cm). That the open gripper is wider than a cube: by eye in cam2 the fingertip pads are about 49 px apart and a cube about 28 px across, so roughly one and a half to two cube-widths, but not measured. The controller reports only "open" or "closed", no width, and no cube size is written down. Ask the operator for the cube size.
- Arm check: passed for 3 cm moves in the overhead and side views. Nothing has been checked over a longer move; `jog` is limited to 60 mm per command by the cell notes.
- The arm hides part of cam1 while it rests above the bench. Take end-of-attempt pictures after it has backed away, and use cam2 and cam3 to check nothing is hidden under it.
- Nothing is scheduled; running by itself has not been set up.
