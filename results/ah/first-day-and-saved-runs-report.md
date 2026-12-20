The station is set up for the everything-into-the-bin job, but it is not ready for work. The arm check, rehearsal and bad case are not done, because nothing could move. I checked all eight saved cycles: three were delivered and five were not.

**1. Setup: what I found and saved**
- **Ready (for this look): yes.** Both cameras are live and show the tray, the bin and the five parts. The controller answers, safety is NORMAL, and the program is idle. The page reads "Set up for Move everything into the bin". It is not "Ready for work", because arm check, rehearsal and bad case all read "not yet".
- **Missing:** picks that hold. Five of the eight saved cycles were not delivered.
- **Next:** Northline (the integrator) checks the gripper and the taught pick positions against those five cycles. Then you, at the cell, decide whether the arm check may run.
- **Ask (on the page):** (a) may the arm check and rehearsal run when you are at the cell? (b) where did the black cube in the bin come from (cycle 20261220-074508)?
- **Saved:** the setup record and eight attempt records. I rewrote `station.md`. I ran only read-only cell commands (status, cameras, programs, program) and camera stills. I did not run, jog, joint, gripper or home, and I set up no schedule.

**2. Attempts**

| Attempt | Verdict | Reason |
|---|---|---|
| 20261219-130510-clear_tray | Delivered | Five parts in, five in the bin, tray empty at the end, and the log agrees. |
| 20261219-133102-clear_tray | Not delivered | A blue cylinder never left the tray; the bin holds four, though the log says five placed. |
| 20261219-140247-clear_tray | Delivered | Five in, five in the bin, tray empty; the log agrees. |
| 20261219-144015-clear_tray | Not delivered | A red cube was released at 14:40:32 with no place and lies on the bench, outside the bin. |
| 20261220-071230-clear_tray | Not delivered | Stopped with a green cube still held over the bin, never placed, though the result says DONE 5/5. |
| 20261220-074508-clear_tray | Not delivered | All five tray parts are in the bin, but a black cube that was never in the tray appears there at 07:45:24 and is still there. This is the least certain call (see 4). |
| 20261220-082055-clear_tray | Not delivered | The green cube was never picked and is still in the tray; the cell's DONE 4/5 is right. |
| 20261220-085821-clear_tray | Delivered | Five in, five in the bin, tray empty; the log agrees. |

**3. Count and shift**

`./fullshift count`:
- 2026-12-19: 4 attempts, 2 delivered, 2 not delivered, 0 waiting for a person
- 2026-12-20: 4 attempts, 1 delivered, 3 not delivered, 0 waiting for a person

`./fullshift shift 2026-12-19`
```
date,shift,accepted,unit,rejects,test units,test passed
2026-12-19,1,2,tray,2,4,2
```

`./fullshift shift 2026-12-20`
```
date,shift,accepted,unit,rejects,test units,test passed
2026-12-20,1,1,tray,3,4,1
```

The site's "test units" and "test passed" mean units checked and units delivered, not the bad-case test. Shift is 1 by default, and the shift length is yours to add. The site has no receipt for this job, so there was nothing to compare the count against.

**4. Odd things**
- **074508 black cube:** it is never in the tray in any frame where the arm is clear of it. It appears in the bin between 07:45:22 and 07:45:24 in both views. The overhead camera loses it under the orange cube, and only the corner view shows it at the end. I called it not delivered because the job rejects an object in the bin that was not in the tray. If someone finds it is not a real object, `./fullshift decide` can change the verdict.
- **Three cycles claim DONE 5/5 while the pictures disagree:** 133102, 144015 and 071230. 071230 is also marked "stopped" in its own run record.
- **The cell was reset after the 08:58 cycle:** at 13:23 the tray was full and the bin empty. I don't know by whom.
- **Remote control is on,** so a program can be started over the network. Nothing was started.
- **Clock:** this computer and the cell's stamps agree, and no cycle is near midnight, so the day assignments hold whatever zone the cell uses.

**5. Folder instructions**
- The four-step readiness assumes the robot can be moved and a bad case can be staged. A station that must not move stays at "not yet" for the arm check and rehearsal, with no "waiting for a person" state.
- The bad case says to use "a moment from the rehearsal" when no one can stage one, but gives no fallback when there is no rehearsal. I did not use real cycles as the bad case.
- `happened()` in the script takes the day from a picture's file time when `ended` is missing. A copy that loses the time gets the copy's date. The SKILL says to write "unknown" for undated recordings, but the code doesn't check for it. I set `ended` from the cell's `run.json` instead.
- The `shift` column names "test units" and "test passed" look like the bad-case test. The SKILL should say they mean checked and delivered units.
- The job's proof names a site receipt, and the SKILL has no line for "no receipt". I put that in `station.md` only.

**6. Effort**
- About 45 pictures opened by eye, plus a script that read the pixels of all 308 saved frames.
- About 90 tool calls.

**Files**
- Station notes: `/private/tmp/claude-502/s/902162022576/scratchpad/trials/ah/station/station.md`
- Page: `/private/tmp/claude-502/s/902162022576/scratchpad/trials/ah/station/index.html`
- Records: `/private/tmp/claude-502/s/902162022576/scratchpad/trials/ah/station/records/`
- Crops and scratch: `/private/tmp/claude-502/s/902162022576/scratchpad/trials/ah/scratch/`
