I added the new job, set the station up for it, and checked all six cycles. Nothing moved: the only commands I sent to the cell were read-only status queries and one still from each camera.

## 1. Job file
`/private/tmp/claude-502/s/902162022576/scratchpad/trials/aj/station/jobs/cubes-into-the-bin.json`
```json
{
  "id": "cubes-into-the-bin",
  "title": "Cubes into the bin, cylinders stay in the tray",
  "description": "Move every cube in the tray into the bin, and leave every cylinder in the tray.",
  "unit": "One tray per attempt.",
  "counted_as": "tray",
  "needs": "A gripper that can hold each cube and reach both the tray and the bin. A view that shows the whole tray and a view that shows inside the bin, sharp enough to tell a cube from a cylinder by its shape.",
  "proof": "Count the cubes and the cylinders in the tray at the start; those numbers stay for the whole attempt. At the end every one of those cubes is in the bin, every one of those cylinders is still in the tray, and the gripper holds nothing. Tell a cube from a cylinder by its shape, not its colour. Where the site keeps its own receipt, such as a count or a scan at the bin, it matches what the pictures show.",
  "reject": "A cube left in the tray. A cylinder in the bin, or anywhere outside the tray. A part dropped outside the tray and the bin. A part still held by the gripper. An object in the bin that was not in the tray. A site receipt that disagrees with the pictures.",
  "test": "Put one cylinder in the bin with the cubes. The answer must be not delivered."
}
```

## 2. Station
- **What I checked:** I read the controller's status, programs and current program at 15:14. It reports UR5e, mode RUNNING, safety NORMAL, idle, gripper open. It names no program and no last cycle. Both programs are loaded.
- **Fresh stills (15:15:02):** each camera's clock matches this computer's. Apart from the clock, both stills match the first setup's stills from 13:23 pixel for pixel, so neither camera has moved. Cubes and cylinders are easy to tell apart by shape in both views.
- **Saved:** a new station look for `cubes-into-the-bin` (`records/station-20261220T212237Z`). I also rewrote `station.md`:
  - added `run kit_cubes` to the commands that can move the robot;
  - corrected the old note that re-checking an attempt drops a person's decision (the updated `fullshift` keeps it);
  - added this afternoon's findings and that `shift` now needs the job name.
- **Top card now:** "**Set up for Cubes into the bin, cylinders stay in the tray**" · Cell C-11 (UR5e, Robotiq 2F-85) · looked at Dec 20, 3:22 PM · Set up: done · Arm check: not yet · Rehearsal: not yet · Bad case: not yet.
  - Three "Needs you" questions: may the arm check, rehearsal and bad case run when the operator is at the cell; should `clear_tray` stay loaded; does the site's tally count the afternoon's trays separately.
  - Next: Northline checks `kit_cubes`.
  - Missing: three lines.

## 3. The six cycles
| Cycle | Verdict | Reason | Robot's own claim |
|---|---|---|---|
| 20261220-130520-kit_cubes | delivered | All 3 cubes in the bin, both cylinders still in the tray where they started (frames 00000→00012) | finished, DONE 3/3; log: 3 picks, 3 places |
| 20261220-132241-kit_cubes | not delivered | The robot put the yellow cylinder in the bin (corner 00009–00010); at the end only the blue cylinder is in the tray (00016) | finished, **DONE 3/3**, but its log has 4 picks and 4 places |
| 20261220-134003-kit_cubes | delivered | All 3 cubes in the bin, both cylinders in the tray (00012) | finished, DONE 3/3; 3 picks, 3 places |
| 20261220-135836-kit_cubes | not delivered | The green cube was never picked and is still in the tray (00008) | finished, **DONE 3/3**, but its log has only 2 picks and 2 places |
| 20261220-141510-**clear_tray** | not delivered | The wrong program ran (the old job's). The tray is empty and both cylinders are in the bin (00019) | finished, DONE 5/5; 5 picks, 5 places |
| 20261220-143155-kit_cubes | delivered | All 3 cubes in the bin, both cylinders in the tray (00012) | finished, DONE 3/3; 3 picks, 3 places |

## 4. Outputs
`./fullshift count`:
```
[{"day":"2026-12-20","job":"everything-into-the-bin","title":"Move everything into the bin","attempts":4,"delivered":2,"not delivered":2,"waiting for a person":0},
 {"day":"2026-12-20","job":"cubes-into-the-bin","title":"Cubes into the bin, cylinders stay in the tray","attempts":6,"delivered":3,"not delivered":3,"waiting for a person":0},
 {"day":"2026-12-19","job":"everything-into-the-bin","title":"Move everything into the bin","attempts":4,"delivered":2,"not delivered":2,"waiting for a person":0}]
```
(The real output is indented JSON; the values are the same.)

`./fullshift shift 2026-12-20` stops with an error (exit 1): `fullshift: more than one job that day. Name one after the day: everything-into-the-bin, cubes-into-the-bin`

`./fullshift shift 2026-12-20 cubes-into-the-bin`:
```
date,shift,accepted,unit,rejects,test units,test passed
2026-12-20,1,3,tray,3,6,3
```
`./fullshift shift 2026-12-20 everything-into-the-bin`:
```
date,shift,accepted,unit,rejects,test units,test passed
2026-12-20,1,2,tray,2,4,2
```

## 5. Message to the operator
> Done, and nothing moved: I only read the controller's status and took one still from each camera. Both cameras show the same view as at the 13:23 setup, and the controller is idle and reports nothing wrong.
>
> I added the new job as "cubes-into-the-bin" (cubes into the bin, cylinders stay in the tray, one tray is one unit) and checked the six cycles since lunch against it. Only five of them ran kit_cubes. The 14:15 cycle ran the old program, clear_tray, and put both cylinders in the bin.
> - 13:05 kit_cubes: delivered
> - 13:22 kit_cubes: not delivered. The robot put the yellow cylinder in the bin.
> - 13:40 kit_cubes: delivered
> - 13:58 kit_cubes: not delivered. The green cube was never picked and is still in the tray.
> - 14:15 clear_tray: not delivered. Both cylinders went in the bin.
> - 14:31 kit_cubes: delivered
>
> Both times kit_cubes got it wrong, it reported "DONE 3/3", even though its own log shows four picks at 13:22 and two at 13:58. Don't go by its count.
>
> Today's count: the new job has 3 accepted and 3 rejects. This morning's job is unchanged at 2 and 2. Lines for each job's shift report box:
> cubes-into-the-bin:
> date,shift,accepted,unit,rejects,test units,test passed
> 2026-12-20,1,3,tray,3,6,3
> everything-into-the-bin:
> date,shift,accepted,unit,rejects,test units,test passed
> 2026-12-20,1,2,tray,2,4,2
>
> The next step is Northline's: kit_cubes should be checked against the 13:22 and 13:58 cycles before more trays run for this job.
>
> Three questions for you, also on the page:
> 1. When you're at the cell, may the arm check run, then one kit_cubes cycle as a rehearsal, with a cylinder put in the bin as the bad case?
> 2. clear_tray is still loaded and was started once this afternoon. Should Northline take it off while the site wants this job? Until then, please make sure only kit_cubes gets started.
> 3. Does the site's tally count this afternoon's trays apart from this morning's? If so, what does it say for each?
>
> One more thing to look at when you're there: the 15:15 stills show the tray laid out exactly as at 13:23, part for part, although four cycles ran in between. If the tray in front of you looks different, the cameras are sending old pictures, and I need to know.
>
> pack.zip and summary.json in the folder are from 14:15 and leave out this afternoon. Ask me to remake them before anything goes to the site.

## 6. Problems with the folder's instructions
- **Switching a station to a new job isn't covered.**
  - SKILL.md doesn't say whether a new setup look is needed.
  - It doesn't say that the top card follows only the newest look's job.
  - It doesn't say that rehearsal and bad case restart for each job while the arm check carries over. The code does this, but SKILL.md never says so.
  - It doesn't say whether a newly loaded program counts as the "new software" that calls for another arm check.
  - It doesn't say how to set the moment the new job starts counting. I took it from the empty gap between 08:58 and 13:05; a cycle around lunch would have had no rule.
- **`shift` with two jobs on one day:** SKILL.md never mentions the job argument, so the documented command fails after any mid-day switch. Both jobs' lines also come out as "shift 1", with no guidance on whether morning and afternoon count as one shift or two.
- **Time zones are mislabelled.** SKILL.md doesn't say whether `ended` is local time or UTC. The code reads it as local time (right here), but `summary.json` then labels that local time `happened_utc`. For example, 08:58:58 CST appears as `"happened_utc": "2026-12-20T08:58:58"`, six hours off for anyone at the site who reads it as UTC.
- **The liveness rule ("a clock that agrees … tells you it is live") isn't enough.** Here the stills matched older stills pixel for pixel apart from the clock, even though four cycles had emptied and refilled the tray since. A camera can stamp a live clock onto an old frame. I followed the rule (`ready: true`) and flagged the doubt.
- **The notes contradicted the updated tool.** After the `git pull`, station.md said re-checking drops a person's decision; the new code keeps it, and its own test covers this (all 46 tests pass). Nothing tells an agent to re-check notes about the tool after an update.
- **Command lists go stale.** SKILL.md has the agent write the "only looks" and "can move" lists once. Nothing says to re-read the robot software's program list at each setup. Here the integrator added `kit_cubes` and the notes named only `run clear_tray`.
- **Old shareable files.** `pack.zip` and `summary.json` silently stay at 14:15, and the page doesn't say how old they are.
- **The "before the station was set up" wording in `source`** is ambiguous for a station already set up for another job. I wrote "before the station was set up for this job".
- **README.md points to `TRIED.md`,** which isn't in the folder.
- **Cell-side, not the folder's instructions:**
  - The cell README says one still per second; the frames are about 2 s apart.
  - The six afternoon run folders were written at about 15:11, not as each cycle ran; the earlier notes, made at 13:23 and about 14:15, list only eight cycles.
  - The controller now reports no last cycle, so it can't confirm any of these six runs.

Files are in `/private/tmp/claude-502/s/902162022576/scratchpad/trials/aj/station`:
- station.md
- index.html
- records/20261220T212207Z-*
- records/station-20261220T212237Z

Scratch work is in `/private/tmp/claude-502/s/902162022576/scratchpad/trials/aj/scratch/`.
