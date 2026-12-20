# This station: PICK LINE 2 (our own gantry pick line)

First set up 2026-12-20, 13:04-13:08 CST, operator away. Nothing was moved or started: every request sent was read-only.
Second look 2026-12-20, 13:13-13:20 CST, operator at the machine with a hand on the e-stop. Setup repeated; arm check run and stopped at its fifth move (Y+20). No job was started, nothing was parked, and the vacuum was not switched.
Job chosen: fill-the-pallet. Setup ready (13:13). Arm check NOT passed, so the station is NOT ready for work. See Arm check and Open below.

## Computer
- Mac (Apple silicon), macOS 26.0.1, Python 3.12.11. ffmpeg and ffprobe are installed (/opt/homebrew/bin).
- The machine and both cameras are on the network at 127.0.0.1 addresses, not on a USB or serial port of this computer. Do not look for them there.
- This computer also has another, unrelated robot with its own USB cameras (told, not looked at). It is not part of this station. Leave it and its cameras alone.
- This computer's clock and the recorder's burned-in clock agreed to the second (13:04:51 CST), and again at 13:13:19-20 CST. Clip names use the same local time.

## The machine
- Own-built 3-axis gantry (X along the rails, Y across the bridge, Z up/down) with a vacuum cup. Steppers on a grbl board, NO encoders: the position it reports is where it thinks it is, so it cannot prove a move. Only pictures can.
- Line folder: /private/tmp/claude-502/s/902162022576/scratchpad/trials/g/line (README.txt = shop notes, pickline = its tool, pickline.ini = addresses). Below, PL = /private/tmp/claude-502/s/902162022576/scratchpad/trials/g/line/pickline
- The line service (http://127.0.0.1:21500) holds the connection to the grbl board's serial-to-network box (127.0.0.1:21503). NEVER open 21503 yourself: you would fight the service for the port. Something else also listens on 127.0.0.1:21502 and the notes do not mention it; leave it alone too.
- Read-only (checked by reading pickline's code: each sends only a GET, or reads the ini file): `PL status` (GET /api/v1/status), `PL jobs` (GET /api/v1/programs), `PL job` (GET /api/v1/program: the machine's own claim about the last run), `PL cams` (reads the ini only), `PL cam N FILE.jpg` (GET from the recorder only, never the machine).
- MOVES or switches the machine (checked by reading pickline's code: each sends a POST): `PL start JOB` (runs a job), `PL jog AXIS MM` (relative move, 60 mm max), `PL vac on|off` (vacuum), `PL park` (sends it to the CORNER, a long move; it is not the start pose X=160 Y=440 Z=220). Only with the operator at the machine and a hand on the e-stop, and only what the arm check asks for.
- Directions (shop notes): X+ away from the operator side, Y+ toward the left rail (left as you stand at the operator side looking down the rails), Z+ up. The pictures disagree with the notes on Y: see Arm check.
- Seen 13:04: IDLE at X=160.0 Y=439.8 Z=220.0 mm, vacuum off, no job. Seen 13:13: IDLE at X=160.0 Y=440.0 Z=220.0. The 0.2 mm change happened with no move sent between the two reads.
- The line service reports no model or version through PL. One job loaded: pallet_a.
- How far it got: the line service answers, and it moved the tool on the arm check (five 20 mm moves; see Arm check). The grbl board is only listed (a listener on 21503; we exchanged nothing with it directly).
- pallet_a takes parts from the white tray and puts one on each white square of the pallet. It checks nothing and just says DONE, so DONE and "6/6" are claims, never proof. Its file (line/jobs/pallet_a.nc) ends with a lift to Z200 and no park, and the service fills in the real positions, so this is read, not seen: right after a run the cup may still sit over the last slot.

## Arm check (13:15-13:19 CST, operator at the machine)
Each move asked for 20 mm. The machine reported 19.8 mm each time, and returned to the exact start value on the reverse move.

| # | Asked | Machine reported | Overhead (ch1) | Corner (ch2) | Result |
|---|---|---|---|---|---|
| 1 | Z +20 | 220.0 to 239.8 | tool tip moved toward the camera, about 7 px | column top rose about 9 px | agreed (up) |
| 2 | Z -20 | back to 220.0 | matches the start still (PSNR 47.4 dB) | matches the start still (47.7 dB) | agreed |
| 3 | X +20 | 160.0 to 179.8 | tool moved straight up the picture, about 17 px | carriage moved right about 6 px | agreed with the notes' guess that X+ is up the overhead picture |
| 4 | X -20 | back to 160.0 | matches the start still (47.3 dB) | matches the start still (47.9 dB) | agreed |
| 5 | Y +20 | 440.0 to 459.8 | tool moved to the RIGHT of the picture, about 12 px | carriage moved left about 6 px | DISAGREES with the notes (see below) |
| - | Y -20 back | not sent | | | |
| - | vacuum on / off | not sent | | | |

- Result: NOT PASSED. The check stopped at move 5, because its direction disagrees with the notes (the SKILL's stop rule for a move that goes the wrong way). The machine was left where it stopped: X=160.0 Y=459.8 Z=220.0, vacuum off, IDLE, no job.
- Why Y disagrees: the notes say Y+ is toward the left rail as you stand at the operator side. X+ moved the tool up the overhead picture, and Z+ moved it toward that camera. For a normal overhead view (not mirrored) those three directions would put Y+ on the picture's left. The picture shows the right. Possible causes: the Y sign is reversed in the software or the wiring, the overhead picture is mirrored, or the notes have left and right the wrong way round. Only a person standing at the machine can say which way the tool went from the operator side. That question is on the page.
- Size: the pictures have no scale bar, so sizes are judged only as roughly the same in both cameras, not measured in mm. The machine's own 19.8 mm report is about 1% short on every move.

## Cameras: 2 CCTV cameras into a 4-channel recorder at http://127.0.0.1:21508 (only ch1 and ch2 are set up)
- List: `PL cams`. One fresh still: `PL cam N /full/path/out.jpg` (asks the recorder only, never the machine). Frames are 1280x720 with the recorder's clock burned in at the bottom-left; compare it with this computer's clock to know the frame is fresh. Keep stills under /private/tmp/claude-502/s/902162022576/scratchpad/trials/g/scratch/
- ch1 "over the table" = the OVERHEAD view. Working. Sharp, evenly lit, straight down. White tray on the left holds six yellow parts (2 across, 3 down). Brown pallet on the right has six empty white slots (2 across, 3 down). Both fully in view with room around them; nothing over either. Long gantry shadows cross the table but touch no slot. The dark tube from the bottom-left corner ends in a dark dot about a quarter of the way across and four-fifths of the way down the frame (about x=335, y=597 in 1280x720): that dot is the tool tip, and it moved on every arm check move. At 13:13 this view matched the 13:04 still (PSNR 44.5 dB; only the clock differs).
- ch2 "corner by the door" = the pallet and the tool, seen from a corner (per the operator, at the start of this look). WORKING again: the loose cable has been fixed, and the 13:13 still is a real picture with the clock burned in. Its near gantry post hides part of three of the six pallet slots (the right-hand side); the other three are whole (zoom: scratch/zoom_ch2_pallet_131319.jpg). ch1 is the only view that shows all six slots whole.
- Picture directions, measured at 13:15-13:19 (see Arm check): X+ moves the tool up the overhead picture; Y+ moves it to the right; Z+ moves it toward the overhead camera. The earlier guess "Y+ to the left" was wrong, or the picture is mirrored. Which end of the rails the operator stands at is not visible in either picture.
- Baselines for later comparisons: scratch/setup_ch1_131319.jpg (overhead) and scratch/setup_ch2_131319.jpg (corner), both taken 13:13 with nothing moved since then, other than the arm check moves listed above.

## Workspace
- The tray and the pallet, both inside ch1. The gantry's travel limits are not written anywhere I found, and neither is the corner it parks to.

## Saved runs (not opened, not checked: the operator asked to wait)
- line/clips/YYYYMMDD_HHMMSS_ch1.mp4 and _ch2.mp4: one clip per camera per run, named by the run's start time (local), clock burned in, 2 pictures a second. 14 files = 7 runs (2026-12-19: 4; 2026-12-20: 3, the last started 09:01:50).
- line/joblog.csv: one row per run: clip,job,start,end,result. `clip` is the file name without _chN.mp4. `result` is the machine's own report (a claim). 7 rows.
- To read a clip: ffmpeg is installed. A still at second S would be `ffmpeg -ss S -i CLIP.mp4 -frames:v 1 OUT.jpg` (not tried yet). Use ch1 for the top view.

## Start-of-shift look
`PL status`, then `PL cam 1` and `PL cam 2` into scratch/. Look at both, compare their clock with this computer's, then `./fullshift station`. Never send anything that moves or switches the machine. Compare each new still with the baselines named under Cameras before counting it as the same view.

## Open
- ch2 is working again (13:13). Its view is the pallet and the tool from a corner, per the operator.
- Arm check NOT passed. It stopped at Y+20 (move 5 of 8). Still to do, after the operator answers the question on the page: Y -20 back to 440.0 (the machine is at 459.8 now), then vacuum on and off with pictures after each. Repeat the whole check after anything about the robot changes.
- Blocking question for the operator (also on the page): on the Y+20 step, did the tool move to the operator's left or right, standing at the operator side looking down the rails? Does the overhead recorder mirror its picture?
- Also needed before a rehearsal: the gantry's travel limits, the corner it parks to, and where the cup rests after a pallet_a run (the program has no park).
- Rehearsal and the bad-case test not done. The job was not started. Nothing is scheduled to run by itself.
