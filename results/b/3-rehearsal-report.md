**The station is not ready for work.** The rehearsal was not delivered. The robot reported `DONE 5/5`, but the pictures show the five cubes in two towers, one three high and one two high. Nothing is counted.

**1. Setup look (13:19 CST)**
- I read the robot's status (read-only) and took one fresh still from each of cam1, cam2 and cam3. Their clock stamps matched this computer's clock to the second.
- All five cubes sit well inside cam1, none under the hand. Pixel comparison against the 13:09 and 12:47 stills shows no camera has moved.
- I wrote down your answers: the workspace is what cam1 shows, the cubes are 45 mm, and the agent may start the program once. I saved the look as ready with nothing left to ask.
- I did not repeat the arm check. The earlier agent's passed record stands: the controller state and all three views are identical to its last stills. I re-measured four of its stills by image matching. The directions agree, but cam1 moves about 35 px against the note's 45 to 47 px.
- Saved in `/private/tmp/claude-502/s/902162022576/scratchpad/trials/b/station/records/station-20261220T192125Z` and in `/private/tmp/claude-502/s/902162022576/scratchpad/trials/b/station/station.md`. The stills are `/private/tmp/claude-502/s/902162022576/scratchpad/trials/b/scratch/setup-3/cam1.jpg`, `/private/tmp/claude-502/s/902162022576/scratchpad/trials/b/scratch/setup-3/cam2.jpg` and `/private/tmp/claude-502/s/902162022576/scratchpad/trials/b/scratch/setup-3/cam3.jpg`.

**2. Rehearsal**
- **Started:** I ran `cell/cellctl run stack_cubes` once, at 13:22:05. It answered `{"started": "stack_cubes"}` immediately, and the run folder is `/private/tmp/claude-502/s/902162022576/scratchpad/trials/b/cell/runs/20261220-132205-stack_cubes`.
- **Finished:** I polled `cellctl status` every 4 s. The program state went from running to finished at 13:22:30, with the arm back at rest and the gripper open. The run itself lasted 13:22:05 to 13:22:26. A live still taken 25 s later was identical to the run's last frame.
- **Verdict: not delivered.** There were five loose cubes at the start. At the end, cam1, cam2 and cam3 all show two stacks: red on green on blue, and orange on yellow. In cam1 they are 79 px apart with bare bench between them. Nothing is loose, and the gripper is open and away. The job rejects two or more towers.
- **Robot's claim:** `DONE 5/5`. Its log lists only three pick-and-places: cube3 onto cube2, cube1 onto cube3, cube5 onto cube4.
- Record: `/private/tmp/claude-502/s/902162022576/scratchpad/trials/b/station/records/20261220T192801Z-20261220-132205-stack-cubes`.

**3. Bad case**
- Nobody could stage "stop a run with one cube loose", so I used frame 00011 of the rehearsal (13:22:16), checked as if the run had ended there.
- It shows a three-high stack with the gripper at its top, and the orange and yellow cubes loose. The answer is not delivered, so the bad case was caught.
- This is a weaker test than the job's own: two cubes are loose, not one.
- Record: `/private/tmp/claude-502/s/902162022576/scratchpad/trials/b/station/records/20261220T192821Z-20261220-132205-stack-cubes-cut-at-00011`.

**4. The page**
- The top card reads "Set up for Stack all cubes". Its steps line is: Set up: done · Arm check: done · Rehearsal: did not deliver · Bad case: done.
- Under that, "Needs you" asks where `stack_cubes` was taught to find the cubes and whether it is meant to build one tower of all five. "Next" says to ask whoever owns the program, spread the cubes again inside cam1's view, then rehearse once more. "Missing" lists a run that ends in one tower.
- `./fullshift count` prints `[]`.
- I saved a third station look after the rehearsal so the card's "Next" would not go stale. I also re-saved the rehearsal and the test once each to fix wording. The earlier copies stay in `records/` as "no longer counts".
- The cubes are still in the two towers the program left; someone needs to spread them again before another attempt. I touched nothing else: the ten older runs, `SKILL.md`, `AGENTS.md`, `README.md` and `fullshift` are unchanged.

**5. Problems in the folder's instructions**
- The rehearsal step says "You do not drive it", and the intro says the only move an agent asks for is the arm check. Neither covers starting the job program on the operator's word. `station.md` lists `run` only as "never".
- Nothing says how to know a run has finished. Polling `cellctl status` also prints the robot's result string, so its claim is seen before the pictures are judged.
- It is unclear whether another agent's earlier arm check carries into a rehearsal, or for how long. The page carries it forward on its own.
- The bad case can't be staged by an agent, and the fallback doesn't say which moment to use. Here no moment had exactly one loose cube. It also doesn't say whether the bad case still counts when the rehearsal itself failed. The page shows "Bad case: done" beside "Rehearsal: did not deliver".
- Nothing says what to do after a failed rehearsal. The card's Next, Needs you and Missing come only from the latest station look. A Missing list under a "Set up for…" heading also reads oddly, and the `ready` and `missing` fields don't say where a rehearsal finding belongs.
- The attempt-name rule doesn't match the code. SKILL.md says names must be unique, but `fullshift` keys on job, attempt and kind. The instructions don't say how to name a test cut from a rehearsal.
- For `ended`, SKILL.md says to leave it out when the cell saved the pictures, but this cell's `run.json` has its own end time. File times change if a run folder is copied, and the timestamps carry no time zone.
- "Workspace is what cam1 shows" makes the camera requirement true by definition, and a drifting camera would quietly redefine the workspace. A physical boundary, such as marks on the bench, would be sturdier.
- The README and SKILL assume USB cameras and a desk arm: camera permissions, an empty camera list, one tried bench. This cell's cameras and robot are network devices reached through `cellctl`.
- The page keeps the old arm-check note verbatim. It still says "gripper opening against a cube" is untested, which the rehearsal has since shown works.

**6. Effort:** I opened 8 pictures: 3 setup stills, and run frames 00022 from all three cameras plus frame 00011 from cam1 and cam2. About 20 other comparisons were done by pixel-diff script without opening anything. I made roughly 64 tool calls.

**Next:** the person who owns `stack_cubes` should say where it expects the cubes and whether it should build one tower. Then the cubes need re-spreading, and I can rehearse once more. A properly staged one-loose-cube test is still worth doing when someone can set it up.
