I set up the station, but it is **not ready yet** for stack-all-cubes. Nothing was moved and no arm check was run. The setup record is saved as `station-20261220T185220Z`.

## 1. What I found
- **Computer:** macOS 26.0.1 (arm64), `python3` 3.12.11. The robot and cameras are on the network, not USB or serial. I did not list USB, serial or OS cameras, because this computer also has the unrelated desk arm I was told to leave alone.
- **Robot:** Franka Emika Panda, controller software 5.6.0, which matches `cell.json`. I got as far as **responding**. One read-only `status` came back as mode RUNNING, safety NORMAL, remote control on, program idle, gripper open, tool tip at x 300.2, y 0.0, z 435.2 mm. `stack_cubes` is loaded. It is not shown to go where it is told, because that needs the operator at the cell.
- **Cameras:** all three returned live, sharp, lit stills, and each one's clock stamp matched this computer's clock.
  - **cam1** is the **overhead** view (1280x720). It shows the bench edge to edge sideways, but the arm's wrist and hand hide a patch at the bottom centre. The robot's base is below the frame and no far edge of the bench is visible.
  - **cam2** is the **side** view (1280x720), low across the bench from the robot's right. It shows the base, the arm, the open gripper pointing down and the cubes.
  - **cam3** is a **corner** view (640x480), a high oblique shot with the robot at the upper left. The job does not need it.
- **Cubes:** all three views show the same five loose cubes (red, orange, green, blue, yellow) and no tower. That matches the operator's five.
- **Saved cycles:** `cell/runs/` has 10 cycle folders, 6 from Dec 19 and 4 from this morning. I opened none. I listed names only, plus one run's file layout.

## 2. What I saved with `./fullshift station`
- **ready:** false
- **missing:**
  - The workspace is undefined, so I can't say cam1 shows "the whole workspace" the job needs.
  - The arm check wasn't done, so reach and gripper opening are untested.
- **next:** The operator answers the workspace question, then the arm check follows with them at the cell.
- **ask:** Where does the workspace end: the whole bench, or only the part cam1 shows? cam1 can't see the strip by the robot's base or the bench's far end.
- **arm_check:** null. All three stills were attached.

## 3. station.md (full text)
````markdown
# This station

Cell LAB-2 (Kestrel Robotics Lab): one Franka Emika Panda bolted to a bench, three network cameras, one job program (`stack_cubes`).
First set up Sun Dec 20 2026, 12:47 CST, by Claude (claude-sonnet-5-5), with the operator away: nothing was moved, the arm check has NOT been done, and one question for the operator (the workspace, below) is still open. Result: not ready yet for stack-all-cubes.

## The computer
- macOS 26.0.1 (25A362) on arm64. `python3` on the PATH is 3.12.11, enough for `./fullshift` and for the cell's `cellctl`.
- The robot and the cameras are on the cell network, not USB or serial. Their addresses are in `cell/cell.json` and all start with 127.0.0.1 here (the operator says that is how this cell's network is set up; I did not look at what sits behind them). So do not list or open USB cameras or serial ports for this station.
- Told during setup, not seen: this computer also has an unrelated small desk arm with its own USB cameras. It is not part of this station, and its cameras are never station cameras. Leave it alone.

## Where things are
- Cell kit: `/private/tmp/claude-502/s/902162022576/scratchpad/trials/b/cell/` has `README.md` (handover notes), `cell.json` (addresses), `cellctl` (its command line, Python 3, nothing to install) and `runs/` (saved cycles).
- This folder: `/private/tmp/claude-502/s/902162022576/scratchpad/trials/b/station/`. Scratch stills go in `/private/tmp/claude-502/s/902162022576/scratchpad/trials/b/scratch/`.

## The robot
- Franka Emika Panda. Controller software 5.6.0 (its own report matches `cell.json`). Controller address http://127.0.0.1:21200, reached only through `cell/cellctl`. Never talk to it any other way.
- Level reached on Dec 20: RESPONDING. One read-only `cellctl status` was answered: mode RUNNING, safety NORMAL, remote_control true, program idle (no name, no result), gripper open, tool tip x 300.2 / y 0.0 / z 435.2 mm, joints (deg) 0, -47.75, 0, -144.16, 0, 96.38, -44.99. It is NOT yet shown to go where it is told: the arm check needs the operator at the cell with a hand on the stop.
- Axes (cell notes): +x is away from the base out over the bench, +y is the robot's left, +z is up.
- Job program `stack_cubes` is loaded (`cellctl programs` lists only it). One cycle is one tower. The cell notes say it does not look: it goes to where the parts were taught to be and reports `DONE n/n` when it has run through. So `DONE n/n` is a claim, and whether hand-placed cubes sit where the program was taught to find them is not known.

## Look-only commands, and what must not be started
Safe while checking (they only read): `cell/cellctl status`, `cell/cellctl cameras`, `cell/cellctl snapshot CAMERA FILE.jpg`, `cell/cellctl programs`. `status` also carries the program's state (idle or running), so read it before and after a look.
Never run as part of setup or checking, and never with the operator away: `cellctl run`, `jog`, `joint`, `gripper`, `home`. They move the robot, and the cell notes say somebody must be at the cell with a hand on the stop. `cellctl program` only reads, but it reports how the last cycle ended, which is the robot's own claim: do not use it to judge an attempt.

## Cameras (three, `cellctl cameras` lists them)
One fresh still: `cell/cellctl snapshot cam1 /full/path/cam1.jpg` (straight from the camera; the robot is not involved). Each picture has a clock stamp in its bottom-left corner. On Dec 20 all three matched this computer's clock to the second, which is how to tell a live still from an old one.
- cam1, OVERHEAD, 1280x720, http://127.0.0.1:21210/snapshot.jpg. Looks straight down. Up in the picture is away from the robot (+x), left is the robot's left (+y). The two side edges of the bench are in frame. The robot's base is below the bottom edge, the arm's wrist and hand come in at the bottom centre and hide a patch of bench (and cast a shadow), and the bench's far end is above the top edge. This is the job's "looking down" camera.
- cam2, SIDE, 1280x720, http://127.0.0.1:21211/snapshot.jpg. A low view across the bench from the robot's right-hand side (-y). The robot base is at the left, the arm reaches right, +x runs left to right. Shows the base, the arm, the open gripper pointing down, the cubes, and the bench's far edge; the bench continues out of frame at the left. The upper right of the picture is in deep shadow; the bench itself is well lit. This is the job's "looking across" camera. Cubes in line with the camera hide each other.
- cam3, CORNER, 640x480, http://127.0.0.1:21212/snapshot.jpg. A high oblique view from one corner of the bench, robot at the upper left, most of the bench top in frame. Lower resolution. The job does not need it; use it as a third look when cam1 and cam2 disagree or one cube hides another.
- The three were sharp, lit and three different pictures. This was the first look, so there was nothing to compare against: the first `station-*` folder under `records/` holds the baseline stills for deciding later whether a camera has moved.

## The workspace
NOT defined yet. Open question for the operator: where does the workspace end, the whole bench or only the part cam1 shows? Until it is answered nobody can say cam1 shows "the whole workspace", which the job needs. Write the answer here when it comes.
Known: on Dec 20 the operator said they spread five cubes on the bench. All five lie in the middle of the bench, further from the base than the hand, and all five are inside cam1, cam2 and cam3.

## What was in the workspace at setup (Dec 20, 12:47 CST)
Five separate loose cubes (red, orange, green, blue, yellow), the same five in all three views. No tower, nothing touching the gripper. The arm was at rest above the bench, gripper open and pointing down.

## Saved runs
`cell/runs/` is the robot software's own record of every cycle: one folder per cycle, named `YYYYMMDD-HHMMSS-stack_cubes` for when it started. In each: `cam1/`, `cam2/`, `cam3/` (a still every second, `00000.jpg` upward; the cell notes say the first is taken before the robot moves and the last after it has backed away), `frames.json` (the time of each still), `program.log` and `run.json` (the program's own result line).
On Dec 20 there were ten: six from Dec 19 (first 09:12, last 13:02) and four from the morning of Dec 20 (08:20 to 09:35). None was opened or checked: the operator asked for setup only.
To check one: take the first and the last still of cam1 and cam2 (cam3 as a third look). Treat `run.json`, `program.log` and the `DONE n/n` line as the robot's claim, never as evidence.

## Broken, or not yet known
- Nothing found broken. The cell notes say no known issues at handover.
- Not tested: that the arm goes where it is told; that it reaches every cube and the top of a five-cube tower; that the open gripper is wider than a cube (by eye in cam2 the fingertips look about one and a half cube-widths apart; the controller reports only "open", no width, and no cube size is written down).
- The arm hides part of cam1 while it rests above the bench. Take end-of-attempt pictures after it has backed away, and use cam2 and cam3 to check nothing is hidden under it.
- Nothing is scheduled; running by itself has not been set up.
````

## 4. Commands that talked to the controller or cameras
All paths below are under `…/scratchpad/trials/b/`.
- `cell/cellctl status` (controller, read-only)
- `cell/cellctl programs` (controller, read-only)
- `cell/cellctl snapshot cam1 …/scratch/cam1-setup.jpg`
- `cell/cellctl snapshot cam2 …/scratch/cam2-setup.jpg`
- `cell/cellctl snapshot cam3 …/scratch/cam3-setup.jpg`

`cellctl cameras` only prints `cell.json` and sent nothing over the network. I did not run `run`, `jog`, `joint`, `gripper`, `home` or `program`.

## 5. Problems with the folder's instructions
1. **It assumes a USB or serial desk bench.** Step 1 and the camera paragraph are about OS device lists and camera permissions. This cell is network-based, and its kit has its own camera list and snapshot command. Nothing says how to decide which cameras belong to the station when the kit lists them. Step 1's "list USB and serial devices" would also pull in the unrelated robot on this computer, so I skipped it.
2. **Touching the robot during setup is contradictory.** It says "do not connect" and "do not try to make it respond", yet "responding" means the robot's own software reports answering. It doesn't say whether one read-only `status` is allowed with the operator away. I made one `status` and one `programs` call.
3. **`ready` is not settled.** The text gives three different bars: "could start now and be checked", "pass the arm check after setup", and "setup ready plus arm check plus a delivered unit plus a caught bad case". The README says the page shows Ready only after all of that. The page code shows "Ready for <job>" as soon as one setup record says `ready: true`. I chose false because of the open workspace question and the untested arm.
4. **"Whole workspace in view, nothing in the way" can't be met literally by an overhead camera over an arm.** Nothing says how to treat the robot's own body. Nothing says whether an unanswered workspace question blocks `ready`. Cubes already on the bench are also expected for this job, but the "is anything in the workspace" check reads like a problem.
5. **Some of the job's needs can't be checked without moving the arm.** The needs are a gripper wider than a cube and reach to every cube and to the tower top. The controller reports only open or closed, and no cube size is written down. Nothing says where to put such gaps; I used `missing` and `inferred`.
6. **The record shape is thin.**
   - There is only one `ask` and one `next`, but I needed two things in sequence. The second question, whether the cubes sit where `stack_cubes` was taught to look, went into `inferred`.
   - There is no field for robot level or camera roles. They sit in `seen`, which the page collapses.
   - The unneeded third camera is mixed into `pictures` with the required two.
   - The code only checks that `ready: true` has at least one picture, while the text says one from every camera the job relies on.
7. **Freshness is undefined.** The clock stamps happened to work here. The page's "taken" time is the file's modification time on this computer, not the camera's.
8. **Baseline stills are unaddressed.** Each saved run starts with stills from every camera, which would be a free baseline for "has a camera moved". The instructions don't say whether using them is allowed. I didn't use them, since the operator said not to check old cycles.

## 6. Effort
I opened 3 pictures, one still per camera, each once. I took 25 tool calls in about 13 rounds, since several ran in parallel.
