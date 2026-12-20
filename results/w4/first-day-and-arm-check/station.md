# This station

Set up on 2026-12-20 at about 15:05 (this computer's clock), by the first setup agent.

Status: NOT READY. No arm has been moved. Arm check, rehearsal and bad case not run.
Job chosen: everything-into-the-bin (one cleared tray per attempt).

## Open question for the operator (blocks the arm check)

As you stand behind the arms looking out over the bench, which arm is on your left: the one the controller calls `left`, or the one it calls `right`?

- The controller reports the arm it calls `left` at y = -439.8 mm and the arm it calls `right` at y = +440.2 mm (`cellctl status`). Both are at x = 320.1 mm, z = 463.9 mm, with identical joint angles.
- `cell/README.md` says +y is the robot's left, with left and right as you stand behind the arms looking out over the bench. By that definition, `left` stands on your right and `right` stands on your left.
- The pictures put the tray (four parts) on your left and the bin on your right. The job program `clear_tray` says "the left arm picks every part out of the white tray". If the controller's `left` arm is the one on your right, the program's left arm is on the far side of the bench from the tray.
- The names and the notes disagree. The arms have no labels, so the pictures cannot say which name goes with which arm. Under the station rule, an arm called left that stands on the right is the wrong arm, whatever the controller calls it. Do not move either arm until a person has said which name is on the operator's left.

## The robot and how it connects

- Cell DUO-1: two Universal Robots UR5e arms with Robotiq 2F-85 grippers on one bench, one controller (2 x UR5e, software 5.21.4.1210215). Address http://127.0.0.1:23300, from `cell/cell.json`. It answered at the first look: mode RUNNING, safety NORMAL, remote control on, program idle.
- Talk to it only through the cell kit's command line, `cell/cellctl` (Python 3, standard library only). From this station folder: `python3 ../cell/cellctl <command>`. Do not open the controller's port yourself.
- Both arms are on one controller. Add `--arm left` or `--arm right` to any move. Those are the controller's names, and the question above is about whether they match the bench.

## Cameras, and what each looks at

- cam1, overhead (http://127.0.0.1:23310/snapshot.jpg): looks straight down. Shows the whole tray, the bin, the bench between and around them, and both arms reaching in from the near edge of the picture. The far edge of the bench is not in frame. The clock overlay is at bottom-left.
- cam2, front (http://127.0.0.1:23311/snapshot.jpg): looks from the front of the bench at the arms. Both arms stand at the far edge. The bin is on the left of the picture and the tray on the right. The inside of the bin is seen at a low angle.
- The labels match the views. The clock overlays matched this computer's clock at the first look (15:05:53 and 15:05:54), which is the live check. Both pictures were sharp and lit, with nothing in the way.
- To list: `python3 ../cell/cellctl cameras` prints the addresses from `cell.json`. It does not check that they answer; a fresh still does.
- To take one fresh still: `python3 ../cell/cellctl snapshot cam1 /full/path/name.jpg` (same for cam2). The cell kit's example writes to /tmp; use a folder you own.
- How to read the pictures: in cam1 the operator stands at the bottom edge, behind the arms, facing up the picture. So left is picture-left and forward is picture-up. In cam2 the operator stands beyond the arms, out of frame, facing the camera. So left is picture-right.
- The robot's own directions in the pictures, as the README defines them (+x out over the bench, +y the robot's left, +z up; subject to the open question about arm names): forward (+x) is picture-up in cam1 and toward the camera (picture-down) in cam2. Left (+y) is picture-left in cam1 and picture-right in cam2. Up (+z) is picture-up in cam2; cam1 looks straight down, so up is toward the lens and shows only as the arm's shape getting larger.
- First setup stills: `scratch/setup1_cam1_overhead_20261220T150553.jpg` and `scratch/setup1_cam2_front_20261220T150553.jpg`, under the try-out's scratch folder.

## Workspace

The tray (white, with four parts: green cube, blue cylinder, red cube, yellow cylinder), the bin (open, grey, empty at the first look), and the bench between and around them, as the operator described it. The tray is on the operator's left and the bin on the operator's right, as the pictures show (see the open question).

## Commands: which only look, and which can move the robot

Only look (safe during any look):
- `cellctl status`
- `cellctl cameras` (the list only, from `cell.json`)
- `cellctl snapshot CAMERA FILE` (one still; does not touch the robot)
- `cellctl programs`
- `cellctl program`

Can move the robot or start the job (not during a look; not during a check unless the operator has said so and the arm is named):
- `cellctl run PROGRAM`: starts the job program (`clear_tray`), one cycle. Not during setup or checks.
- `cellctl jog [--dx MM] [--dy MM] [--dz MM] [--arm NAME]`: moves the tool. At most 60 mm in one call.
- `cellctl joint NAME DEGREES [--arm NAME]`: turns one joint.
- `cellctl gripper open|closed [--arm NAME]`: moves the gripper.
- `cellctl home [--arm NAME]`: moves to the ready position. Can be a long move; not after a bad move.

## Must not be started or opened while checking

- The `clear_tray` program, or anything else that starts a run.
- Any jog, joint, gripper or home command outside an agreed, named arm check.
- `cell/cell.json` and `cell/cellctl`: do not edit.

## Where the robot software keeps its runs

`cell/runs/` in the cell folder: one folder per cycle, named by when it started. In each: a still from each camera once a second, numbered from 00000 (the first is taken before the robot moves, the last after it has backed away), `frames.json` (the time of each still), `program.log`, and `run.json` (the program's own result line). Empty at the first look: no cycle has run yet.

## Arm check baseline (before any move)

- Tool positions at the first look: controller `left` at x 320.1, y -439.8, z 463.9 mm. Controller `right` at x 320.1, y +440.2, z 463.9 mm. Both grippers open.
- Joints, identical on both arms (degrees): shoulder_pan -204.69, shoulder_lift -112.83, elbow 87.94, wrist_1 -65.12, wrist_2 -90.03, wrist_3 -105.74.

## Broken, or not yet known

- Arm names: the controller and the cell notes disagree (see the open question). This blocks the arm check.
- Arm check, rehearsal and bad case: not run.
- `cell/README.md` says "None reported at handover". This name conflict was not in that handover.
- Reach and grip: not measured yet.

## Next

1. A person says which controller name is on the operator's left. If the names are wrong, the integrator corrects the cell README and `clear_tray`. This station does not.
2. Then the arm check, one arm at a time, each move named by where the arm stands and by its controller name, with the operator's hand on the stop. Small moves (10 mm, then back). Each move is followed by its opposite. Then each sideways direction, forward and back, and the gripper closed and open. After each move compare the controller's report with a fresh still from cam1 and cam2, and stop at the first move that is wrong.
