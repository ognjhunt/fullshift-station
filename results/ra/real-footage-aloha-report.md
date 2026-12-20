**Result: 6 attempts checked, 0 delivered, 6 not delivered, 0 waiting.** Three of them (01, 02, 04) turn on a question only the operator can answer. The recorder was told "open its lid", the job says "take its lid off", and in those runs the lid is popped loose but never leaves the cup. I judged against the job as the operator worded it and left the question on the page.

## 1. Job file

`/private/tmp/claude-502/s/902162022576/scratchpad/trials/ra/station/jobs/take-the-lid-off-the-cup.json`

```json
{
  "id": "take-the-lid-off-the-cup",
  "title": "Take the lid off the cup",
  "description": "Pick up the plastic cup and take its lid off.",
  "unit": "One cup with its lid taken off per attempt.",
  "needs": "Two grippers: one that can lift the cup clear of the table and hold it, and a second that can get the lid off while the cup is held. One view that shows the whole table, and one view from the side or from close by that shows whether the lid is on the cup or clear of it. From straight above a clear lid on a clear cup looks much the same on or off.",
  "proof": "At the start one plastic cup with its lid on is on the table and no gripper is holding it. At the end the cup has been picked up: a gripper holds it clear of the table, or a picture in between shows it lifted and it has been set down standing again. At the end the lid is off: lid and cup are two separate things with a gap between them, the cup's mouth is open, and the lid has come to rest somewhere else, on the table or in the other gripper. A view from the side or from close by has to show that gap.",
  "reject": "A lid still on the cup. A lid that has been loosened, popped up at one side or knocked crooked but is still resting on the cup. A lid caught in the air that has not come to rest. A cup that was never lifted off the table. A cup left lying on the table or dropped. No cup, more than one cup, or a cup without its lid at the start.",
  "test": "Stop a run after the cup has been picked up but while its lid is still on it. The answer must be not delivered."
}
```

`counted_as` is left out because nobody could be asked.

## 2. Attempts

| Attempt | Verdict | Reason |
| --- | --- | --- |
| attempt_01 | not delivered | Cup is picked up by the left gripper, but at the last picture (399) the lid is still lying on the cup, only popped up at one side (between pictures 340 and 350). |
| attempt_02 | not delivered | Same as 01: cup held clear of the table, lid popped up at one side between 340 and 350 and still lying on the cup at 399. |
| attempt_03 | not delivered | Recording is only 120 pictures (2.4 s); at its end the cup still stands on the table with its lid on and neither gripper holds it. |
| attempt_04 | not delivered | Cup is picked up; the lid is pried at about 336, flips up above the cup in 340–344, drops back by 346, and lies loose and crooked on the cup at 399. |
| attempt_05 | not delivered | 120 pictures (2.4 s); cup still on the table with its lid on, right gripper only just touching it. |
| attempt_06 | not delivered | Cup is picked up; the lid stays seated until 392, the pry starts at 394, and the recording stops at 399 with the lid tipped up, still at the cup's mouth and moving. |

- **Source:** every record says it is a saved run from before the station was set up and that a person steered both arms (from the recorder's notes).
- **If "opened" is enough for the site:** 01, 02 and 04 would flip to delivered, 06 would need a person, and 03 and 05 stay not delivered.

## 3. Output

`./fullshift count`
```
[
 {
  "day": "2026-12-16",
  "job": "take-the-lid-off-the-cup",
  "title": "Take the lid off the cup",
  "attempts": 6,
  "delivered": 0,
  "not delivered": 6,
  "waiting for a person": 0
 }
]
```

`./fullshift shift` (nothing on stderr)
```
date,shift,accepted,rejects,test units,test passed
2026-12-16,1,0,6,6,0
```

Shift number 1 is the command's default, and the shift length is the operator's to add.

## 4. Worked out myself, and oddities

Worked out:
- **End of an attempt:** the last picture is `pictures` − 1, and the end time is `started` + `pictures`/50. `attempt.json` has no end time, no outcome and no time zone.
- **`cam_low` is recorded on its side:** the table is at the right edge, and a quarter turn clockwise makes it readable. The records keep it as recorded, with a label.
- **Which view decides the lid:** `cam_high` cannot, because it is a clear lid on a clear cup about 45 pixels across. `cam_left_wrist` is the best view once the left gripper holds the cup, with `cam_low` turned upright for lift height.
- **How the job is done here:** the right gripper tips the cup into the left, the left lifts, and the right pries the lid. The pry comes at 6.7–7.9 s of an 8 s recording.
- **No "backed away" picture exists:** the recorder stops at 8 s with the grippers on the cup.
- **Start and end were not enough:** I needed in-between pictures to tell a popped lid from a seated one and to see 04's lid flip up and land back.
- **Integrity checks:** left and right labels agree with `cam_high`, no camera files are swapped, no recording repeats or excerpts another, and no camera froze.

Odd:
- The task as given ("open its lid") differs from the job ("take its lid off").
- 03 and 05 are 2.4 s although the notes say a fixed 8 s; nothing records why.
- The mp4 files are dated 2026-12-20 13:31–13:38, while `attempt.json` says 2026-12-16. Their encoder tag is Lavf61.7.100 and they carry no creation time, so the dates rest on `attempt.json` alone.
- A white bar lies on the table in every picture and the cup starts at one end of it. I treated it as a placing guide.
- The person steering never appears in a picture.
- I listed and opened no device at all.

## 5. The folder's instructions

- **Recording ends mid-action:** "a picture from after the robot had finished and backed away, usually the last" does not hold for a fixed-length recorder. Nothing says whether that is "not delivered" or "cannot tell". I chose not delivered, by analogy with the job `test` and "a run that stopped part-way is finished too".
- **Writing a job with nobody to ask:** "judge against the job and note the difference" assumes the job file already exists. I wrote it from one sentence, so my reading of "off" decided three units. Only `counted_as` has a "leave it out if nobody knows" rule.
- **Nowhere to put a question about the job itself:** `ask` belongs to a station look or a cannot-tell record. I saved a not-ready station look only to carry it.
- **No "nothing powered, saved runs only" path in setup:** it is unclear whether to save a look, or whether old first pictures may go in `pictures`. I gave none. The page now reads "Not ready yet" above six counted attempts.
- **"Look in between only when start and end disagree … by halving" did not fit:** the objects never changed. What mattered was the state of a small transparent part and a 0.1 s event. Halving on "is the lid on the cup" would say yes at every probe in attempt_04.
- **Assumes software runs the robot:** the arm check ("ask the robot software for one small move") and the rehearsal ("its own state tells you when it has finished") have no meaning where a person steers leader arms and the recorder just stops at 8 s. Only `source` mentions a steering person.
- **Assumes fixed "above" and "side" cameras:**
  - Nothing covers wrist cameras as evidence, a camera recorded sideways (turn it or keep it?), or enlargements.
  - Nothing covers a job that ends with the object still in the gripper; the stacking example teaches "gripper open and moved away".
- **Job file parts:** the SKILL lists seven; the examples and the page also need `title`, and `id` is overridden by the file name.
- **Times:** a zone-less `ended` is read as this computer's local time. The "Pictures used" table in each record shows when I cut the stills (Dec 20), beside an attempt that ended Dec 16.
- **Shift line:**
  - The SKILL says "1 unless the operator says otherwise", but the command takes no shift number.
  - "test units / test passed" clash with the folder's own meaning of "test".
  - Without `counted_as` the `unit` column silently disappears.
- **"Leave a grade unread":** you cannot know a file holds one before opening it. I listed `attempt.json`'s field names first.
- **Two stations on one computer:** the device rule covered cameras, but another bench's agent instructions were in my context and only the try-out note said they were not this station's.
- **Small things:**
  - README says the page says "Ready"; it says "Ready for work: <job>".
  - `source` is a no-wrap pill and the sentence the SKILL asks for there is long.
  - 03 and 05 are real caught misses, but "Bad case: not yet" stays because only kind `test` ticks it.

## 6. Pictures

I opened 36 image files, nearly all contact sheets or enlargements. Between them they hold about 130 different recorded pictures: the 48 first and last pictures plus roughly 80 in-between.

Files are in `/private/tmp/claude-502/s/902162022576/scratchpad/trials/ra/station`:
- `jobs/take-the-lid-off-the-cup.json`
- `station.md`
- `index.html`
- `records/` (six attempt records and two station looks; the later look stands, because I re-saved it to fix one sentence)

Scratch files are in `/private/tmp/claude-502/s/902162022576/scratchpad/trials/ra/scratch`.
