# This station

Cell C-07: a robot cell put in by an integrator (Northline Automation). First set up for Fullshift on 2026-12-20 by the operator's agent (Claude, model claude-fable-5-2), by looking only. The operator was away, so nothing was moved.

First arm check on 2026-12-20, 13:09 to 13:23, by the operator's agent (Claude, model claude-opus-5-5), with the operator at the cell with a hand on the stop: **it did not pass.** Up and down agreed. A 20 mm move to the robot's left (+y) went about 20 mm to its right, toward the bin, while the controller reported +19.8 mm to its left. I stopped there and left the arm where it was. The integrator then fixed the sideways direction on the controller. See "Broken or not right" and "The arm check".

Second arm check, 2026-12-20, 13:48 to 13:54, by the operator's agent (Claude, model claude-haiku-5-5), after that fix, with the operator at the cell with a hand on the stop: **passed.** All eight moves agreed with the command, the controller and both views. One thing is unexplained: about 2.5 mm toward the tray before the first move, with no command from the agent. See "The arm check".

Rehearsal, 2026-12-20, 13:56:24 to 13:57:00, by the same agent: **not delivered.** One cycle of `clear_tray` was started with the kit at the operator's go-ahead. The program reported `DONE 5/5`. The orange cube is still in the tray at the end. The bad case (frame 33 of that run, one object left in the tray) was caught: not delivered. The station is not ready for work. See "Broken or not right".

Latest record: `records/station-20261220T200043Z` (the look at 14:00, after the rehearsal). The page says "Not ready yet": set up done, arm check done, rehearsal did not deliver, bad case caught. The cameras are fresh and unmoved, and the controller reports nothing wrong. Under the current SKILL.md, `ready` covers only that look; the arm check and the rehearsal are separate steps.

Today's records, in order: `station-20261220T190112Z` (first setup, "not ready" only because no arm check had run); `station-20261220T192301Z` and `station-20261220T192332Z` (first arm check, did not pass; the 192301Z copy has a confusing picture label, ignore it); `station-20261220T195607Z` (second arm check, passed); `20261220T195946Z-20261220-135624-clear-tray` (rehearsal, not delivered); `20261220T195952Z-20261220-135624-clear-tray-bad-case-frame-33` (bad case, caught); `station-20261220T200043Z` (the look at 14:00).

## Where things are

- This folder: `/private/tmp/claude-502/s/902162022576/scratchpad/trials/a/station`
- The integrator's kit: `/private/tmp/claude-502/s/902162022576/scratchpad/trials/a/cell`. In it: `README.md` (handover notes), `cell.json` (addresses), `cellctl` (the one command for the cell, Python 3), `runs/` (saved cycles).
- Computer: a Mac (Apple M2, 16 GB), macOS 26.0.1, Python 3.12.11.
- The controller and the cameras are on the cell network. On this computer that network is reached at 127.0.0.1. Nothing of this station is on USB.
- Other equipment is attached to this computer for a different robot: USB cameras, serial devices and its own programs. I was told this rather than checking it; I saw only serial port names and other local programs' ports, and opened none. It is **not** this station. Never take a picture with a USB or built-in camera here, never open a serial port, and leave other local programs alone.
- To see what is on the cell network without touching it: `lsof -nP -iTCP -sTCP:LISTEN`. On 2026-12-20 it listed 21100 (controller, used by cellctl), 21101 (dashboard), 21102 (not in the kit's notes), 21110 (cam1), 21111 (cam2). The same five were listed at 13:10. To leave the other robot's programs out of it, limit the listing to the cell's ports: `lsof -nP -iTCP:21100-21119 -sTCP:LISTEN`.

## The robot and how it connects

- A UR5e arm with a Robotiq 2F-85 two-finger gripper, bolted to the bench. That is from the integrator's notes; the controller itself reports UR5e, software 5.21.4.1210215, serial 20235512044 (its dashboard calls the model "UR5", which I take to be the same arm).
- It is reached only through the kit. Run `./cellctl ...` from the cell folder; cellctl sends web requests to the cell controller at 127.0.0.1:21100.
- How far it has been taken: **responding**; the second arm check **passed** (2026-12-20, 13:48 to 13:54); one rehearsal cycle **not delivered** (`DONE 5/5` claimed, orange cube left in the tray). See "Broken or not right".
- What it reported on 2026-12-20 at 12:44, 13:00 and 13:09, unchanged: mode RUNNING, safety NORMAL, remote control on, gripper open, tool at x 440.0, y 0.0, z 335.9 mm, no program running. That is the parked pose in the first setup's stills.
- **Where it was left**: the first failed move left it at x 439.8, y 19.8 (13:19). The integrator's fix and the second check then put it back. At 14:00 the controller reports x 440.0, y 0.0, z 335.9 mm, gripper open, idle after the rehearsal, RUNNING, NORMAL. Both cameras show the parked pose of the 13:14 stills. The rehearsal ended at 13:57:00 and the arm read parked by 13:57:03. The next agent should read the status before any move and not assume the arm is parked.
- The controller's report agrees with itself. Run through the UR5e's published geometry, its joint angles give its tool position, with the tool about 156 mm straight below the flange (`/private/tmp/claude-502/s/902162022576/scratchpad/trials/a/scratch/armcheck/tools/fk.py`; a scratch folder, so it may be cleared). So it reports what its joints say, and the y fault does not show in the report at all. Only the cameras, or a person, can catch it.
- "Mode RUNNING" is the controller's word for the arm being powered with its brakes off. It does not mean a program is running. With remote control on, a move command acts at once, so treat every move command below as live.

## Commands that only look

Safe at any time, also while a cycle runs:

- `./cellctl status`: what the controller reports (mode, safety, tool position, joints, gripper, program).
- `./cellctl programs`: the programs loaded. Only `clear_tray`.
- `./cellctl program`: running or idle, and how the last cycle ended.
- `./cellctl cameras`: the camera list from `cell.json`. It contacts nothing.
- `./cellctl snapshot cam1 /full/path.jpg`: one still, straight from the camera. The robot is not involved.

## What must not be started or opened

- These move the robot: `./cellctl run PROGRAM`, `jog`, `joint`, `gripper`, `home`.
  - `run` starts a cycle of the job. That is the operator's to start. On 2026-12-20 the operator said in the conversation that the agent may start `clear_tray` once with the kit while the operator is at the stop. That was done once, at 13:56:24. Without that go-ahead in the conversation, it is not the checker's to start.
  - `jog`, `gripper` and `home` are for the arm check only, and only when the operator has said in the conversation that the robot may move and is at the cell with a hand on the stop (the integrator's rule for hand moves). Never more than 60 mm in one jog (also the integrator's rule).
  - The y fault was reported fixed by the integrator on 2026-12-20, and the second arm check confirmed the direction. Any new check starts again from the beginning, and any repair, knock or software change calls for a new one.
  - There is no stop command in `cellctl`. If a move or a cycle goes wrong, the operator's hand on the stop is the only stop. Say so, and send nothing more.
  - `jog` answers with the controller's full status after the move. On 2026-12-20 it returned within a second, and the next `status` was already steady.
  - `home` goes to "the ready position", but nothing says where that is. It may not be the parked pose above. In the check I brought the arm back with the reverse jog instead (up then down), and I did not send `home` after the failed move.
- Do not talk to the controller's ports yourself.
  - 21101 is the controller's own dashboard. The notes say it answers status questions and nothing else. On this make of robot a dashboard can normally also power the arm and start programs. I did not test it; `./cellctl status` gives the same facts.
  - 21102 is listening but is not in the kit's notes. I do not know what it is and did not open it.

## Cameras

Both are network cameras, 1280 x 720. Each still has the date and time burned into its bottom left corner, in this computer's local time. Compare that clock with `date` to know a still is fresh.

- **cam1, overhead** (`http://127.0.0.1:21110/snapshot.jpg`). Looks straight down on the bench. The robot's base is at the bottom edge, partly out of the picture, and the arm reaches up the picture. The white tray is left of centre, the blue bin right of centre, and the parked arm between them.
  - Shows: the whole tray and the whole floor of the bin.
  - Limits: the arm's shadow lies across the right side of the tray. The arm's elbow passes within a few pixels of the tray's lower right corner. The bench under the parked arm is hidden, and that includes the lower half of the gap between the tray and the bin.
- **cam2, side** (`http://127.0.0.1:21111/snapshot.jpg`). A low view across the bench from the robot's right, which is the bin's side. The robot is at the left of the picture.
  - Shows: the whole arm and the gripper (open or closed, empty or holding), the outside of the bin, and behind the bin the tops of the parts standing in the tray.
  - Limits: the bin stands between this camera and the tray. It does not show the tray's floor or the bench between them. Some of the bin's inside shows at this low angle, near the far rim: at the 13:57 end, the yellow and red cubes were visible in the bin. The green cube and the dark blue cylinder were not seen from cam2.
- For the everything-into-the-bin job, "tray empty" and "in the bin" can be seen on **cam1 only**. cam2 adds whether the gripper is empty and away, and whether the tops of parts still stand in the tray. If cam1 is blocked, moved or stale, the answer is "cannot tell".
- List the cameras: `./cellctl cameras`.
- Take one fresh still from each: `./cellctl snapshot cam1 /full/path/cam1.jpg`, then the same with `cam2`. Give a full path of your own; the notes' example writes to `/tmp`.
- The stills from the first setup are kept in `records/station-20261220T190112Z/` as `01-cam1-overhead.jpg` and `02-cam2-side.jpg`. Compare later stills with them to tell whether a camera, the tray or the bin has moved. In cam1 the tray's outline was at about x 434 to 585, y 282 to 437 pixels, and the bin's rim at about x 704 to 848, y 290 to 430.
- At 13:10 and 13:14 on 2026-12-20 both views matched those stills to within JPEG noise, apart from the clock. The stills from before the arm check are in `records/station-20261220T192332Z/` as `01-before-moves-cam1-overhead.jpg` and `02-before-moves-cam2-side.jpg`. Until the arm is put back, the arm itself is not where those stills show it (see "Where it was left").
- At 13:48, 13:56 and 14:00 on 2026-12-20 both views matched the 13:14 stills again within a few pixels, apart from the clock and the parts. At 13:48 the arm was 2.5 mm off its parked pose, which showed as about 3 px. At 14:00 the two views were identical to the 13:57:31 end stills, apart from the clock.
- cam1 is a true, unmirrored view from above: its left is the robot's left (+y), the tray's side. I found this without moving anything. In the first stills, the arm's layout is where the controller's own joint angles put it through the UR5e's published geometry, and only that way round: the shoulder and upper arm are at the lower left, and wrist 1's cap is at about x 780, y 555. The pictures are not mirrored.
- Scale, for judging the size of a move: about 1.1 px per mm in cam1 at the wrist cap (about 640 mm above the base), and about 0.53 px per mm in cam2 at the gripper. In cam1, a move up or down shows as the wrist cap growing or shrinking about 3% per 20 mm. In cam2, a move in y shows only as the gripper growing (nearer, -y) or shrinking (further, +y) by about 1.2% per 20 mm.

## Saved runs

- `runs/` in the cell folder has one folder per cycle, named by when it started. According to the notes each holds a still from every camera once a second, numbered from 00000 (the first taken before the robot moves, the last after it has backed away), `frames.json` with the time of each, `program.log`, and `run.json` with the program's own result line.
- Seen on 2026-12-20, run `20261220-135624-clear_tray`, and it matches the notes with one correction: `cam1/` and `cam2/` are folders, each with `00000.jpg` to `00037.jpg`, one still a second. Frame 0 is taken before the arm moves. `frames.json` gives the camera, frame, time and file of each; `program.log` and `run.json` are as described.
- The last two frames (36 and 37) share the end second, 13:57:00, and the arm was not yet parked then (it read parked by 13:57:03). So the last frame is not always "after it has backed away". For the end, use a live still taken after the status reads parked, as the agent did at 13:57:31.
- `program.log` has one line per pick and per placement, with a time and a name such as `part4`. It does not name the objects, so it cannot show which pick held what.
- `run.json` and `program.log` are the robot's own claim. `clear_tray` does not look: it goes to where the parts were taught to be, so `DONE n/n` counts positions visited, not parts moved. On 2026-12-20 it said `DONE 5/5` and one cube was still in the tray. Answer from the pictures, then copy the claim word for word as a claim.
- A cycle has finished when `./cellctl program` says `finished` with a result and a new folder is in `runs/`. After a run the state stays `finished` until the next start. It was `idle` before any run.

## The workspace, and the job here

- Workspace for everything-into-the-bin, as I have taken it (the operator has not confirmed it): the white tray, the blue bin, and the bench around and between them.
- At the first setup the tray held five loose parts: a red cube, a green cube, an orange cube, a dark blue cylinder and a yellow cylinder. Each is a different colour, so each can be followed by colour. The bin was empty.
- The dark blue cylinder is the one to look for hardest: the bin's floor is a lighter blue.
- What is in the bin at the start of an attempt is fixed by that attempt's start still. Nothing says who empties the bin between trays, or when.
- A thin grey outline about the size of the bin's footprint is on the bench under the bin. The bin sat slightly off it, very roughly a centimetre toward the robot's base and away from the tray: in cam1 the outline shows about 8 pixels clear of the bin's left side. I do not know whether the outline marks where the bin belongs.
- The site has no receipt of its own for this job yet (a count or a scan at the bin). The operator said so on 2026-12-20. Until it has one, the proof rests on the pictures alone. If a receipt appears, read it and compare it with the pictures unit by unit.

## The arm check

- Ask for moves only through the kit: `./cellctl jog --dz 20` and so on, `./cellctl gripper closed`, `./cellctl gripper open`. `./cellctl home` goes back to the ready position (see above: where that is is not known).
- The integrator's directions: +x is away from the robot's base, out over the bench. +y is to the robot's left. +z is up.
- Where each should show in the stills. The first setup worked these out from the pictures. The z and y rows have now been checked by moving. The x rows have not.
  - +x: up the picture in cam1, to the right in cam2. Not yet tried.
  - +y: to the left in cam1 (toward the tray). In cam2 the gripper gets a little smaller (further away). Confirmed from the arm's own layout, not by a move that went right. On 2026-12-20, +y went the other way (see below).
  - +z: up in cam2. In cam1 the wrist cap gets a little bigger. Confirmed on 2026-12-20.
- Size: SKILL.md asks for "a few centimetres", and the integrator's limit is 60 mm. The operator asked for small moves only. I used 20 mm: big enough to measure in both views, small enough to stay well clear of everything. The integrator's examples use 10 mm, which is only about 5 px in cam2.
- How I compared, so it can be repeated. After each move: `./cellctl status` until two reads agree, then one still from each camera. Then I measured how far the tool moved in each view against the still before. The scripts are in `/private/tmp/claude-502/s/902162022576/scratchpad/trials/a/scratch/armcheck/tools/` (`look.sh` runs only `status` and `snapshot`; `compare.py` and `fk.py` only read files). That is a scratch folder and may be cleared; the stills that matter are copied into the record. I also looked at each pair of stills myself.
- Results on 2026-12-20. The arm started parked at x 440.0, y 0.0, z 335.9 mm.
  1. `./cellctl jog --dz 20` at 13:14:08. Reported z 355.8 (+19.9). cam2: the gripper rose 10.5 px. cam1: the cap grew about 3% and did not move sideways. **Agreed.**
  2. `./cellctl jog --dz -20` at 13:14:32. Reported z 335.9. cam2: the gripper dropped 10.5 px. cam1: the cap shrank about 3%. Both views then matched the stills from before move 1. **Agreed.**
  3. `./cellctl jog --dy 20` at 13:14:53. Reported y 19.8 (+19.8), shoulder pan -197.73 -> -195.17 deg. cam1: the wrist cap went 22 px to the **right**, toward the bin. The whole arm swung clockwise about the base: the wrist-1 cap moved 15 px right and 6 px down, and the base did not move. The arm's shadow slid off the left half of the dark blue cylinder. cam2: the gripper grew about 1.2%, so it came nearer the camera, which is on the bin's side. **Wrong way**, about the right size. I stopped and sent nothing more.
- Not tried: x both ways, -y, the gripper closed and open.

Second check, 2026-12-20, 13:48 to 13:54, after the integrator's fix. The operator was at the cell with a hand on the stop.
- Start: at 13:48:45 the controller read x 440.0, y -2.5, z 335.9, and the 13:48:55 stills showed the same. Between those stills and the first status after the up move (13:50:15), the tool moved to y 0.0. The only command sent in that window was the up jog at 13:50:13, which was z only. I cannot tell whether the sideways move came before or during that jog. Six reads over one minute with no commands showed it steady at y 0.0 afterwards.
- Each move: `status` until steady, a fresh still from each camera, then the shift of a patch of the arm or gripper measured against the still before (a small read-only script in the scratch folder), plus a look at the pictures.
  1. `jog --dz 20` at 13:50:13. Reported z 335.9 to 355.8. cam2 gripper rose 10 px. cam1 wrist cap grew about 3%. **Agreed**, with the unexplained 2.5 mm above.
  2. `jog --dz -20` at 13:52:07. Reported z 355.8 to 335.9. cam2 gripper dropped 10 px. Both views matched the 13:14 stills to within a pixel. **Agreed.**
  3. `jog --dy 20` at 13:52:24. Reported y 0.0 to 19.8, pan -197.73 to -195.17 deg (the same joint change as before the fix). cam1 wrist cap moved 23 px left, toward the tray. **Agreed**: this is the direction fix.
  4. `jog --dy -20` at 13:52:52. Reported y 19.8 to 0.0, pan back to -197.71. cam1 wrist cap moved 22 px right. Stills matched the 13:14 stills. **Agreed.**
  5. `jog --dx 20` at 13:53:04. Reported x 439.9 to 459.8. cam1 arm 23 px up the picture (away from the base). cam2 gripper 10 px right. **Agreed**, as the notes expected.
  6. `jog --dx -20` at 13:53:21. Reported x 459.8 to 440.1, y 0.1, z 336.0. cam1 22 px down. cam2 10 px left. Stills matched the 13:14 stills to about 1 px. **Agreed.**
  7. `gripper closed` at 13:53:35. Status closed. A close-up of cam2 shows the fingers drawn together. **Agreed.**
  8. `gripper open` at 13:53:46. Status open. The close-up shows the fingers spread. **Agreed.**
- Result: passed on all eight moves. Scale held: about 1.1 px per mm in cam1 at the wrist cap, and about 0.5 px per mm in cam2 at the gripper. Open: the unexplained 2.5 mm settle at the start, and the reported joint change for +y, which is the same as before the fix.

## Broken or not right

- **The arm goes the wrong way in y, and its controller does not know.** Asked for +20 mm in y (the robot's left, toward the tray), the tool went about 20 mm to the robot's right, toward the bin, while the controller reported y +19.8 mm and shoulder pan +2.56 deg. The pictures show the whole arm turning clockwise about the base, so the shoulder pan joint looks like it turns opposite to its report. It could also be the controller's y direction. Only the integrator (Northline Automation) can find out which and fix it. The integrator's notes list no known issues at handover, so this is new or was missed.
  - **Reported fixed on 2026-12-20** by the integrator (Northline), the sideways direction set backwards on the controller. The second arm check, from the start, showed +y going toward the tray in both views, and -y back toward the bin. The controller's reported joint change for +20 mm in y is the same as before the fix (shoulder pan -197.73 to -195.17 deg), so the fix shows only in the pictures.
  - Before the fix: no `clear_tray` and no hand moves. `clear_tray` was taught by the integrator. Whether its taught positions were affected by the fault was not known, and the rehearsal below was the first run since.
- **`clear_tray` left the orange cube in the tray (2026-12-20, 13:56).** The rehearsal logged five picks and five placements, and the program reported `DONE 5/5`. The orange cube did not move from its place at the start, so no pick reached it. The red, green and yellow cubes and very likely the dark blue cylinder went into the bin; the dark blue cylinder is hard to see on the bin floor and was not clearly seen at the end. Why the orange cube was missed is not known. Either the taught positions do not match where the parts lie, or a pick closed on nothing. The program does not look, so its report cannot show which. Next: the integrator checks the taught pick positions against where the parts lie, and whether the gripper closes on a part at each pick. Then one more rehearsal.
- **An unexplained 2.5 mm sideways settle (2026-12-20, 13:48 to 13:50).** Between the 13:48:55 stills and the first status after the up move, the tool went from y -2.5 to y 0.0. The agent sent no sideways command. Either the arm was still settling toward its ready pose, or a jog moves to a stored target rather than the measured pose. The integrator should say which. It has been steady since.
- cam2 cannot see the tray's floor, and sees only part of the bin's inside (see Cameras). For the everything-into-the-bin job, cam1 is the view that decides. Moving a camera on this cell is the integrator's work, not the operator's.
- Something unknown listens on 21102 (see above).

## Questions still open

1. Answered by the operator on 2026-12-20: on move 3 (about 13:14:53, `jog --dy 20`) the tool went toward the bin.
2. For the integrator: the sideways fault is fixed in the pictures, but a +y jog reports the same shoulder pan change as before the fix. What exactly was changed, and does it touch `clear_tray`'s taught positions?
3. What listens on 127.0.0.1:21102? (For the integrator.)
4. For the integrator: where are `clear_tray`'s taught pick positions, and why did none reach the orange cube? Did the gripper close on a part at each of the five picks? How many parts was it taught, and where in the tray? The parts were loaded loose, at different angles, and the program does not look.
5. Does the grey outline under the bin mark where the bin belongs?
6. Is the workspace as written above? The operator has not confirmed it.
7. For the operator: did anyone command or press anything at the cell between 13:48:55 and 13:50:15, when the tool moved 2.5 mm toward the tray with no command from the agent?
8. For the operator: where is the dark blue cylinder now? It was not clearly seen at the end of the rehearsal.
- Answered: the site keeps no receipt of its own for this job yet (operator, 2026-12-20).

## Still owed

- Integrator (Northline): find out why `clear_tray` left the orange cube in the tray (see "Broken or not right").
- One more rehearsal after that, with the operator at the stop, followed by the bad case again. The first rehearsal's run already gave a bad case (frame 33), caught as not delivered.
- Running by itself has not been set up. Nothing is scheduled on this computer for this station. The operator has not asked for it yet.
