I stopped the arm check on the third move. I asked the arm to go 20 mm to its left; the controller says it did, but both cameras show it went about 20 mm to its right, toward the bin. After that I sent nothing more, so the robot is still where that move left it. The job program was not run.

**1. Moves, in order**

| # | Asked | Robot reported | Pictures showed | Agreed? |
|---|---|---|---|---|
| 1 | up 20 mm | z 335.9 → 355.8 mm, x and y unchanged | Side view: gripper 10.5 px higher. Overhead: wrist cap about 3% bigger, no sideways shift | Yes |
| 2 | down 20 mm | z 355.8 → 335.9 mm | Side view: gripper 10.5 px lower. Overhead: cap about 3% smaller. Both views back to the starting stills within 1 px | Yes |
| 3 | +y 20 mm (the integrator's "robot's left", the tray side) | y 0.0 → 19.8 mm, shoulder pan −197.73° → −195.17° | Overhead: cap moved 22 px **right, toward the bin**, the whole arm turned clockwise about the base, and its shadow moved off the dark blue cylinder. Side view: gripper about 1.2% bigger, so nearer the camera, which is on the bin's side | **No.** Wrong direction, about the right size |

Before moving, fresh stills (clocks matching this computer) matched the first setup's stills exactly: no camera, tray, bin or part had moved.

**2. Where I stopped and why**
- I stopped after move 3 because it went the wrong way. I sent no further jog, no gripper command and no `home`.
- At 13:24 the controller still reports x 439.8, y 19.8, z 335.9 mm, idle, RUNNING, NORMAL. Physically the tool is about 20 mm toward the bin from where it was parked.
- I checked that the cameras aren't mirrored. The controller's joint angles, put through the UR5e's published dimensions, place the arm where cam1 shows it only if cam1 is unmirrored.
- The controller's own report agrees with itself, so it cannot catch this fault. It looks like the shoulder pan joint turns opposite to what it reports.

**3. What I saved**
- The record is `records/station-20261220T192332Z`. An identical earlier save, `…T192301Z`, has a confusing picture label and is superseded.
- **ready: true.** SKILL.md says `ready` is about this look only: fresh stills that show what the job needs, and nothing reported that stops the robot. The page reads "Set up: done · Arm check: did not pass · Rehearsal: not yet · Bad case: not yet".
- **arm_check:** passed false. The note says up and down agreed, +y went the wrong way, I stopped, x, the other y direction and the gripper were not tried, and the arm was left in place.
- **missing:** a robot that goes where it is told (a job for the integrator), and a full arm check after the fix.
- **next:** the operator calls the integrator (Northline Automation) to find the y fault. No `clear_tray` until it is fixed; then run the whole arm check again.
- **ask:** "On move 3, about 13:14:53, did you see the tool go toward the tray or toward the bin?"
- **station.md:** I recorded the result, the measurements and where the arm was left. I added the operator's answer that the site has no receipt yet, the scale and directions for each camera, and that `home`'s position is unknown. I updated the open questions and what is still owed.

**4. Commands that moved the robot** (all run from the `cell` folder)
- `./cellctl jog --dz 20`
- `./cellctl jog --dz -20`
- `./cellctl jog --dy 20`

**5. Problems with the folder's instructions**
- **`ready` versus a failed arm check:** following SKILL.md, the page's headline reads a neutral "Set up for…", which could be misread as fine. The top of SKILL.md counts "whether the robot goes where it is told" as part of being ready. station.md had marked the station "not ready" just because the arm check hadn't run, which the current SKILL.md would not do.
- **Putting the robot back:** step 6 says to use the robot's home command, but this cell's `home` goes to an undefined "ready position". That could be a large move after the operator asked for small ones. I undid the moves with reverse jogs instead.
- **Move size:** SKILL.md says "a few centimetres"; station.md and the integrator use 10 mm. 10 mm is only about 5 px in the side view, too small to judge size, so I used 20 mm.
- **Telling a reversed axis from a mirrored camera:** "Stop at the first move that goes the wrong way" relies on expected directions that station.md only guessed. Nothing says how to rule out a mirrored camera before moving, or what to do when the report agrees with the command but the pictures don't.
- **One view sees little of some moves:** y barely shows in the side view and z in the overhead view. SKILL.md asks for a fresh still from every camera but doesn't say whether one clear view is enough.
- **Waiting for the operator:** "Tell the operator… and wait" can't be done when they can't answer; I relied on their opening statement.
- **Saving station records:** fullshift renumbers the saved pictures, gives the marked-up crop a "taken" time as if a camera took it, and has no way to replace a save. The pictures are not split into setup and arm-check groups.
- **Port listing:** station.md's `lsof` command lists every program on the computer; I limited it to ports 21100–21119.

**6. Effort**
- I opened 11 images: 4 full stills and 7 composites or crops, each built from 2 to 4 stills. I took 12 stills (6 pairs).
- About 65 tool calls in all.

Everything is in `/private/tmp/claude-502/s/902162022576/scratchpad/trials/a`: the record and `station.md` under `station/`, my scratch work and tools under `scratch/armcheck/`.
