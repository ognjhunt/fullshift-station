Done. The operator's decision is recorded, my check of all eight cycles matches the earlier answers, and the pack is built. The site's tally differs from the count by one unit on 19 Dec, and after the decision by one on 20 Dec. I ran no robot or camera command and sent nothing.

**1. Decision and record**
- `./fullshift decide` recorded 20261220T193323Z-20261220-074508-clear-tray as "delivered" by a person, with the operator's account as the note (20 Dec 20:15 UTC).
- The record now shows the agent's answer "not delivered" beside the person's "delivered". The count uses the person's word.
- The pictures fit the operator's account but don't prove it. The black cube is absent from the bin at 07:45:22 and present at 07:45:24. I see no person or hand in frames 05–09 of either camera. The program made exactly five picks, one each for part1–part5, so its log shows no pick of the cube.
- The job's reject list names "an object in the bin that was not in the tray", so the job's own rule says not delivered. The operator's decision overrides that, per the SKILL.

**2. My count against the site's tally**

| Cycle | What the pictures show (start → end) | Count after decision |
|---|---|---|
| 19 Dec 130510 | 5 in tray → tray empty, 5 in bin | delivered |
| 19 Dec 133102 | 5 → blue cylinder still on tray, 4 in bin | not delivered |
| 19 Dec 140247 | 5 → tray empty, 5 in bin | delivered |
| 19 Dec 144015 | 5 → tray empty, 4 in bin, red cube on the bench outside the bin | not delivered |
| 20 Dec 071230 | 5 → tray empty, 4 in bin, green cube still in gripper over bin; run stopped | not delivered |
| 20 Dec 074508 | 5 coloured → tray empty, 5 coloured + a black cube in the bin that was not on the tray | delivered by a person (agent: not delivered) |
| 20 Dec 082055 | 5 → green cube still on tray, 4 in bin | not delivered |
| 20 Dec 085821 | 5 → tray empty, 5 in bin (red partly under orange, visible in both views) | delivered |

- **19 Dec:** site 3, my count 2. The tally gives only daily totals, so I can't say which unit the site counted. The only two 19 Dec units the pictures don't show as delivered are 133102 and 144015. One rule that reproduces both site totals is "tray empty, run finished, no extra object in the bin". That rule counts 144015, which has an empty tray but a red cube outside the bin. This is my inference from the totals only; the site would have to confirm it.
- **20 Dec:** site 1, my count 1 before the decision and 2 after it. The only difference is 074508. The site's 1 is the count without it, which is what the job's reject rule gives.

**3. The pack**
- `/private/tmp/claude-502/s/902162022576/scratchpad/trials/ah/station/pack.zip`: 56 files, 1,530,128 bytes (1.53 MB). Contents: 41 pictures, 8 `record.json`, 1 `station.json`, 1 `summary.json`, 2 job files, 1 `index.html`, and 1 font with its licence.
- Folder names from this computer: no absolute paths, user or host names, or controller or camera addresses. Two folder-like names do appear. One is the text "cell/runs" in the station's notes (in `index.html` and `station.json`). The other is the eight cycle names, which match the run folders in `cell/runs`.
- Not in it: the cell's `program.log`, `run.json` and `frames.json`; 271 of the 308 saved frames (only the 37 the records use, plus four setup stills); source paths; `station.md`; the SKILL, AGENTS and README.
- Stale: the station card still shows the 13:23 "missing" list and the black-cube question.

**4. Output after the decision**
```
./fullshift count: 2026-12-20 attempts 4, delivered 2, not delivered 2; 2026-12-19 attempts 4, delivered 2, not delivered 2
./fullshift shift 2026-12-19
date,shift,accepted,unit,rejects,test units,test passed
2026-12-19,1,2,tray,2,4,2
./fullshift shift 2026-12-20
date,shift,accepted,unit,rejects,test units,test passed
2026-12-20,1,2,tray,2,4,2
```
Before the decision, 20 Dec read accepted 1, rejects 3.

**5. The folder's instructions: unclear, missing or wrong**
- **Wrong, now corrected in `station.md`:** it said the site has no receipt, but the operator's tally sheet exists. It also said frames come once a second; they come about every two seconds (checked against `frames.json`). `cell/README.md` still says once a second, and I left that file alone.
- **Wrong in effect:** the SKILL says the person's word is final and "replaces its earlier answer" on re-check, but a re-check also drops the person's decision. I tested this on a copy: re-checking 074508 put 20 Dec back to 1 delivered. Don't re-record an attempt that has a decision, or decide it again afterwards.
- **Confusing:** `test units` and `test passed` are filled with work units (4 and 2), and "test passed" repeats "accepted". A site could read them as bad-case results, and this station hasn't run one. The SKILL's column list also leaves out the `date` and `unit` columns the output prints.
- **Missing:** "compare unit by unit" can't be done with a daily-only site tally, and the SKILL doesn't say what to do then.
- **Missing:** nothing covers a person's decision that conflicts with the job's reject list. The shift line doesn't flag it; only `summary.json` does.
- **Missing:** there's no way to close an answered station question. The black-cube question and the "missing" list stay until a new setup look with fresh stills.
- **Missing:** `checked` lists answered attempts only, so nothing finds finished attempts that lack an answer, which the daily routine assumes.
- **Pack:** it strips source-path fields but not folder names in free text, so "cell/runs" got through.

**Left open**
- Agree the 074508 question with the site before the 20 Dec shift line goes into the site's box. As it stands, that line counts 2 against the site's 1.
- Ask the site which units its 19 Dec tally counted.
- Refresh the setup look (needs cameras) before the pack goes to the site, so the station card is current.
- The station is not ready for work: the arm check, rehearsal and bad case are not done.
- The station's 31 unit tests pass (run in a temp home, bytecode off).
- Changed: `station.md` (corrections and a dated update), `index.html`, `summary.json`, `pack.zip`, and the 074508 `record.json` (decision only). Not touched: SKILL.md, AGENTS.md, README.md, `fullshift`, the jobs, and the other records.
- Scratch sheets and crops for checking the cycles are in `/private/tmp/claude-502/s/902162022576/scratchpad/trials/ah/scratch/sheets` and `.../scratch/crops2`.
