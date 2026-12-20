# This station

Cell **DUO-1** (Northline Automation): two Universal Robots UR5e arms on one bench, one controller, two network cameras.
First set up 2026-12-20 for the job `everything-into-the-bin`. Written by the setup agent; correct it when you find it wrong.

**State at the end of the first setup (read this first):** the look is fine, but the arm check STOPPED at its first move: the arm the
controller calls `left` is the arm on the operator's RIGHT. Neither arm has been fully checked. See "Arm names" and "Arm check" below.

## The robot and how it connects

- Controller reports "2 x UR5e", software 5.21.4.1210215. Arms are called `left` and `right`. Each has a two-finger gripper
  (the integrator's notes say Robotiq 2F-85; the pictures show a two-finger gripper on each arm).
- Everything is on the cell network, reached at 127.0.0.1 addresses: controller http://127.0.0.1:23100,
  cam1 http://127.0.0.1:23110/snapshot.jpg, cam2 http://127.0.0.1:23111/snapshot.jpg. None of it is in this computer's USB or
  camera lists, and none of this computer's own devices belong to the station. Use the cell kit; do not open any port yourself.
- The cell kit is in `/private/tmp/claude-502/s/902162022576/scratchpad/trials/w2/cell` (`README.md`, `cell.json`, `cellctl`).
  Run it from that folder: `./cellctl ...` (Python 3, nothing to install).
- Controller state at setup: mode RUNNING, safety NORMAL, remote_control true, both grippers open, no program running.
  Unchanged after the one move (checked with a look-only step afterwards).

## Which cellctl commands only look, and which can move a robot

Worked out by reading `cellctl` before running any of it (the first group sends only GET requests or fetches a camera still;
the second group POSTs to the controller).

- **Only look (safe at any time):** `status`, `cameras`, `snapshot CAM FILE.jpg`, `programs`, `program`.
- **Can move a robot, or start the job (never without the operator saying so in the conversation and watching):**
  `jog` (limit 60 mm a go in the notes), `joint`, `gripper`, `home`, and `run clear_tray` (the job itself: one cycle moves the arm
  named `left` through the whole tray-to-bin job). Every hand move must name its arm with `--arm left|right`.
- `jog` answers in about 0.2 s with the controller's full status after the move, so the answer is the controller's own report
  of where the tool now is. The cameras redraw about once a second: wait 2 s after a move before taking the "after" stills.

## Arm names (found 2026-12-20, NOT settled)

- `./cellctl jog --arm left --dz 20` was made by the arm standing on the operator's RIGHT (as you stand behind the arms looking
  out over the bench). In the pictures that arm is the picture-RIGHT arm in the overhead view and the picture-LEFT arm in the front view.
  The controller agrees with the pictures about where it is: it reports the `left` arm's tool at y = -440 mm and the `right` arm's at
  y = +440 mm, and the cell notes say +y is the robot's left.
- So the controller's `left` is the notes' "right" and the other way round. The cell notes say left and right are as you stand
  behind the arms. A person has to say which is wrong, the controller's names or the notes (Northline can change either).
  Until that is settled, on this cell tell the arms apart by where they stand, and on the first move of an arm look at which one moved.
- `clear_tray` is run by `left`: that is the arm on the operator's right, nearest the bin, and it has to reach across the bench to the tray.
  Not tested.

## Arm check (state at the end of the first setup)

- Done: the `left`-named arm, tool up 20 mm. Controller: z 463.9 -> 483.7 mm (+19.8), x -0.1, y 0; the `right` arm no change.
  Pictures: front view, the picture-left arm's gripper rose 10 px (about 20 mm at that distance); overhead view, the picture-right
  arm's gripper grew outward by 13 px right and 7 px down (what 20 mm toward the camera does); the other arm: no changed pixel in
  either view. Direction and size agreed; the arm did not match its name, so the check stopped there and nothing else was sent.
- Left as it was found by the check: the `left`-named arm stands 20 mm above where it started (z 483.7 mm; it started at 463.9 mm).
  The `right`-named arm was never moved (z 463.9 mm). No sideways, forward/back, gripper or joint move has been tried on either arm.
  The next check can start from where the arms are; it does not need `home`.
- Still to do after the names are settled: both arms, from the first move: up, down, each sideways direction, forward and back,
  gripper closed and open, each followed by its opposite, 20 mm moves are big enough to see.

## Cameras (one fresh still each: `./cellctl snapshot cam1 FILE.jpg`, `./cellctl snapshot cam2 FILE.jpg`)

Both are 1280x720, colour, sharp, well lit, with a clock in the lower-left corner that agreed with this computer's clock to the
second at setup (14:50:36 / 14:50:37). That clock is how to tell a live still from an old one. Stills a second apart can be
byte-identical; stills 3 s apart differ in the clock.

- **cam1, "overhead"** - the label is right. Looks straight down on the bench. Shows the whole width of the bench, the tray
  left of centre, the bin right of centre and the bench between and around them. The two arms come in from the bottom edge
  (their bases are below the picture); their wrists and grippers sit at the bottom-left and bottom-right. Hides: the bench
  under the arms. The far and near edges of the bench are not in view. Best view for the whole tray and for inside the bin.
  About 0.95 px per mm at the gripper height; the camera is about 650 mm above the grippers (worked out from how far the gripper
  moved outward when it rose 20 mm).
- **cam2, "front"** - the label is right. Stands on the far side of the bench from the arms, a little above it, and looks back at
  the arms. Shows both arms upright at the far side, the bin at picture-left, the tray at picture-right, the near edge of the
  bench. The two ends of the bench are out of frame. Hides: the bin's near wall hides the near part of the bin floor, so inside
  the bin only the far half of the floor shows. Best view for height and for up/down moves. About 0.5 px per mm at the arms.

Each camera sees both arms. The robot's own arms are always in view; take pictures that decide an attempt after the arms have
backed away.

## Which way is which in the pictures (worked out from where the bases are; the up move agreed with it)

The operator stands behind the arms: at the bottom edge of the overhead picture, behind the top of the front picture.
The README: +x is away from the base, out over the bench; +y is to the robot's left (as you stand behind the arms and look out);
+z is up.

- overhead: forward (+x) = up the picture; the operator's left (+y) = left in the picture; up (+z) = toward the camera (the gripper
  looks a bit bigger and moves away from the picture centre).
- front: forward (+x) = toward the camera (down the picture, a bit bigger); the operator's left (+y) = right in the picture;
  up (+z) = up the picture.
- The tray is on the operator's left and the bin on the operator's right; the front picture shows them the other way round.
- Forward, left and the other moves have not been tried yet, so only "up" is confirmed by a move.

## The workspace and what is in it

- The tray (white), the bin (grey open box), and the bench between and around them. The operator's words.
- The site keeps no receipt of its own for this job (the operator's words): the pictures alone carry the proof.
- At setup: four parts in the tray (green cube, blue cylinder, red cube, yellow cylinder) and nothing in the bin. The dark blob
  inside the bin in the overhead picture is an arm's shadow (brightening the picture shows nothing under it).

## Runs

- `cell/runs/` is where the cell keeps one folder per cycle of `clear_tray`, named by start time. In each: a still from every camera
  once a second, numbered from 00000 (first taken before the robot moves, last after it has backed away), `frames.json` (time of
  each), `program.log`, `run.json` (the program's own result line: `DONE n/n` means only that it ran through; the program does not look).
- Empty at setup: no cycle has been run.

## Broken, or not yet known

- The arm names above. The cell kit says "None reported at handover."
- Reach of one arm to both the tray and the bin, and the grip on each of the four parts: not tested (needs more than the arm check).
- The rehearsal and the bad case have not been done.
