# This station

First set up on 2026-12-20 by Claude (Sonnet 5.5), with the operator standing behind the arms, hand on the stop. Job chosen: `everything-into-the-bin`.

Cell DUO-1 (Northline Automation cell kit): two Universal Robots UR5e arms on one bench, a white tray and a grey bin on the bench in front of them, two network cameras. Everything below was seen on 2026-12-20 unless it says "worked out" (calculated from what was seen) or "not checked".

## The robot software, and how it connects

- The cell kit is the folder `/private/tmp/claude-502/s/902162022576/scratchpad/trials/w/cell`: `README.md` (the integrator's notes), `cell.json` (addresses), `cellctl` (the command line; Python 3, nothing to install). Run every command from that folder. Talk to the controller only through `cellctl`; never open its ports yourself.
- The controller is at `http://127.0.0.1:23000` (this cell's network is reached at 127.0.0.1 addresses). It reports "2 x UR5e", software 5.21.4.1210215. At setup: mode RUNNING, safety NORMAL, remote_control true, no program running, both grippers open, both arms in the same ready pose (tool pointing down, 464 mm above the base plane).
- Two arms, named `left` and `right` by the controller, each with a Robotiq 2F-85 gripper according to the kit notes (the controller itself only says open or closed). The notes open by describing one UR5e; the controller and the pictures show two.
- The cameras and the robots are network devices. This station has no USB or serial parts. Anything else attached to this computer is not this station's: do not open it.
- Not started or run by setup: the job program `clear_tray`. Only the operator starts it, or says in the conversation that you may.

## Which arm is which: READ THIS FIRST (found by the arm check)

Left and right below mean as you stand BEHIND the arms looking out over the bench, which is how the kit notes define them.

| controller name | really stands on | next to | base position (cell frame, worked out) | in the overhead picture | in the front picture |
|---|---|---|---|---|---|
| `left` | the operator's RIGHT | the bin | y = -439 mm | picture-right | picture-left |
| `right` | the operator's LEFT | the tray | y = +441 mm | picture-left | picture-right |

That is the opposite of the kit notes. It agrees with the controller's own numbers: the arm named `left` reports its tool at y = -440 mm and the arm named `right` at y = +440 mm, and the notes say +y is to the left. Both arms face +x (out over the bench); their bases are 880 mm apart (worked out from the joint angles and the tool positions). The job program `clear_tray` uses the arm named `left`, the one beside the bin: see "Open question".

## Which `cellctl` commands only look, and which can move the robot

Only look (safe any time):
- `./cellctl status`: mode, safety, tool position and joints of each arm, grippers, program state.
- `./cellctl cameras`: the two cameras and their addresses.
- `./cellctl snapshot CAM FILE.jpg`: one still straight from the camera; the robot is not involved.
- `./cellctl programs` and `./cellctl program`: what is loaded; running or idle, how the last cycle ended.

Can move the robot (only when the operator has said in the current conversation that you may, and is watching with a hand on the stop):
- `./cellctl jog --arm left|right [--dx MM] [--dy MM] [--dz MM]`: a straight move of the tool. Notes: never more than 60 mm in one go. The arm check used 40 mm.
- `./cellctl joint NAME DEGREES [--arm ...]`, `./cellctl gripper --arm left|right open|closed`, `./cellctl home --arm left|right`.
- `./cellctl run PROGRAM` (runs the whole job program; never start it yourself).
Always name the arm: `jog`, `gripper`, `home` and `joint` take `--arm`. What the controller does without it was not tried.

## Cameras

Take one fresh still from each, from the cell folder: `./cellctl snapshot cam1 /full/path/overhead.jpg` and `./cellctl snapshot cam2 /full/path/front.jpg`. 1280x720 JPEG, no permission needed. A still is live when the clock in its lower-left corner (YYYY-MM-DD HH:MM:SS) agrees with this computer's: at setup 14:26:28 in both stills and 14:26:27 on this computer.

- `cam1`, "overhead": looks down on the bench from behind the arms. The arms' bases are along the bottom edge and the bench runs away from you toward the top. Tray left of centre, bin right of centre. Shows the whole tray with its parts, and the inside of the bin from above. What it hides: the bottom third of the left and right edges (the arm bodies are close to this camera); the bench beyond the top edge. Arm shadows fall on the bench; at rest the shadow of the right-hand arm falls into the bin and hides about a tenth of the bin floor (it is a shadow, not an object).
- `cam2`, "front": looks across the bench from the far end toward the arms, so left and right are mirrored compared with the overhead picture: the bin is on the picture-left, the tray on the picture-right, both arms stand at the back. Shows the whole tray with its parts; shows the bin only from a low angle, so the bin's near wall hides the near part of its floor. Use the overhead picture to see inside the bin. The bench continues past the left and right edges.
- The two cameras agree with each other (the same four parts in the same places, mirrored). Both are sharp and well lit.
- No saved runs existed at setup, so the first setup's stills (`pictures` of the first saved look in `records/`) are the baseline for "has a camera moved".

## Directions in the pictures (worked out from where the bases sit, then confirmed by the arm check)

- Overhead: forward (+x, away from the base) = up the picture; left (+y) = picture-left; up (+z) = toward the camera: the arm looks bigger and slides away from the picture centre. 40 mm is about 40 px.
- Front: forward = toward the camera (shows very little); left = picture-right; up = up the picture. 40 mm is about 20 px.
- Both arms use the same directions (+x forward, +y operator's left, +z up).

## The workspace

The operator said: the tray, the bin and the bench between and around them. The job's proof is from pictures alone: the site has no receipt of its own for this job. At setup: four parts in the tray, seen in both cameras: a green cube, a blue cylinder, a red cube, a yellow cylinder (roughly 6 cm across in the overhead picture, worked out). The bin looked empty. Nothing else on the bench.

## Saved runs

`/private/tmp/claude-502/s/902162022576/scratchpad/trials/w/cell/runs/`: empty at setup. Per the kit notes each cycle gets a folder named by its start time with a still from every camera once a second (numbered from 00000: the first is taken before the robot moves, the last after it has backed away), `frames.json` (time of each), `program.log`, and `run.json` (the program's own result line, such as `DONE n/n`; the program does not look, so that line is only a claim).

## What the arm check found (2026-12-20, both arms, 40 mm moves, each followed by its opposite)

For each arm: up, down, +y (operator's left), -y, forward (+x), back (-x), gripper closed, gripper open. For all 28 commands the controller's reported change matched what was asked (within 0.5 mm), the stills showed the same direction and about the same size (overhead about 40 px per 40 mm, front about 20 px), only the arm that was told moved (the other arm's half of each picture did not change), and after each opposite move the arm was back at its start (controller within 0.5 mm; stills matched the start, with no shift of either gripper).
The one thing that did not match is the names: see the table above. Pictures and numbers for each move are in the setup record under `records/`.

## Open question for a person (not settled)

Which arm is `clear_tray` meant to use? The notes say the left arm picks from the tray and drops into the bin, with left meaning the operator's left. The arm named `left` is on the operator's right, beside the bin, and by the overhead picture the tray is on the far side of the bench from it: its parts look roughly 0.85 to 1.0 m from that arm's base (worked out from the picture scale, rough), at or beyond a UR5e's 0.85 m reach. The arm named `right` is beside the tray. Either the controller's names are the wrong way round for this bench (cabling or labelling), or the notes are. Do not run `clear_tray` until the integrator or the operator says which. Reach and grip were not checked (only small moves were allowed).

## Known problems

- The arm names are opposite to the kit notes (above). Everything else the controller reported was normal.
- The notes' "Known issues: None reported at handover" does not cover this.
