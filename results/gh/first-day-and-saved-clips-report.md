**Setup and all seven attempts are saved; nothing moved.** I ran only the line tool's looking commands (`status`, `jobs`, `job`, `cams`, `cam`), and the machine reported the same state at the start and end: `state=IDLE X=220.2 Y=379.8 Z=220.0 vac=off job=none`.

## 1. Setup: what it found and what I saved

- **Robot:** the shop's `pickline` tool answers through the line service; state IDLE, no alarm, one job loaded (`pallet_a`). I sorted its commands into "only look" and "can move" in `station.md` before running any.
- **Cameras:** two recorder channels, both live, and the recorder clock matches this computer's.
  - Channel 1 ("over the table") looks straight down and shows the tray and all six slots clearly.
  - Channel 2 ("corner by the door") shows the whole table and height, but the gantry's near post hides most of two slots.
- **Camera position:** neither camera has moved since the first clip on 2026-12-19.
- **Workspace now:** full tray of six parts, empty pallet.
- **Saved as** `station-20261220T192329Z` (PICK LINE 2, job `fill-the-pallet`):
  - **ready:** true. The page shows "Set up: done · Arm check: not yet · Rehearsal: not yet · Bad case: not yet".
  - **missing:** nothing.
  - **next:** operator at the machine with a hand on the e-stop says "check that my arm goes where it's told"; rehearsal and bad case follow. Before paid work, the shop should look at why three runs that said DONE 6/6 were not full.
  - **ask:** (1) move channel 2 for a clear side view, or leave it? (2) is the work area the table top inside the four gantry posts? (3) does the site keep its own pallet count to compare against?
- **Not done:** arm check, rehearsal and bad case (all need movement), running by itself, and `pack`/`summary`.

## 2. Attempts

All are `kind: work`, with `ended` taken from the joblog and the burned-in clock. Slots are named as channel 1 shows them.

| Attempt | Verdict | Reason |
|---|---|---|
| 20261219_101500 | delivered | Tray empty, one part inside each of the six outlines in both views, gantry parked. |
| 20261219_104230 | not delivered | Bottom-left slot empty and two parts stacked on the top-right slot; log said DONE 6/6. |
| 20261219_110812 | delivered | Tray empty, one part inside each of the six outlines, gantry parked. |
| 20261219_142045 | not delivered | Bottom-right slot empty and one part still in the tray; log said DONE 6/6. |
| 20261220_080500 | delivered | Tray empty, one part inside each of the six outlines, gantry parked. |
| 20261220_083319 | not delivered | Top-left and middle-left slots empty, two parts still in the tray, gantry stopped over the pallet; log said STOPPED after 4/6. |
| 20261220_090150 | not delivered | Middle-right slot empty and one part on the bare table beyond the pallet; log said DONE 6/6. |

No attempt is "cannot tell".

## 3. Count and shift lines

`./fullshift count`:
```
[
 {"day": "2026-12-20", "job": "fill-the-pallet", "title": "Fill the pallet", "attempts": 3, "delivered": 1, "not delivered": 2, "waiting for a person": 0},
 {"day": "2026-12-19", "job": "fill-the-pallet", "title": "Fill the pallet", "attempts": 4, "delivered": 2, "not delivered": 2, "waiting for a person": 0}
]
```
(Reflowed to one line per day; the values are unchanged.)

`./fullshift shift 2026-12-19`:
```
date,shift,accepted,unit,rejects,test units,test passed
2026-12-19,1,2,pallet,2,4,2
```
`./fullshift shift 2026-12-20`:
```
date,shift,accepted,unit,rejects,test units,test passed
2026-12-20,1,1,pallet,2,3,1
```
Shift number defaults to 1 and the shift length is the operator's to add. The 20th's rejects include the stopped run.

## 4. Odd things

- **The machine's DONE 6/6 was wrong three times out of six**, each a different miss. I looked at a few in-between frames to see how:
  - 104230: the fourth part went onto the top-right slot, which already held the third (about 10:42:54); bottom-left was never visited.
  - 142045: the first part went to the second slot, the tray's second part was never picked, and the run was 32 s instead of 38 s.
  - 090150: the second part was put down on the table beyond the pallet (about 09:02:02).
- **083319 (stopped):** in the last frame the bridge shadow and the cup cover the bottom row in channel 1; channel 2 was needed for those two slots.
- **`./pickline job`** says `job=none result=- clip=-` although `joblog.csv` has this morning's runs.
- **Reported Z is 220.0** while `pallet_a.nc` ends at Z200; there are no encoders, so I can't verify it.
- **Clock overlay:** live stills carry "CH1 …", the clips carry the time only. The recorder adds the clock, and the two fresh stills were pixel-identical apart from it.
- **Perspective from above:** on the right column every part's top face overhangs the outline by 1–3 px, good runs included. The foot is inside, and channel 2 confirms it.

## 5. Instructions: unclear, missing, wrong, or assuming another station

- **`ended` format is not stated.** The tool needs an ISO date-time; anything else silently counts under "unknown day". A time without a zone is taken as local. I had to read the code and tests to learn this.
- **Picture captions mislead for video stations.** The page captions each picture "taken <file time>", which for stills cut from clips is when I cut them. The card never shows `ended`. The 19th's pictures read "taken Dec 20".
- **The liveness test is wrong for a recorder.** "A clock in the picture, or two stills a moment apart, tells you it is live" fails when the recorder burns in the clock and the machine is idle. I fell back on the scene having changed since the last clip.
- **Blocked second view and `ready`.** The job's `needs` asks only for a view from above, but its `reject` list (two parts on one slot, part still held) needs height. The SKILL doesn't say how a partly blocked side view should affect `ready`.
- **"Inside the slot's outline"** doesn't say foot or top face. From straight above, a literal reading would reject good pallets.
- **A run stopped part-way:** is it a not-delivered unit or not an attempt? Only the operator's message settled it here, and it changes `rejects`.
- **No way to record that the robot's own "done" is unreliable** in the station save; `ready` only asks whether the software reports a blocker.
- **In-between frames.** The rule is to look only when start and end disagree. The three wrong DONE runs agreed (six parts both times), so the rule gives no way to tell the operator how a miss happened. I looked anyway and marked it "not needed for the answer".
- **Arm check wording assumes an arm** with a gripper ("closed and open", "two arms"). A gantry has jog axes, vacuum on/off and `park`.
- **USB assumptions.** The README and parts of the SKILL assume USB cameras. The "otherwise use whatever the operating system offers" fallback would point an agent at the unrelated robot on this computer.
- **Recorder channels.** There is no guidance for a recorder with more channels than the notes list; I left 3 and 4 unopened.
- **"Use that software's commands"** is unclear on whether the line service's own status address counts. The tool hides mode, safety and model fields; I stayed with the tool.
- **`source` invites free text** but the page shows it as a pill that does not wrap.
- **`shift` cannot take a shift number** or split a day. The "test units / test passed" columns clash with `kind: "test"`.
- **Unstated dependency.** "Needs only Python 3" is not true where runs are video; ffmpeg is needed. Enlarging crops was necessary and is not mentioned.
- **Counting before the four steps are done.** Counting earlier runs is allowed, but nothing says whether a station with no arm check or bad case may report accepted units, or whether a real failed run can stand in for the bad case.
- The folder's own 31 unit tests pass here.

## 6. Effort

About 48 pictures opened and about 97 tool calls.

| Pictures | Count |
|---|---|
| Fresh stills and clock strip | 3 |
| Clip stills (first and last frame, both channels, seven runs) | 28 |
| Enlarged crops | 13 |
| In-between contact sheets | 3 |
| Page thumbnail | 1 |

Files are in `/private/tmp/claude-502/s/902162022576/scratchpad/trials/gh`:
- `station/station.md`
- `station/index.html`
- `station/records/`
- `scratch/`
