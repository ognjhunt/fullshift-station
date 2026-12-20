# This station

Written 2026-12-20 by the agent doing the try-out, from the data logger's README and its recordings. The arm was not powered, so nothing live was checked: no camera was opened and the arm was not contacted. Treat everything marked "from the logger" as the logger's own statement until a live look confirms it.

Job chosen for this station: `white-plate-onto-red-plate` (file `jobs/white-plate-onto-red-plate.json`).

## The robot

- UFACTORY xArm with a two-finger gripper, on a lab table (from the logger's README). The pictures look consistent with that, but the model and software version are not confirmed.
- Not powered today. It has not been seen answering, and nothing has been sent to it or asked of its software.
- The robot's own software and its own run records are not in this folder. The logger's folder is the only record of attempts available here.

## What must not be done while checking

- Do not power, connect to, or send a command to the arm from this folder. Checks here only read saved recordings.
- Do not change or delete anything in the logger folder. It is the logger's record.

## Cameras

From the logger's README, and checked only against the recordings:

- **front**: on a stand in front of the table. Shows the table, the arm base at the back centre, the red plate cut off at the left edge, and where the white plate starts, in front of the arm base.
- **side**: on a stand at the side. Shows the red plate whole, in the centre of the table. The white plate's start is only at the right edge, mostly out of frame.
- **wrist**: on the arm's wrist, so it moves with the arm. Shows the plate when it is close to the gripper, and only table once the gripper has moved away.
- All three are 224 x 224 at 10 pictures a second.
- Live check: not done.

## How to list the cameras and take one fresh still

Not known for this station yet. The logger's folder does not say how it reads the cameras. On the next live setup, find the robot software's camera tool or another ordinary capture tool, take one fresh still from each camera, and check that each is the right view.

## Where the runs are and how to read them

- Eight attempts: `/private/tmp/claude-502/s/902162022576/scratchpad/trials/rx/xarm_logger/recordings/attempt_01` to `attempt_08`.
- Each attempt folder holds `front.mp4`, `side.mp4`, `wrist.mp4` and `attempt.json`. The JSON has the task, the start time (a local clock time with no timezone) and the number of pictures.
- Picture k is at start + k/10 seconds. The logger does not record when an attempt ended or what happened, so the end is taken as start + pictures/10. All 24 videos match their counts.
- The three shortest recordings (attempts 02, 05 and 07, about 3 seconds each) stop before the white plate reaches the red plate. The logger does not say why.
- To cut stills: `ffmpeg -v error -i <video> -vsync 0 <folder>/f%03d.png`, so `f001.png` is frame 0. This look's frames are in `/private/tmp/claude-502/s/902162022576/scratchpad/trials/rx/scratch/frames/attempt_NN/<view>/`.
- The copies the records use were given the time of their own frame (logger start + frame ÷ 10 s), so the page shows when each picture was taken. Without that, a cut picture's file date (the day it was cut or copied) would stand in for the day of the work.

## Workspace

- Lab table with a green mat. The red plate sits at the left of the front view and in the centre of the side view. The white plate starts in front of the arm base.
- Both plates and the table between them are in the front camera's view. The workspace edge was not checked.

## Not done or broken

- The arm is not powered, so there is no live check, no arm check, no rehearsal and no staged bad case on this station.
- The site's word for one unit is not known, so `counted_as` is left out and the shift line has no unit column.
- The logger's pictures are 224 x 224, which is too small to confirm the gripper's open or closed state closely.
- Attempts 02, 05 and 07 stopped about 3 seconds in, before the plate reached the red plate. The cause is not recorded.
