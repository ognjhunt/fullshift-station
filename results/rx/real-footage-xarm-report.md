The station is set up as far as the logger allows, and all eight attempts are checked: 5 delivered, 3 not delivered, none waiting. The station itself is **not ready**, because the arm is off and nothing live was checked.

**1. The job file you asked for** (`/private/tmp/claude-502/s/902162022576/scratchpad/trials/rx/station/jobs/white-plate-onto-red-plate.json`)

```json
{
  "id": "white-plate-onto-red-plate",
  "title": "White plate onto red plate",
  "description": "Pick up the white plate, then place it on the red plate.",
  "unit": "One white plate placed on the red plate per attempt.",
  "needs": "A gripper that can close on the rim of a plate and open to let go, and can reach both the white plate and the red plate on the table. One camera in front of the table and one at the side, each showing the red plate and where the white plate starts. A wrist camera helps show whether the gripper still holds the plate.",
  "proof": "At the start there is one white plate on the table, in view, and the red plate is in view. At the end the white plate rests on the red plate, is not held by the gripper, and the gripper has moved up and away from it. The end pictures have to show this from the front and from the side.",
  "reject": "The white plate still on the table, in the air or in the gripper at the end. The white plate on the red plate but tilted or not resting on it. More than one white plate, or no white plate on the table at the start. A recording that stops before the white plate reaches the red plate.",
  "test": "Stop a run while the white plate is still on the table, before it is lifted. The answer must be not delivered."
}
```

**2. Verdicts** (all recorded on 2026-12-17)

| Attempt | Verdict | Reason |
|---|---|---|
| attempt_01 (14:10) | delivered | The plate is on the red plate in the front and side pictures at 6.4 s, the wrist view holds no plate, and it was in the air over the red plate at 3.7 s. |
| attempt_02 (14:11) | not delivered | The recording stops at 3.2 s with the plate still on the table and the gripper at its rim. |
| attempt_03 (14:14) | delivered | The plate is on the red plate at 8.9 s with the arm pulled up and away, and it was carried through the air at 5.1 s. |
| attempt_04 (14:16) | delivered | The side view shows the plate on the red plate at 6.4 s with the gripper gone, and it was held over the red plate at 3.7 s. |
| attempt_05 (14:18) | not delivered | The recording stops at 2.9 s with the plate still on the table and the gripper at its rim. |
| attempt_06 (14:21) | delivered | The plate is on the red plate at 6.6 s with the arm up and clear, and it was held over the red plate at 4.7 s. |
| attempt_07 (14:24) | not delivered | The recording stops at 2.6 s with the plate tilted at the gripper's rim, short of the red plate. |
| attempt_08 (14:27) | delivered | The plate is on the red plate at 6.2 s with the gripper clear, and it was held over the red plate at 3.5 s. |

**3. Outputs**

```
./fullshift count
[{"day": "2026-12-17", "job": "white-plate-onto-red-plate", "title": "White plate onto red plate",
  "attempts": 8, "delivered": 5, "not delivered": 3, "waiting for a person": 0}]

./fullshift shift 2026-12-17 white-plate-onto-red-plate
date,shift,accepted,rejects,test units,test passed
2026-12-17,1,5,3,8,5
```

Shift summary line for the Fullshift site: `2026-12-17,1,5,3,8,5`. There is no unit column because the site's word for one unit is unknown.

**4. What I worked out myself, and what looked odd**

- The logger gives a start time and a picture count, not an end. I took end = start + pictures ÷ 10 s, and noted that in each record's `facts`. Start times have no timezone, so I read them as this computer's clock.
- The folder's file dates (20 Dec) are the copy date, not the work date. I set each cut still's file time to its frame's logger time, so the page shows 17 Dec.
- Every video is 224×224 at 10 fps, and every frame count matches its `attempt.json`. No frame repeats its neighbour or any frame in another attempt.
- Camera labels match what I saw: front looks at the table from the front, side from the side, and wrist moves with the arm.
- **Odd:** the three not-delivered recordings are 2.7–3.3 s long, and all three stop with the gripper at the plate's rim before the plate reaches the red plate. The five delivered ones run 6.3–9.0 s. That pattern could be a time cap, someone pressing stop, or the robot ending the run early. It's worth checking.
- The 224-pixel pictures cannot show whether the gripper is open. The delivered calls rest on where the plate is and whether the wrist view holds a plate.
- The job's proof checks the end state only. I confirmed a lift in each delivered attempt, but the proof does not require one, so a plate pushed onto the red plate would pass. That's your call.

**5. Folder instructions: unclear, missing or wrong**

1. Setup assumes a live robot: a fresh still per camera, then the arm check, rehearsal and bad case. With the arm off none can happen, and nothing says how a recordings-only station should set up or what "ready" means. The template also asks how to list cameras, which the logger folder doesn't cover.
2. `ended` covers a stated end or an undated cut. A logger that gives a start and a count isn't covered.
3. `record` falls back to a picture's file time, and a cut still's file time is the cut day. The SKILL warns about "the day you looked" but not this case.
4. "A run that stopped part-way is finished too" plus the job's test example suggest "not delivered". But step 2 assumes an end picture from after the robot backed away. The rule for a stopped run is not stated in one place. I used "not delivered" and wrote it into the job's rejects.
5. The bad case must come from a staged run or a rehearsal. The SKILL doesn't say whether a recorded failure can stand in. I didn't use one, so that step stays "not yet".
6. The "say it was recorded before the station was set up" rule sits only in the daily section. I missed it on the first save, so it should sit with `source`.
7. The shift columns "test units" and "test passed" are confusing for work counts.
8. A re-check replaces the count, but the earlier card stays on the page, dimmed. The SKILL should say so.

I first saved the answers without the "before the station" source note, and the wrist lines for 02, 05 and 07 claimed something the wrist camera can't show. I re-recorded all eight. The first eight answers remain on the page, marked as no longer counting. The count is the same either way.

**Still open**
- Power the xArm, plug in the cameras, and run a live setup (one fresh still per camera). Then the arm check, a rehearsal and a bad case.
- Operator questions (also on the station card): did someone press stop on attempts 02, 05 and 07, or did the robot's software end them? If the robot kept moving after the logger stopped, those three should be "cannot tell", which would make the shift line 5 accepted, 0 rejects, with 3 waiting for a person. Also, what does the site call one unit?
- I did not set up scheduled runs, and I did not run `pack` or `summary`.
- The folder's 31 unit tests pass (run in a scratch copy).

Files: station notes at `/private/tmp/claude-502/s/902162022576/scratchpad/trials/rx/station/station.md`, and the page at `/private/tmp/claude-502/s/902162022576/scratchpad/trials/rx/station/index.html`. Nothing was connected, moved or read outside the station and logger folders.

**6. Pictures opened:** 17 contact sheets, holding about 300 frames in total, all from the logger's 224-pixel copies. I did not open any full-size frame on its own.
