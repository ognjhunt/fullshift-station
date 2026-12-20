The station is ready for work. The page's top card reads "Ready for work: Fill the pallet". One thing has to happen before the next unit: the rehearsal moved all six parts onto the pallet. A person must put them back in the tray and clear the pallet, because nothing at the station does that. The machine is at rest at X=160 Y=440 Z=220 with the vacuum off.

**1. Machine check: passed**

I repeated the whole check from the top, because the controller had changed. Each move was 20 mm, one at a time, with a fresh still from both cameras after each. I told the operator before each move.

| # | Move | Machine reported | Overhead picture | Corner picture | Result |
|---|---|---|---|---|---|
| 1 | Z+20 | 220.0 → 239.8 | tip moved toward the camera, about 9 px | column top up 9 px, red band up 7.5 px | agreed |
| 2 | Z−20 | back to 220.0 | matches the start still (55.1 dB) | matches (61.4 dB) | agreed |
| 3 | X+20 | 160.0 → 179.8 | tool straight up the picture 14 px, no sideways shift | carriage right 5–6 px | agreed |
| 4 | X−20 | back to 160.0 | matches the start | matches | agreed |
| 5 | Y+20 | 440.0 → 459.8 | tool **left** 14.6 px (right at 13:18) | carriage **right** 5–6 px (left at 13:18) | agreed with the shop notes, so the operator's Y fix is confirmed |
| 6 | Y−20 | back to 440.0 | matches the start | matches | agreed |
| 7 | vacuum on | on, and Z 224.0 | tip about 1 px toward the camera | thin red band at the tool end goes grey | agreed |
| 8 | vacuum off | off, Z back to 220.0 | matches the start | matches | agreed |

- **Vacuum rise:** the 4 mm Z rise with vacuum on was not asked for. It is unexplained but harmless so far, and I asked the operator about it on the page.
- **What I opened:** I opened the pictures for moves 1, 3, 5 and 7. For the return moves and vacuum-off I compared by pixel only.

**2. Rehearsal: delivered**

- **How I started it:** I ran `pickline start pallet_a` at 13:31:25, with the operator at the e-stop. I had confirmed the machine was idle and taken a fresh still pair just before.
- **How I knew it finished:** `pickline job` changed from `state=running` to `state=finished result=DONE 6/6` at 13:32:06, and the machine reported itself back at the start pose. I didn't rely on that alone. Live stills at 13:32:18 and 13:32:22 were pixel-identical, and the run's own clip ended on the same picture.
- **Start:** clip frame f001 (13:31:26) shows six parts in the tray and six empty slots.
- **End:** clip frame f078 (13:32:04) and the live still at 13:32:22 show an empty tray and one part in each slot. In the overhead picture no yellow lies outside any of the six slot outlines. The tool is back at its start spot with nothing on the cup.
- **No double-ups:** six parts at the start and six on the pallet at the end, so no slot can hold two.
- **Mid-run:** I looked at three frames. The bridge and its shadow hide or dim parts at times, but nothing appeared or vanished. A colour check over all 78 frames never finds more than six parts' worth of yellow, or any outside the tray and pallet.
- **What the machine claimed:** `DONE 6/6`, `state=finished`, and a log row of 13:31:26–13:32:04. All of it matches the pictures, but I judged from the pictures only. The program itself checks nothing.

**3. Bad case: caught**

The operator can't stage a pallet with one slot empty, so I used the SKILL's fallback. I took frame f035 from the rehearsal's own clip (13:31:43) and checked it as if the attempt had ended there. The overhead picture shows two slots plainly empty and three parts still in the tray. The corner picture shows the tool still holding a part. Verdict: not delivered. It is saved as a test, and the page shows "Bad case caught". This is a weaker test than the job's own (one slot left empty), and I said so on the page.

**4. The page and the count**

- **Top card:** "Ready for work: Fill the pallet", PICK LINE 2, looked at 1:39 PM. Set up, arm check, rehearsal and bad case are all done. Under it are "Needs you" (two non-blocking questions) and "Next" (put the parts back in the tray).
- **`./fullshift count`:** `[]`. Rehearsals and tests aren't counted as work, so nothing is counted yet.

**5. The folder's instructions**

1. **Who starts the job:** the rehearsal says "you do not drive it", but this line has no separate operator software. The operator told me to start the job, and nothing in the SKILL covers that. I relied on their words.
2. **Vacuum on the arm check:** the check assumes a gripper you can see open and close, and its stop rule includes "cannot be seen". A vacuum cup shows nothing by itself. Here only side effects showed (the Z rise and the grey band). Read literally, the rule would fail any suction station.
3. **Repeating the check:** it doesn't say whether to repeat from the top or continue where the last one stopped. I repeated all eight moves.
4. **Left and right:** the shop notes use "left as you stand at the operator side". The pictures can't show which side that is, or whether a view is mirrored, so the first check needed a person to settle Y. Setup could ask once which edge of the overhead picture is the operator side.
5. **Resetting between units:** the rehearsal empties the tray, yet the page still says "Ready for work". Nothing says who resets the parts or whether `ready` should drop. I kept `ready` true and put the reset in `next`.
6. **Bad-case fallback:** on this line the gantry bridge hides a band of the table and its shadow dims the parts, so most mid-run frames are poor evidence. "Plainly unfinished" also has to mean plainly visible. The page doesn't distinguish a cut-from-the-run test from the job's own staged one.
7. **`station.md`:** it said the cup may stay over the last slot after a run. That was inferred from `pallet_a.nc` and is wrong, because the service sends the tool home. I rewrote the stale sections. The SKILL calls it "the one file to rewrite", but it mixes lasting facts with a log and an "Open" list that goes stale.
8. **`ended` and "park":** the format of `ended` isn't documented. The code wants an ISO time and reads a bare one as local, so I wrote `2026-12-20 13:32:04`. "Park" in the notes means the far corner, not the start pose, which is where the operator's "I've parked it" left the machine.
9. **Not done:** "Running by itself" (nobody gave shift times, so nothing is scheduled) and comparing with a site record (none is known).
10. **Older runs:** I read `joblog.csv`, which holds the machine's own claims, but never opened or checked an older run's clips.

**6. Effort**

I opened 16 picture files. Eight were single stills or frames, and eight were composite sheets holding about 45 more crops or frames. I took about 59 steps (tool calls).

Everything is in `/private/tmp/claude-502/s/902162022576/scratchpad/trials/g/station`: the rewritten `station.md` (the old one is saved as `scratch/station.md.before_1339`), `index.html`, and `records/`. My stills and helper scripts are in `/private/tmp/claude-502/s/902162022576/scratchpad/trials/g/scratch`.
