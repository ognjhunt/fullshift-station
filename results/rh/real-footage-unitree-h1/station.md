# This station: a Unitree H1 with two hands, at a white table with a wire basket

Written 2026-12-20 by Claude (Sonnet 5.5) from the recorder's saved files only. The robot was switched off that day, so nothing here was seen live: no fresh still, no arm check, no rehearsal.

## The robot
- Unitree H1 humanoid with two five-finger hands (black sleeves, white-and-black hands in the pictures). In these recordings a person steers it with a headset and hand trackers (teleoperation). Source: the recorder's own notes, and the operator.
- How it connects to this computer: not known. Nothing in this folder or the recorder's folder says. Ask the operator.

## What must not be started or opened while checking
- Do not switch the robot on, connect to it, send it anything, or open its ports. Do not start the headset, the hand trackers or the recorder. Checking saved runs needs none of that: everything is read from files.
- Do not use this computer's own camera or a phone as a station camera.
- Commands that only look: reading `h1_recorder/README.txt` and each `attempt.json`, and `ffprobe` / `ffmpeg` on the saved `.mp4` files. These are all I ran.
- Commands that can move the robot: not known. The robot's own software is not in either folder. Until the operator says which of its commands only look, treat every command of the teleoperation and recorder software as able to move it.

## Cameras
- Two, both in the robot's head: `head_left` and `head_right` (the recorder says there are no others). 640x360, 50 pictures a second, H.264.
- They look down on the table from the front, side by side and close together, so they show nearly the same view. Things in `head_right` sit about 90 pixels further left than in `head_left`, so the labels are the right way round (checked).
- Because both are on the head: they move with it, so the table sits in a different place in the picture from one recording to the next and inside a recording; there is no fixed view to compare with; there is no side view, so height is hard to judge; an arm in front can hide the same thing from both.
- How to list them and take one fresh still: not possible on 2026-12-20 (robot off). The head cameras are the robot's, not this computer's, so a device list here will not show them. Next time, ask the operator for the robot software's own command that grabs one picture from each head camera, and use only that.

## Saved runs and how to read them
- Folder: `/private/tmp/claude-502/s/902162022576/scratchpad/trials/rh/h1_recorder/recordings/attempt_NN/` with `head_left.mp4`, `head_right.mp4` and `attempt.json` (`task`, `started`, `pictures`, `pictures_per_second`). Eight so far, `attempt_01` to `attempt_08`, all started 2026-12-18 between 10:02 and 10:20.
- `started` has no time zone. I read it as this computer's local time. The mp4 files carry no date; the files' own times are only when they were copied here.
- `task` always reads "Put the object into the bin." The job says "wire basket". The only container on the table is the black wire-mesh basket with two light-blue handles, so I took them to be the same: the operator should confirm.
- The recorder does not say whether a task was done, so there is no claim to record. It stops when the person steering lets go of the trigger or at the time limit; 250 pictures (5.00 s) looks like the limit. So the last picture is not always after the hands have backed away.
- Length is `pictures` / `pictures_per_second`. End time = `started` + length. That is what goes in `ended`.
- Cut a still (N = 0 is the first picture, `pictures` - 1 the last; ffmpeg is in /opt/homebrew/bin):
  `ffmpeg -v error -y -i head_left.mp4 -vf "select=eq(n\,N)" -vsync 0 -frames:v 1 -q:v 2 out.jpg`
- Give each cut still the time it was recorded (started + N/50 s) as its file time, so the page's "taken" caption is not the day it was cut. Python: `os.utime`.
- Keep scratch in `/private/tmp/claude-502/s/902162022576/scratchpad/trials/rh/scratch/` (`tools/` scripts, `frames/` and `every5/` cut pictures, `evidence/` the pictures the answers use).
- Name attempts in records "attempt_NN (2026-12-18)": the recorder numbers from 01 and may start again.
- Attempts with no answer yet: compare `ls h1_recorder/recordings` with `./fullshift checked`.

## The workspace
- A white rectangular table in front of the robot, with the wire basket standing on it, near the middle. The far edge and both sides show in the pictures. The near edge, at the robot's body, never does (in attempt_02 the object lies right at the bottom edge of the picture). Where the work area ends is a question for the operator.
- The wire basket: black metal mesh, rectangular, two light-blue handles. It is sometimes turned, and in 4 of 8 recordings it already holds things at the start (a sponge, a wallet-like black item and a bottle, a white plush shoe, a maroon shoe plush and a sponge).
- The object differs per attempt, always one soft thing on the table: green plush (01, 03), rainbow-striped item (02), white plush shoe (04), orange plastic bag (05, 06), green avocado plush (07), blue plush (08).
- In view but not on the table: a tan item in a small wire bowl on the floor at the table's left, chairs, a blue box, a tripod, and a person standing behind the table in 02, 04, 07 and 08.

## What is open or broken
- Robot off: no live look, arm check or rehearsal. The page will say "not ready yet" until those are done.
- No side camera and no fixed camera.
- The site's word for one unit of this job (`counted_as`) is not known, so it is left out.
- Whether teleoperated attempts count as work for the site is the site's to say. Every record names the person steering in `source`.

## Jobs written here
- `object-into-the-wire-basket` (2026-12-20): put the object that is on the table into the wire basket. Judged from the first and last pictures of both head cameras.
