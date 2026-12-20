Six of six recorded attempts came out delivered, and the bad-case test came out not delivered, as it must. One caution before the shift line is pasted anywhere: its date is today, the day I checked them, because the recordings carry no date.

No robot was contacted and no camera was opened. I wrote only `station.md` and one job file; `./fullshift` wrote `records/` and `index.html`.

## 1. The job file

`/Users/nijelhunt_1/Desktop/NexArm/fullshift-station/tried/so101-public/station/jobs/pink-brick-into-the-box.json`

```json
{
  "id": "pink-brick-into-the-box",
  "title": "Pink brick into the box",
  "description": "Put the pink lego brick into the transparent box.",
  "unit": "One brick in the box per attempt.",
  "needs": "A gripper that can pick up one lego brick wherever it starts in the workspace and lower it over the wall of the box. A box that is open at the top. One camera looking down that shows the whole workspace and the inside of the box, and one looking across from the side that shows how high the brick and the gripper are.",
  "proof": "At the start the pink brick is in plain view outside the box. At the end the same brick is inside the box, any way round, resting there by itself with the gripper let go and clear of it, and the box still upright. It has to show in both views, because the box is see-through: from above the brick is within the walls, and from the side it is down on the floor of the box. A brick held over the box looks inside it from above, and a brick behind the box looks inside it from the side.",
  "reject": "The brick still held or touched by the gripper. The brick on the table, on the rim of the box, or behind or beside it. Something else put in the box instead of the pink brick. The brick already in the box at the start. The box knocked over.",
  "test": "Stop a recording part-way, while the brick is still on the table or still in the gripper. Best is the moment it is held just above the box. The answer must be not delivered."
}
```

There is no `counted_as`, because I do not know the Fullshift site's word for one unit of this job.

## 2. The attempts and the bad-case test

In every start frame (frame 0), both views show one pink brick on the table outside the box and nothing pink in the box. In every last frame the arm is folded back at rest, gripper closed and empty, clear of the box.

| Attempt | Kind | Verdict | Reason |
|---|---|---|---|
| episode 0 | work | delivered | Last frame 302: the brick is inside the box just behind its front wall (up) and down on the box floor seen through the clear wall (side). |
| episode 1 | work | delivered | Last frame 265: the brick lies flat, studs up, inside the box toward its right-hand end (up) and on the floor at the far end (side). |
| episode 2 | work | delivered | Last frame 229: the brick lies flat in the middle of the box (up) and on its floor (side). |
| episode 3 | work | delivered | Last frame 182: the brick is inside the box by its right-hand wall (up), at floor level and well below the rim (side). |
| episode 4 | work | delivered | Last frame 214: the brick stands upright in the middle of the box (up) and on its floor (side). |
| episode 5 | work | delivered | Last frame 230: the brick rests tilted inside the box, well within its walls (up), at floor level (side). |
| episode 2 cut off at frame 115 | test | not delivered | Half-way through, the side view shows the brick gripped between the jaws in the air and the box empty, though from above it overlaps the box's front edge. |

I looked only at the start and end of each attempt, as SKILL.md says to when they agree. So "delivered" means the brick went from table to box and the arm ended clear; I did not watch the carry, except in episode 2's half-way frame.

## 3. Count and shift line

`./fullshift count`
```
[
 {
  "day": "2026-12-20",
  "job": "pink-brick-into-the-box",
  "title": "Pink brick into the box",
  "attempts": 6,
  "delivered": 6,
  "not delivered": 0,
  "waiting for a person": 0
 }
]
```

`./fullshift shift`
```
date,shift,accepted,rejects,test units,test passed
2026-12-20,1,6,0,6,6
```

- **Date:** 2026-12-20 is the day the stills were cut out of the video. The operator must correct it if the attempts were made on another day.
- **Provenance:** nothing in the recordings ties them to this station, this operator or any day. I took the operator's word that they are their attempts.
- **Station state:** the page shows "Not ready yet" above "6 delivered", because nothing was plugged in and no live look, arm check or rehearsal has happened.
- **Unit column:** absent, because the job has no `counted_as`.

## 4. What I had to work out about the recordings

- **Layout.** The folder's own README describes an older format (v2.1, one file per episode). `meta/info.json` and the files show LeRobot v3.0: one table of frames, one table of episodes, and one AV1 video per camera holding all 50 episodes back to back.
- **What an attempt is.** One episode; "first six" means `episode_index` 0 to 5, at video frames 0–302, 303–568, 569–798, 799–981, 982–1196 and 1197–1427.
- **Finding a frame.** Frame F of episode E is video frame `round(from_timestamp × 30) + F`. I confirmed this three ways:
  - LeRobot's own code says episodes are stored sequentially in one mp4.
  - The frame counts match (11,939 in each video and in the table).
  - The picture jumps exactly at each listed episode start in both videos.
- **Cutting stills.** I decoded from frame 0 and counted, with no seeking. A plain `ffmpeg -vf "select=eq(n\,N)"` gives identical pixels; that command is in `station.md`.
- **Start and end.** First frame and last frame. The joint log shows the arm still and back in its starting pose at the end, and the pictures confirm it, so the last frame serves as the "backed away" picture.
- **The cameras.**
  - `up` is a slanted look-down from the front, not a true overhead.
  - `side` is at table height at the box end and sees into the box only through a ribbed clear wall, so the brick looks pale and doubled there.
  - The brick is salmon pink in `up` and coral red in `side`.
- **Choosing the cut-off.** The gripper reading is about 1 closed and empty, 20–27 open, and 7 closed on the brick. I used that only to pick the half-way frame; the verdict came from the pictures.
- **What is absent.** No date, no success mark, and nothing saying whether a person or a policy steered. The robot is written as `so100_follower`; LeRobot uses one driver for SO-100 and SO-101.
- **What not to run.** From LeRobot's code, `lerobot-find-cameras` opens every camera on the computer, so it must not be used here.

## 5. Problems with the folder's instructions

**It assumes everything attached belongs to the station.**
1. Setup steps 1 and 3 say to list the devices and take a fresh still from each station camera, with no way to tell whose a listed device is. Today's USB list showed two USB cameras and one serial adapter, exactly what this station would look like, and they are the other robot's. Without the operator's warning I would have opened them.
2. "Use the robot software's own camera tool if it has one that leaves the robot alone" is the wrong test: LeRobot's tool leaves the robot alone but opens every camera.

**It has no path for recordings.**
3. "Get pictures from before and after" does not cover runs that are videos: that frames must be cut, which frame is "before" and "after", or that one video can hold many attempts.
4. "The station's own number" for a picture is undefined. I used episode and frame number.
5. "After the robot said it was finished" has no equivalent in LeRobot; the last frame is all there is.
6. The count's day and the page's "taken" caption come from each picture file's modification time. For stills cut from a video that is the cutting time, and there is no field to give the real time or mark it unknown. This puts an unevidenced date into the line meant for the site.
7. The count identifies an attempt by job and label alone. A second recording set's "episode 0" would silently replace this one.
8. `claimed` wants the robot software's words; LeRobot only has a task label, and there is no field for "what it was told". I put the label in `facts`.
9. Nothing says whether an attempt steered by a person through a leader arm counts as the robot doing the job.

**Readiness and work contradict each other.**
10. "Nothing has to be proved before the first attempt" conflicts with "ready for work when the setup is ready, the arm check passed, one real unit was delivered and the bad case was caught". I counted the six as work because the operator asked for a count; the folder does not say which rule wins.
11. Station `pictures` are assumed fresh, so a recordings-only setup has none. I pointed `station.md` at the episode 0 stills in `records/` as the reference view instead.

**The job file and shift line.**
12. Nothing says which job fields are required, or that `id` must equal the file name; if they differ, `shift` silently drops `counted_as`. I learned both by reading the command.
13. Nothing says how to learn the site's word for `counted_as` on a new job.
14. "test units" and "test passed" in the shift line mean units checked and delivered, not the bad-case test, which is not in the line at all.
15. The `shift` column is fixed at 1 while SKILL.md says the shift's length is the operator's to add. It is unclear what the operator should edit.

**Smaller points.**
16. `ask` holds one question and I had five. The station's `ask` is also left out of `summary.json`.
17. The examples are all cubes, towers and an "overhead" camera; a first-time reader has to work out which sentences are general.
18. The frontmatter says "never moves the robot" and the body then describes an arm check that does.
19. My harness also showed me an identical `AGENTS.md` from the parent folder, where "SKILL.md in this folder" would mean a different file. I read only the station's.

## 6. Pictures opened

About 33: 24 full stills (start and end, both views, six attempts), 2 stills for the cut-off, and 7 enlarged crop sheets of frames already opened.

## Left for the operator

1. On which day were episodes 0 to 5 recorded? This is on the page as "Needs you".
2. What does the Fullshift site call one unit of this job?
3. Where does the workspace end?
4. Was a person or a policy steering, and does the site need to know?
5. When plugged in: which camera is `up`, which is `side`, and which port is the arm?

Nothing is scheduled, and episodes 6 to 49 are unchecked.

Files are in `/Users/nijelhunt_1/Desktop/NexArm/fullshift-station/tried/so101-public/station`:
- `jobs/pink-brick-into-the-box.json`
- `station.md`
- `index.html`
- `records/`

Scratch (cut frames, crops, the JSON I handed to `./fullshift`, my scripts) is in `/private/tmp/claude-502/s/902162022576/scratchpad/so101-agent/`.
