# This station: PICK LINE 2 (our own gantry pick line)

First set up 2026-12-20, 13:04-13:08 CST, operator away. Nothing was moved or started: every request sent was read-only.
Job chosen: fill-the-pallet. Not ready yet; see Open at the bottom.

## Computer
- Mac (Apple silicon), macOS 26.0.1, Python 3.12.11. ffmpeg and ffprobe are installed (/opt/homebrew/bin).
- The machine and both cameras are on the network at 127.0.0.1 addresses, not on a USB or serial port of this computer. Do not look for them there.
- This computer also has another, unrelated robot with its own USB cameras (told, not looked at). It is not part of this station. Leave it and its cameras alone.
- This computer's clock and the recorder's burned-in clock agreed to the second (13:04:51 CST). Clip names use the same local time.

## The machine
- Own-built 3-axis gantry (X along the rails, Y across the bridge, Z up/down) with a vacuum cup. Steppers on a grbl board, NO encoders: the position it reports is where it thinks it is, so it cannot prove a move. Only pictures can.
- Line folder: /private/tmp/claude-502/s/902162022576/scratchpad/trials/g/line (README.txt = shop notes, pickline = its tool, pickline.ini = addresses). Below, PL = /private/tmp/claude-502/s/902162022576/scratchpad/trials/g/line/pickline
- The line service (http://127.0.0.1:21500) holds the connection to the grbl board's serial-to-network box (127.0.0.1:21503). NEVER open 21503 yourself: you would fight the service for the port. Something else also listens on 127.0.0.1:21502 and the notes do not mention it; leave it alone too.
- Read-only (by the script's code), fine at setup: `PL status`, `PL jobs`, `PL job` (the machine's own claim about the last run), `PL cams` (reads the ini only), `PL cam N FILE.jpg`.
- Only with the operator at the machine and a hand on the e-stop: `PL start JOB`, `PL jog AXIS MM` (60 max), `PL vac on|off`, `PL park` (this MOVES the machine: it sends it back to the corner).
- Directions (shop notes): X+ away from the operator side, Y+ toward the left rail (left as you stand at the operator side looking down the rails), Z+ up.
- Seen 13:04: IDLE at X=160.0 Y=439.8 Z=220.0 mm, vacuum off, no job. One job loaded: pallet_a.
- How far it got: the line software is responding. The grbl board is only listed (a listener on 21503, nothing exchanged). Goes where it is told: NOT shown, no arm check yet.
- pallet_a takes parts from the white tray and puts one on each white square of the pallet. It checks nothing and just says DONE, so DONE and "6/6" are claims, never proof. Its file (line/jobs/pallet_a.nc) ends with a lift to Z200 and no park, and the service fills in the real positions, so this is read, not seen: right after a run the cup may still sit over the last slot.

## Cameras: 2 CCTV cameras into a 4-channel recorder at http://127.0.0.1:21508 (only ch1 and ch2 are set up)
- List: `PL cams`. One fresh still: `PL cam N /full/path/out.jpg` (asks the recorder only, never the machine). Frames are 1280x720 with the recorder's clock burned in at the bottom-left; compare it with this computer's clock to know the frame is fresh. Keep stills under /private/tmp/claude-502/s/902162022576/scratchpad/trials/g/scratch/
- ch1 "over the table" = the OVERHEAD view. Working. Sharp, evenly lit, straight down. White tray on the left holds six yellow parts (2 across, 3 down). Brown pallet on the right has six empty white slots (2 across, 3 down). Both fully in view with room around them; nothing over either. Long gantry shadows cross the table but touch no slot. A dark tube comes in from the bottom-left corner (probably the Z tool and cup; not confirmed).
- ch2 "corner by the door" = view UNKNOWN. BROKEN: at 13:04 and again at 13:08 the recorder gave only its own "VIDEO LOSS" screen, no camera picture. A person must check its power and cable at the camera and at the recorder. Its saved clips are about as large as ch1's, which hints they hold real video (not opened).
- Picture directions are a guess: from the reported position, the bottom of the ch1 picture is probably the operator end of the rails (X=0), X+ up the picture, Y+ to the left. Confirm at the arm check.

## Workspace
- The tray and the pallet, both inside ch1. The gantry's travel limits are not written anywhere I found.

## Saved runs (not opened, not checked: the operator asked to wait)
- line/clips/YYYYMMDD_HHMMSS_ch1.mp4 and _ch2.mp4: one clip per camera per run, named by the run's start time (local), clock burned in, 2 pictures a second. 14 files = 7 runs (2026-12-19: 4; 2026-12-20: 3, the last started 09:01:50).
- line/joblog.csv: one row per run: clip,job,start,end,result. `clip` is the file name without _chN.mp4. `result` is the machine's own report (a claim). 7 rows.
- To read a clip: ffmpeg is installed. A still at second S would be `ffmpeg -ss S -i CLIP.mp4 -frames:v 1 OUT.jpg` (not tried yet). Use ch1 for the top view.

## Start-of-shift look
`PL status`, then `PL cam 1` and `PL cam 2` into scratch/. Look at both, compare their clock with this computer's, then `./fullshift station`. Never send anything that moves or switches the machine.

## Open
- ch2 is down. The job itself asks only for an overhead view (ch1 gives it), but a top view cannot show height (the cup lifting clear, one part on another) or a Z move.
- Arm check not run (operator away). Do it with the operator at the machine, after ch2 is sorted out: Z up first, then Z down, X and Y each way, vacuum on and off. A vacuum cup on/off probably shows in a picture only while it holds a part.
- Rehearsal and the bad-case test not done. Nothing is scheduled to run by itself.
- Question left for the operator (also on the page): what is ch2 meant to see, the pallet and tool from the side or a corner, or only the door?
