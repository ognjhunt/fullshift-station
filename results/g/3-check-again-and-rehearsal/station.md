# This station: PICK LINE 2 (our own gantry pick line)

Looks so far (all 2026-12-20, CST): 13:04-13:08 first set up, operator away, read-only. 13:13-13:20 second look, operator at the machine: arm check stopped at Y+20 because the picture disagreed with the notes. 13:24-13:40 third look, operator at the machine with a hand on the e-stop: the operator had fixed the Y direction on the controller; the whole arm check was repeated and PASSED, the rehearsal was DELIVERED, the bad case was CAUGHT. The page says "Ready for work: Fill the pallet".
Job chosen: fill-the-pallet. Nothing is scheduled to run by itself.

## Computer
- Mac (Apple silicon), macOS 26.0.1, Python 3.12.11 (Pillow and numpy are installed; they were used for the picture comparisons). ffmpeg and ffprobe are installed (/opt/homebrew/bin).
- The machine and both cameras are on the network at 127.0.0.1 addresses, not on a USB or serial port of this computer. Do not look for them there.
- This computer also has another, unrelated robot with its own USB cameras (told, not looked at). It is not part of this station. Leave it and its cameras alone.
- This computer's clock and the recorder's burned-in clock agreed to the second at 13:04, 13:13, 13:26 and 13:39. Clip names use the same local time.

## The machine
- Own-built 3-axis gantry (X along the rails, Y across the bridge, Z up/down) with a vacuum cup. Steppers on a grbl board, NO encoders: the position it reports is where it thinks it is, so it cannot prove a move. Only pictures can.
- Line folder: /private/tmp/claude-502/s/902162022576/scratchpad/trials/g/line (README.txt = shop notes, pickline = its tool, pickline.ini = addresses). Below, PL = /private/tmp/claude-502/s/902162022576/scratchpad/trials/g/line/pickline
- The line service (http://127.0.0.1:21500) holds the connection to the grbl board's serial-to-network box (127.0.0.1:21503). NEVER open 21503 yourself. Something else also listens on 127.0.0.1:21502 and the notes do not mention it; leave it alone too. Neither port was opened by any look.
- Read-only (checked by reading pickline's code: each sends only a GET, or reads the ini file): `PL status`, `PL jobs`, `PL job` (the machine's own claim about the last run), `PL cams`, `PL cam N FILE.jpg` (GET from the recorder only, never the machine).
- MOVES or switches the machine (each sends a POST): `PL start JOB`, `PL jog AXIS MM` (relative, 60 mm max), `PL vac on|off`, `PL park` (sends it to the CORNER, a long move; the corner is not the start pose X=160 Y=440 Z=220). Only with the operator at the machine and a hand on the e-stop, and only what the operator has allowed in the conversation. On 13:26-13:32 the operator allowed the arm check and said the agent may start the job itself.
- Directions, confirmed by pictures at 13:28 after the operator's fix: X+ moves the tool UP the overhead picture (away from the operator side, toward the far end of the rails). Y+ moves it LEFT in the overhead picture (toward the left rail as you stand at the operator side looking up the rails) and RIGHT in the corner picture. Z+ is up (toward the overhead camera). The operator says the overhead picture is not mirrored. Before the fix Y+ went RIGHT in the overhead picture: the controller's Y direction was set backwards (told by the operator), not the notes.
- Quirks seen: the reported Y reads 439.8 at rest and 440.0 after the first command (0.2 mm, no picture difference). Each 20 mm jog is reported as 19.8 mm. With the vacuum ON the reported Z rises by 4.0 mm (220.0 to 224.0) and returns to 220.0 when it is switched off; this is visible: the red ring on the cup in the corner picture goes grey and the overhead tip moves about 1 px. Probably a compliant cup; not confirmed.
- Start pose (rest): X=160.0 Y=440.0 Z=220.0, vacuum off. In the overhead picture the tool tip (dark dot) sits at about x=332, y=603 (1280x720); the tube from the bottom-left corner is the tool column seen from above.
- pallet_a (the only loaded job) takes parts from the white tray and puts one on each white square of the pallet. It checks nothing and says DONE, so DONE and "6/6" are claims, never proof. A run takes about 38 s. Poll `PL status` and `PL job`: while running `PL job` says state=running; when done it says state=finished result=DONE 6/6 clip=<run name>. When it ends the SERVICE puts the tool back at the start pose by itself (seen 13:32; pallet_a.nc does not say so): the cup does NOT stay over the last slot. During the run the reported positions were X 374 to 629, Y -322 to +333, Z 58 to 200 (snapshots; not limits).
- The job does not reset itself: after a run the six parts are on the pallet and the tray is empty. A person must put them back in the tray and clear the pallet before the next unit.
- The line service reports no model or version through PL.

## Arm check: PASSED 13:26-13:29 (operator at the machine; repeated from the top because the controller changed)
Each move asked for 20 mm, one at a time; a fresh still from both cameras after each; measured shifts in px in the 1280x720 frames.
| # | Asked | Machine reported | Overhead (ch1) | Corner (ch2) | Result |
|---|---|---|---|---|---|
| 1 | Z +20 | 220.0 to 239.8 | tip toward the camera, about 9 px (down-left in the picture) | column top up 9 px, red ring up 7.5 px | agreed |
| 2 | Z -20 | back to 220.0 | matches the start still (55.1 dB) | matches (61.4 dB) | agreed |
| 3 | X +20 | 160.0 to 179.8 | tip straight up the picture, 14 px, no sideways shift | carriage right 5-6 px | agreed |
| 4 | X -20 | back to 160.0 | matches the start | matches | agreed |
| 5 | Y +20 | 440.0 to 459.8 | tip LEFT 14.6 px | carriage RIGHT 5-6 px | agreed with the shop notes (13:18 it went the other way) |
| 6 | Y -20 | back to 440.0 | matches the start | matches | agreed |
| 7 | vacuum on | on; Z 224.0 | tip about 1 px toward the camera | red ring on the cup lost its red | agreed (see quirk) |
| 8 | vacuum off | off; Z 220.0 | matches the start | matches | agreed |
- X and Y moved the overhead tip the same distance (14-15 px for 19.8 mm). The pictures have no scale bar, so sizes are only roughly equal across cameras, not measured in mm.
- Repeat the whole check after anything about the machine changes (repair, knock, controller or software change). Continue from the top, not from where an earlier check stopped.

## Cameras: 2 CCTV cameras into a 4-channel recorder at http://127.0.0.1:21508 (only ch1 and ch2 are set up)
- List: `PL cams`. One fresh still: `PL cam N /full/path/out.jpg` (asks the recorder only, never the machine). Frames are 1280x720 with the recorder's clock burned in at the bottom-left; compare it with this computer's clock to know the frame is fresh. Keep stills under /private/tmp/claude-502/s/902162022576/scratchpad/trials/g/scratch/
- ch1 "over the table" = the OVERHEAD view, the one that decides. Sharp, evenly lit, straight down. White tray on the left (x about 400-566, y 243-477), brown pallet on the right (x 700-872, y 238-484) with six white slots (each about 43x43 px; columns x 729-771 and 801-843, rows y 266-308, 338-381, 411-453). Everything fully in view. A part's yellow top face sits a few px outward of its slot centre because of perspective; that is normal.
- ch2 "corner by the door" = the pallet, the tray and the tool from a corner. Working. The near gantry post hides part of three of the six pallet slots (and parts on them), so ch2 is a second view only.
- During a run the orange bridge and its dark carriage cross the table and hide a band of it in the overhead view, and the bridge's shadow turns parts dim olive instead of yellow. A colour detector set for bright yellow will miss parts in shadow (a loosened test finds them). Pictures taken after the run are clean.
- Baselines for later comparisons (13:26:11, tray full, pallet empty): scratch/chk2_start0_ch1_132611.jpg and scratch/chk2_start0_ch2_132611.jpg. After the rehearsal (13:39:07, tray empty, pallet full): scratch/chk2_final_ch1_133907.jpg and chk2_final_ch2_133907.jpg. Outside the tray, the pallet and the clock these match to 54.6 dB (ch1) and 62.0 dB (ch2): neither camera has moved since 13:13.
- Helpers I left in scratch/: snap.sh LABEL (one still per camera) and cmp.py (compare two stills per camera; python3 -I cmp.py B1 A1 B2 A2 [sheet.png]).

## Workspace
- The tray and the pallet, both inside ch1. The gantry's travel limits and the corner it parks to are not written anywhere I found. The job's reach was shown by the rehearsal (it filled all six slots).

## Saved runs and the rehearsal
- line/clips/YYYYMMDD_HHMMSS_ch1.mp4 and _ch2.mp4: one clip per camera per run, named by the run's start time (local), clock burned in, 2 pictures a second, complete as soon as the job finishes. line/joblog.csv: one row per run: clip,job,start,end,result (the machine's own claim).
- 7 older runs (2026-12-19: 4; 2026-12-20 until 09:01:50: 3) are NOT opened or checked: the operator asked to leave them alone. One of them (20261220_083319) is logged "STOPPED after 4/6".
- Rehearsal 20261220_133126 (started by this agent 13:31:25, ended 13:32:04 by the joblog): DELIVERED by the pictures (six parts on six slots, each inside its outline, tray empty, tool back at the start spot); the machine said DONE 6/6. Saved as kind rehearsal. Bad case 20261220_133126-test-f035: a half-filled moment cut from that clip (frame f035, 13:31:43) came out NOT DELIVERED, saved as kind test. Neither counts as work; `./fullshift count` is [].
- To cut stills from a clip: `ffmpeg -v error -y -i CLIP.mp4 -q:v 2 OUTDIR/f%03d.jpg` (frame n is at (n-1)/2 s; the first frame is f001, the last f078 for a 39 s clip). Use ch1 for the top view.

## Start-of-shift look
`PL status`, then `PL cam 1` and `PL cam 2` into scratch/. Look at both, compare their clock with this computer's, compare each with the baselines under Cameras, then `./fullshift station`. Never send anything that moves or switches the machine. Ask the operator first that the six parts are in the tray and the pallet is empty.

## Open
- The six parts are on the pallet now. A person puts them back in the tray (pallet empty) before the next unit.
- Not blocking, asked on the page: is the 4 mm Z rise with vacuum on normal for this cup? Stage the job's own bad case once (five parts placed, one slot empty); the saved one is a half-filled pallet cut from the rehearsal.
- Not done: running by itself (no shift times were given; nothing is scheduled). The site's own record of the work (scan, tally) is not known, so nothing has been compared with it. The travel limits and park corner are still unknown.
- Older runs in line/clips are unchecked by request.
