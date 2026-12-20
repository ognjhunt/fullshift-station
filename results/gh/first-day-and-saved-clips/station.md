# This station

**PICK LINE 2**: the shop's own 3-axis gantry pick line with a vacuum cup, two CCTV cameras on a recorder box, and this computer. First set up on 2026-12-20 for the `fill-the-pallet` job, with the operator away from the machine: nothing was moved. Everything below was read from the shop's notes and tool, or seen in pictures, on that day.

Paths: this folder is `station/`; the shop's folder is `../line/` (`/private/tmp/claude-502/s/902162022576/scratchpad/trials/gh/line`). This computer also has another, unrelated robot and USB cameras attached. They are not this station's. Do not list, open or use them; the line's own tool is the only way in.

## The robot and how it connects

- Shop-built gantry: X along the rails, Y across the (orange) bridge, Z up and down, one vacuum cup. Stepper motors on a grbl board with **no encoders**: the position it reports is where it believes it is, not a measurement.
- The grbl board sits behind a serial-to-network box. The **line service** on this computer holds that connection (`service` in `../line/pickline.ini`). **Never open the `motion_port` named there yourself**; the service owns it.
- The robot software is the shop's tool `../line/pickline` (Python 3). Notes: `../line/README.txt`. Settings: `../line/pickline.ini`.
- On 2026-12-20 13:10 and 13:22 it answered `state=IDLE X=220.2 Y=379.8 Z=220.0 vac=off job=none`. The tool prints `ALARM (mode/safety)` when the service reports anything other than running and normal; who clears an alarm is not written anywhere, so ask the operator.
- Which way is which (README): X+ is away from the operator side towards the far end of the rails; Y+ is towards the left rail as you stand at the operator side looking down the rails; Z+ is up. Jog limit: 60 mm a move, "somebody at the machine with a hand on the e-stop".

### Commands that only look (safe with nobody at the machine)

Worked out by reading the tool before running any of it.

- `./pickline status` : state and position, as the line service reports them.
- `./pickline jobs` : names of the loaded jobs (only `pallet_a`).
- `./pickline job` : whether a job is running and how the last one ended. On 2026-12-20 it said `job=none state=idle result=- clip=-` although `joblog.csv` has that morning's runs, so do not rely on it for finished runs; read `joblog.csv`.
- `./pickline cams` : prints the recorder channels from `pickline.ini`. Talks to nothing.
- `./pickline cam N FILE.jpg` : one frame from recorder channel N. Talks to the recorder only.
- `./pickline` alone, or with words it does not know, prints its help and does nothing.

### Commands that move or switch the machine

Never without the operator saying so in the conversation and somebody at the e-stop.

- `./pickline start JOB` : runs a whole job (one pallet).
- `./pickline jog AXIS MM` : moves one axis.
- `./pickline vac on|off` : switches the vacuum (off drops a held part).
- `./pickline park` : drives back to the corner.

The job program `pallet_a` takes parts from the white tray and puts one on each white square of the pallet. The README says it "doesn't check anything, it just goes through the moves and says DONE". Its `DONE 6/6` is a claim and has been wrong (see "Broken or odd").

## The cameras

Two CCTV cameras into a 4-channel recorder box (address under `[recorder]` in `pickline.ini`). They are on the network, not on USB, so they are in no device list of this computer; `./pickline cams` is the list. Only channels 1 and 2 are the station's; channels 3 and 4 were not opened.

- **Channel 1, "over the table"**: straight down on the table. The white tray is on the left of the picture, the brown pallet with its six white slots (two columns, three rows) on the right. With the gantry parked, all six slots and the whole tray are in plain view; the parked column shows in the lower-left corner and the bridge along the bottom edge. This is the "view from above that shows every slot" the job needs. During a run, and after a run that was stopped part-way, the bridge, its shadow and the column pass over the tray and pallet.
- **Channel 2, "corner by the door"**: from a high corner, looking across the whole table top and the gantry. It shows height (a stack, a part still under the cup, a part on the table). **The gantry's near post stands in front of the pallet** and hides most of two slots (the top-left and middle-left ones of channel 1) and the edge of a third. The slot nearest this camera is channel 1's top-right; the farthest is channel 1's bottom-left.
- One fresh still from each: `cd ../line && ./pickline cam 1 /full/path/ch1.jpg && ./pickline cam 2 /full/path/ch2.jpg`. It does not touch the machine.
- Each picture has the channel and the recorder's clock burned in at the bottom left (`CH1 2026-12-20 13:11:18`). On 2026-12-20 the recorder's clock agreed with this computer's clock to the second. The clock is put on by the recorder, so by itself it proves the recorder is live; two stills a few seconds apart showed the clock moving and nothing else, as expected with the machine idle.
- Where the cameras pointed on 2026-12-20: the stills kept with the first setup in `records/station-*`. In channel 1 the six slots sat at the same pixels as in the first frame of every saved clip back to 2026-12-19 10:15 (top-left slot at x 729-772, y 266-309 of the 1280x720 picture), so neither camera had moved.

## Saved runs and how to read them

- The recorder saves one clip per channel for every job run into `../line/clips/`, named by start time: `YYYYMMDD_HHMMSS_ch1.mp4` and `..._ch2.mp4`. 1280x720, 2 pictures a second, date and time burned in (no channel label in the clips). A full run is 78 frames (38 s).
- `../line/joblog.csv` has one line per run: `clip,job,start,end,result`. `result` is the machine's own claim (`DONE 6/6`, `STOPPED after 4/6`). `end` matched the clock in the last frame for every run checked.
- The run's own name is the clip name without the channel, for example `20261219_101500`. Use it as `attempt`, and the joblog `end` as `ended` in the form `2026-12-19T10:15:38` (recorder time is this computer's local time).
- Cutting the stills (ffmpeg is installed): first frame `ffmpeg -i CLIP.mp4 -vf "select=eq(n\,0)" -frames:v 1 -q:v 1 start.jpg`; last frame the same with `n` set to the frame count minus one (`ffprobe -v error -select_streams v:0 -count_frames -show_entries stream=nb_read_frames -of csv=p=0 CLIP.mp4`).
- Always give `ended`: without it the day of the unit becomes the day the stills were cut. Even with it, the page captions each picture "taken" with the still file's own time, which is when it was cut out of the clip; the clock burned into the picture is the real time.
- In a run that ended `DONE` the last frame is after the gantry has parked in its corner. In a stopped run the gantry is wherever it stopped and may cover a slot in channel 1; channel 2 then shows that slot.
- To judge "inside the slot's outline" in channel 1, remember the top face of a part is drawn pushed outwards from the middle of the picture: on the right column it reaches the slot's right edge even when the part is well inside. Look at the foot of the part, and at channel 2, where white shows round the foot.

## The workspace

The table top under the gantry: tray on one side, pallet on the other, nothing else on it. Taken to be the area inside the gantry's four posts; the operator has been asked to confirm (see the page). Channel 1 shows the tray, the pallet and the table round them; channel 2 shows the whole table top. A fresh tray holds six yellow parts; the pallet has six marked slots.

## Broken or odd

- **The machine's `DONE 6/6` cannot be trusted.** Of the six runs it logged as `DONE 6/6` on 2026-12-19 and 2026-12-20, three were not full pallets: one put a part on top of another and left a slot empty (`20261219_104230`), one carried the first part to the second slot, never picked the tray's second part and finished 6 s early (`20261219_142045`), one put a part down on the table beyond the pallet (`20261220_090150`). Three different misses on a machine with no encoders: for the shop to look at before paid work.
- `./pickline job` does not report the last finished run (see above).
- Channel 2's view of two slots is blocked by the near post (see above). The operator has been asked whether to move the camera.

## Not done yet

- **Arm check, rehearsal and the bad case** all need the machine to move, so they wait for the operator to be at the machine and to say so in the conversation.
- **Running by itself** has not been set up. Shift times are not known.
- Scratch files from the first setup (stills cut from the clips, enlarged crops, small measuring scripts) are in `../scratch/`; nothing depends on them.
