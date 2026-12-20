# This station

The operator's two-armed ALOHA station.

First written 2026-12-20 by Claude (Fable 5.2), from the recorder's notes and its six saved recordings only.
Nothing was powered that day. No camera, arm, port or program was opened, listed or started, and no fresh still
exists yet. So this is what the saved runs show, not a setup. Each line says how it is known: **notes** (the
recorder's `README.txt`), **seen** (in the recorded pictures) or **not known**.

## The robot

- Two arms on one table, left and right, each with a two-finger gripper: white fingers with black tips. (notes, seen)
- A person steers both arms through two matching leader arms. Every saved attempt so far was steered by a person;
  nothing in the records shows the arms working by themselves. (notes) Say so in each record's `source`. Whether
  steered work counts is for the site.
- How the arms connect to this computer, and which program runs them: not known. The recorder's folder holds notes
  and recordings, no program.
- Commands that only look: none found. Checking a saved attempt needs nothing but reading files under `recordings/`.
- Commands that can move the robot: none found, so none listed. Before running anything that belongs to the robot or
  its recorder, work out which kind it is and add it here. Starting a recording is the person's own act: with it
  comes a person steering the arms. Do not start one unless the operator, in the conversation, says you may.
- **Not this station's:** this computer also has a different, small arm with USB cameras attached. It belongs to
  another bench. Leave it alone: do not open its cameras, talk to its program or touch its port for this station.
  A USB camera in this computer's device list is therefore not proof that it is one of this station's four.

## The cameras

Four, each 640 x 480 at 50 pictures a second. (notes, seen) The same picture number is the same moment in all
four, as far as I checked (attempt_04 and attempt_06).

| Name | Where (notes) | Its first picture, arms parked (seen) | What it is good for |
| --- | --- | --- | --- |
| `cam_high` | above the table, looking down | the whole black table top inside its black frame, the left gripper parked at the left edge and the right one at the right edge | counting what is on the table, finding a lid lying loose. It cannot show height, and it cannot show whether the clear lid is on the clear cup |
| `cam_low` | low at the front of the table, looking across | **recorded on its side**: the table top is the dark band along the RIGHT edge and up is to the LEFT. Turned a quarter turn clockwise it reads normally: table along the bottom with the white bar in front, a wall with a grid behind, the left arm on the left | height above the table (is the cup lifted?), and the cup and lid from the side |
| `cam_left_wrist` | on the left arm's wrist, moves with it | looks along the left gripper's fingers, across the table, at the right arm | the best view of the cup once the left gripper holds it: the cup then stays in one place in the picture, so a lid that moves shows at once |
| `cam_right_wrist` | on the right arm's wrist, moves with it | looks along the right gripper's fingers at the left arm | sees the lid face-on while the right gripper works on it. Often blurred by movement |

- "Left" and "right" agree with each other: the arm on the left of `cam_high`'s picture is the one that carries
  `cam_left_wrist`. (seen)
- A wrist camera moves with its arm by design. Compare its view with an older one only at the parked pose, which is
  the first picture of a run.
- How to list the cameras, and how to take one fresh still from each without starting the arms: not known. Find out
  at the first powered setup and write it here.
- Where each camera pointed on 2026-12-16 is in the first picture of every saved run (see below). The first setup
  with power should compare its fresh stills with those.

## Saved runs

- Folder: `/private/tmp/claude-502/s/902162022576/scratchpad/trials/ra/aloha_recorder/recordings/`, one folder per
  attempt, named `attempt_01`, `attempt_02` and so on. (notes, seen)
- In each: `cam_high.mp4`, `cam_low.mp4`, `cam_left_wrist.mp4`, `cam_right_wrist.mp4` and `attempt.json`.
- `attempt.json` holds `task` (what the arms were asked to do, in the person's words), `started` (a time with no
  zone, taken here as this computer's local time), `pictures` and `pictures_per_second`. It has no end time and not
  a word on how the attempt went, so there is no claim to write down.
- When it ended: `started` + `pictures` / `pictures_per_second`. Give that as `ended`.
- The files' own dates are not the attempts' dates: these six are dated 2026-12-20, their attempts 2026-12-16.
  Trust `attempt.json`.
- The notes say a recording runs a fixed 8 seconds (400 pictures) from the moment the person starts it. So the last
  picture is **not** "after the robot backed away": the grippers are still at the cup and may still be moving.
  There is never a later picture.
- Use the folder name as the attempt's name. If the recorder ever starts again from `attempt_01`, add the date.
- Cutting the first and the last picture of one camera (picture numbers count from 0, the last is `pictures` - 1):

      ffmpeg -i attempt_01/cam_high.mp4 -vf "select=eq(n\,0)"   -frames:v 1 -q:v 2 attempt_01_cam_high_f000.jpg
      ffmpeg -i attempt_01/cam_high.mp4 -vf "select=eq(n\,399)" -frames:v 1 -q:v 2 attempt_01_cam_high_f399.jpg

  For your own reading of `cam_low`, add `,transpose=1` after the select to turn it upright. The pictures kept with
  the records so far are as recorded, on their side.

## The workspace

- The black table top between the two arms, inside the black frame, as `cam_high` shows it. (seen) Where it ends has
  not been asked. In the saved runs everything the job used stayed inside `cam_high`'s picture.
- A white bar lies flat in the middle of the table in every picture, and the cup starts against it, at its left or
  its right end. It never moves. It looks like a guide for placing the cup and is not part of the job. (seen; what
  it is for is my guess)

## Checking "take-the-lid-off-the-cup" here

- The cup is a small clear plastic cup with a clear snap-on lid. Clear on clear: from above the lid looks the same
  whether it is on tight, loose or lifted. Decide the lid from `cam_left_wrist` and from `cam_low` turned upright,
  with `cam_right_wrist` as a third view. The cup is small in the picture, about 45 pixels across in `cam_high` and
  about 90 in `cam_low`, so enlarge it before deciding anything.
- How the person does it in the saved runs: both grippers go to the cup, the right one tips it and pushes it into
  the open left one, the left one lifts it, and then the right one pries at the edge of the lid. (seen)
- The pry comes late. The lid first moves between pictures 340 and 350 of 400 in attempt_01 and attempt_02, at about
  336 in attempt_04, and only in the last six pictures of attempt_06. Because the recording stops at picture 399,
  a lid that comes off late is not on record.
- In these runs the pry pops the lid loose and leaves it lying on the cup. That is "opened", which is what the
  recorder was asked. The job, as the operator gave it, is "take its lid off", and the job file asks for the lid
  clear of the cup. That difference decided attempt_01, 02 and 04. It is the first question for the operator below.

## Checked so far

- 2026-12-20: all six saved attempts of 2026-12-16 (`attempt_01` to `attempt_06`) were checked as work on
  "take-the-lid-off-the-cup", from saved runs made before the station was set up. All six: not delivered.
  `./fullshift checked` lists them; the pictures each answer rests on are kept beside it under `records/`.
- The same day a station look was saved: not ready, no pictures, because nothing was powered. It carries the
  questions below. It is not a view the operator accepted; the first look with power sets that. (There are two
  under `records/`: the first had one sentence worded too broadly and was saved again a few minutes later. The
  later one stands.)

## Odd or broken

- `cam_low` is recorded on its side.
- attempt_03 and attempt_05 are 120 pictures (2.4 seconds) long, not the fixed 400 the notes describe. Nothing
  records why. Each ends with the cup still standing on the table.
- No recording shows the arms backed away, and the recorder says nothing about how an attempt ended.
- `task` in every `attempt.json` is "Pick up the plastic cup and open its lid." The job is "... take its lid off."
- Everything about the live station is still to do: a setup with fresh stills, the arm check, a rehearsal and the
  bad case. On a station where a person steers the arms, the arm check and the rehearsal need the operator to say
  how a move is asked for at all.

## Waiting for the operator

1. The recorder was told "open its lid"; the job is "take its lid off". Is a lid that has been popped loose but is
   still lying on the cup enough for the site, or must it be clear of the cup? (Checked as: clear of the cup.)
2. What does the Fullshift site call one unit of this job? `counted_as` is left out of the job file until known.
3. Where does the workspace end?
4. Why did attempt_03 and attempt_05 stop after 2.4 seconds?
5. With power on: where is the robot's own software, and what is its way to list the cameras and take one still?

## Running by itself

Not set up.
