# Fullshift Station for an assigned job

## Connect this computer

The computer beside a site's robot belongs to that one robot. Nobody types a code. The computer makes a key for itself, asks to be connected and shows a picture and two words. There are three ways to say yes:

1. **Your private link is open on this computer.** Press **Install and connect** there and open the file that it downloads. It connects by itself.
2. **Your private link is on your phone.** Point its camera at the picture. The phone asks which words you see on this screen. Press them.
3. **No phone and no link.** Call Fullshift and read out the two words.

The top of the page then says which place this computer belongs to. If that is wrong, open **Details** and press **This is not the robot of ...**. When the computer gets the robot of another job, everything of the one before (job, lessons, photos, tries, runs, sizes) first goes into `robots/before/DATE JOB`, for this account only. No program opens that folder, and nothing in it is ever sent. Somebody has to delete it when the agreement about its photos ends. Connecting moves nothing. A robot has one computer: when another one takes its place, or Fullshift cuts this one off, it loses the AI and shows a new picture.

| It says | What to do |
| --- | --- |
| No answer from Fullshift | Check this computer's internet. It goes on by itself. What the phone has already said stays said. |
| This computer thinks that it is January 1, 1970 | Set the date and time. A secure connection needs them. |
| This picture is used up (on the phone) | Each one works once, for ten minutes. Scan the new one. |

The picture holds an address that is good once, and no secret. Whoever photographs it gets nothing without a private link of a visit that is still open. The key itself is in no picture, on no page and in no download. It lies in a file that only this user can read, and the Office keeps a fingerprint of it. The code is in [join.py](station/join.py). The app knows Fullshift's address from `office.json`, which is packed with it: `{"address": "https://...", "phone": "..."}`. The number stands wherever a page says to call Fullshift. Once a robot is connected, the number that the Office sends counts. Without that file nothing here speaks to Fullshift.

Allow the work cameras for the local Station page. Station uses the saved devices and can match a complete set of unique camera names. If two cameras are identical, choose the requested picture. If the setup is incomplete, use **Choose the cameras**. Do not select personal cameras. Check the actual views against the approved plan before saving their first reference.

The page follows the remaining equipment checks. For a preapproved installation with local control, a person presses **Start** at Station for both monitoring and the robot. Monitoring-only setups use a normal example and a separate start in the existing job software.

## Review production

Once the job is set up, open **Records**. Confirm the scheduled hours, record help or costs, check attempts against the office decisions and compare approved versions. Use **Download ZIP** for a copy you can read without Station. See [Production records](RECORDS.md) for the counting rules, optional photo permissions and a local fictional example.

## Dedicated Ubuntu computer at a site

The new background mode needs matching Station and Office builds. It is for commissioning and testing until the exact PC, controls, cameras and arms pass an on-site check. The regular desktop app still uses its own startup settings.

1. Bring a temporary monitor and keyboard. Use a dedicated, non-root account on the new PC. Install the approved Ubuntu version, drivers and Station. Open the installed copy and pair it to this site. Verify each camera and arm adapter together under load. Check safe power recovery and disable suspend during work.
2. To enable requests from the site account, assign a dedicated local operator keypad with F11 and F12 at the guarded station. Verify the keys, independent interlocks and emergency stop on site. Install Ubuntu’s `evtest` and grant read access only to this device for the service account. Avoid blanket access to the input group. The keypad confirms intent. It cannot replace a safety device.
3. With the robot idle, run `"PATH TO INSTALLED STATION" --install-service /dev/input/by-id/DEVICE-event-kbd` as that user. Substitute the installed program and actual device paths. Without the keypad argument, connect and start using Station locally. Camera previews are off by default. Only with the site's authorization append `--enable-site-view`. Office consent, Station camera approval and work-area framing are also required.
4. The installer enables the systemd user service and login lingering for the next boot. Under supervision, shut down safely and restart. Check `systemctl --user status fullshift-station.service` and the account view. Verify loss of connection, a held key and a restart cannot start work. Check that a new connection always requires confirmation at the robot. Leave the local controls in place when removing the temporary display.
5. A site representative opens a fresh private link after activation and selects **Save to my site account**. Use a verified mailbox restricted to authorized operators. From that account they can check status, view permitted camera snapshots, request a start or pause after the current cycle. A local operator must confirm each connection and start after checking the guard and work area. For emergencies use the physical stop.

To disable background startup while idle, use `systemctl --user disable fullshift-station.service` and shut down normally. Disable lingering only if this account has no other service that needs it. Recheck site access before reassigning the PC.

## Installation details

A managed Station opened on Shift follows unfinished setup checks. For a single view with several differently named work cameras, choose the camera by name or compare the live pictures. Station leaves the spare cameras out once you assign the required views. A saved camera or a specific required model still takes priority.

When you finish a routine hardware correction, Station can return to the next step. If you recheck a calibration hold, the result stays on screen. Opening the next page never starts a shift or moves a robot.

Managed installations can include a **Computer, software and accessories** list under Hardware. Check the quantities and any items marked Bring or Confirm before the visit. This list is for preparation only. Editing the list alone preserves camera references and commissioning checks. Station never installs software from it. If the computer runs a different operating system from the one assigned, Hardware shows a reminder. This advisory check runs locally and does not confirm that drivers or devices work.

This one is a trial. The private NexArm trial reads three real cameras and live controller status. Automatic positioning has only been tested with simulated movement. It also needs a part of Fullshift that is not public yet, so nobody outside Fullshift can finish the setup. For real work use the Station on this repository's [front page](../README.md).

Station watches one work cell through its cameras. It does two things, whatever runs the robot:

1. **Setup.** The assigned job supplies the goal. A standalone trial asks for it. Use ordinary work. Fullshift checks the start and finish against the agreed result.
2. **The shift.** Station sees by itself when a job begins and ends, takes photos before, during and after, and sends them to Fullshift. When nobody watched, or a job could not be saved, the shift shows that time.

Fullshift marks every job from the photos: finished, not finished, can't tell, or not a job. The local control loop has no authority to mark its own results.

## Good to know

- **Job timing is automatic.** The shift and Hardware details show **Robot signals** when Station sees a live job start from the assigned program. Otherwise they show **Camera movement**. Keep the cameras on either way. A finish tells Station when to take the last pictures. The pictures show whether the work succeeded.
- **With camera timing, any movement can start a recording.** A person walking through the picture may count as movement. Those photos also go to Fullshift, which should mark them "not a job".
- **In standalone mode, photos stay on this computer.** Station deletes only those of a practice run that you throw away, and of a job that it gives up while its page is open, for example because the computer slept. If the page is closed in the middle of a job, the photos taken so far stay here and are never sent. They are ordinary files: other accounts on the computer cannot open them, but programs in your own account can.
- **With camera timing, a pause can look like the end.** Station waits 1.6 times the longest pause in practice, at least 4 and at most 90 seconds. Leave the finished work in the picture until the page says "Waiting for the next job". Whatever moves sooner, a hand or the next job, counts as the same job. And a robot that stands still for longer in the middle of its work, for example because an AI agent thinks between two moves, shows one job as two.

## How Station knows when to take pictures

There is nothing to turn on. The approved workcell reader already reports job phases. A connected NexArm bench can report its trial phases. Station looks for the start and finish of the same job. A motor stopping or a program staying open tells us too little. A fault or a failed job cannot confirm a successful result.

If the program is missing, disconnected or silent for 12 seconds, Station uses movement in the fixed cameras. It keeps observing those cameras during each job, so a lost finish can still be estimated from visible movement. A new live start restores signal timing. Leave the finished work visible until Station has its last pictures. A job that ends too quickly for the cameras may lack the evidence to count.

### For the person connecting a site program

Use the existing [workcell reader](#connect-the-existing-external-program-once) when the installation includes a program check. For other assigned setups with a separate job program, the program can send its own phases using the supplied tools. Only use an existing trusted status source. Station never opens a new robot connection for timing.

```python
from station.timing import Program

observer = Program.from_package()  # Or Program(job_id, setup_id) on the same computer.
# On every change and about once a second in the existing status loop
observer.tick(phase, attempt_id, at=observed_unix_time, simulated=is_simulation)
# On loss of the source or shutdown
observer.disconnect()
```

Use a new observer after reconnection. Send `ready` while waiting, `running` with a new local attempt ID when a job starts, then `completed` or `failed` with that same ID. Use the actual observation time in Unix seconds. A repeated status must reflect a fresh observation. Simulation, stale reports and unmatched finishes cannot establish a pair. Without these reports, the cameras work on their own.

## Managed jobs

A managed launch locks the station to one job. Use only the dedicated work cameras. The paired receiver can schedule monitoring, receive camera health and outstanding upload counts, and return corrections for previously acknowledged photos. The camera page shows when monitoring is off. If the connection drops, Station cannot extend the agreed shift on its own.

New photos for a managed job expire according to that job’s retention period. Station checks them while running, even without a network connection. On expiry it removes unchanged photos and keeps the numerical records. Unsent work with expired photos cannot count. Check local files if Station reports a changed or inaccessible photo.

## The app

**Fullshift Station** is one app for the computer beside a robot, on a Mac, on Windows and on Linux. Its icon opens a page in the browser of that computer, and the page is by itself the right one:

- **The robot's own page**, when one is set up here or its cable is plugged in.
- **What is missing**, such as an arm that does not answer.
- **A picture to scan**, when there is no robot yet. That connects the computer to a site's robot, see [above](#connect-this-computer). An app without `office.json` also has "Something else", which opens another robot, or drawn arms to try it without one.
- **Where the Office is a website and there is no robot**, the button that opens it.

What it does, and what it never does:

- **Nothing moves because it opens.** Not after a power cut, not when a cable is plugged in, not when it is connected to Fullshift. Where a hand closes and opens when its arm is connected (I2RT YAM), somebody presses for that first.
- **Closing the page ends nothing.** An arm on a desk stops then, because its Stop button is gone. **Details**, below every page, has **Close Fullshift**. It refuses while an arm stands out where it would fall. When the computer shuts down, a try ends and the arms go home first. No program can prevent a pulled plug, a killed program, or on a Mac and on Windows a shutdown that does not wait. The arms that fall only work with Linux, where the app also asks the computer to wait.
- **It ends by itself** ten minutes after the last page was closed or covered, but never while an arm is out there, and not on the computer of a site's robot.
- **After a power cut** the computer of a site's robot opens it again when somebody signs in. To switch that off use the computer's own list of programs that start by themselves. The computer also has to come back, and only a person can set that. Windows and Linux: *Restore on AC power loss* in the BIOS, and automatic sign-in. Mac: *Start up automatically after a power failure* and automatic sign-in.
- **Everything lies in one folder:** `~/.local/share/fullshift`. `robots/NAME` is one robot with its job and its tries, `app.log` is for whoever looks after it. The Office of an earlier Fullshift app moves to the website with one press, and stays on this computer as it was.
- **Cameras, shift and records**, under **Details**, is the older program (`station/server.py`). It stays until the robot's page sends the same.

- **The page's own address is never in a command line**, which every account on a computer can read. The browser gets one that works once and within five minutes.
- **On Linux it copies itself** out of Downloads into `~/.local/share/fullshift/program` when it is opened, and the menu and the start after a power cut point there. On Windows it still runs from where it was unpacked.

**With a window of its own around it** (`--app`), as Fullshift's own Mac app has it, no browser opens, and the program lives as long as the window. Every line on its input but `here` is a Stop, and so are four seconds without a word while an arm moves. What the two say to each other stands at `Window` in `station/app.py`.

From source: `python app.py`. To build it, on the same kind of computer as it is for:

```bash
python -m pip install --no-deps -r needs.txt
python -m PyInstaller --noconfirm app.spec
"dist/Fullshift Station/Fullshift Station" --check-build
```

**Run workflow** on the workflow `next` builds it for all three and puts the files into a new release, where Fullshift's website takes them from. It needs the variable `FULLSHIFT_OFFICE`, the address of that website.

`FULLSHIFT_OWN` names a folder with robots of your own: a file `own_robots.py` with a list `ROBOTS` of `station.app.Kind`, and `check()` for the build. A `needs.txt` there names what they need besides, and every other file there lies beside them in the app too. Films need `imageio-ffmpeg`, whose program is under the GPL, so it is not in the public app. `app.log` and the messages of a packed app are in the folder above.

## Start only the program that watches

`python3 desktop.py` opens it in your browser. It needs Python 3.9 or newer and nothing else. Keep the page open while the robot works.

It sends to a Fullshift on the same computer, `http://127.0.0.1:8750/api/fleet`, unless `FULLSHIFT_ADDRESS` says otherwise.

Only the browser that Station opened gets in. Any other one only tells you to open Station from its icon.

## Test it

- `python3 -m unittest tests.test_app`: the app, half a minute. `tests.browser.test_app_page` is its page, and `tests.test_app_box` shuts the computer down while two pretend arms that would fall stand out there (it needs `i2rt==1.4.11`).
- `python3 -m unittest tests.test_station tests.test_safe tests.test_managed`: the program that watches, a few seconds.
- `python3 -m unittest tests.browser.test_page`: the page with drawn cameras in a real browser, several minutes. It needs Playwright and Pillow.

## Managed hardware checks

An assigned profile adds **Hardware** beside Setup. It names the required camera roles and a read-only status source. A profile never supplies an executable, credentials, an arbitrary URL or a robot command. Choose **Hardware → Check robot**. Station reads the assigned controller and reports the next step. A connected arm can still be out of calibration. This check does not require matching the cameras, use cloud AI, start a controller, move an arm or change a joint offset.

1. Only when running from source, install `opencv-python-headless==4.14.0.94` in the Python environment used for the optional image worker. Set `FULLSHIFT_HARDWARE_PYTHON` to that environment's Python executable if Station runs separately. A station without a profile does not need it.
2. Allow the dedicated cameras in the browser's site settings. Confirm only the roles Station cannot match. If the robot has exclusive use of its own cameras, configure Station for its separate webcam and check the robot views with the manufacturer's tools.
3. Station requests a current, read-only controller check. If a result is missing, follow the assigned manufacturer's procedure and use **Check robot** to retry. For the separate camera check, compare the live views to the installation plan and keep the wrist in its reference pose. Enter the approver's name and choose **Save and check views**. Station compares two fresh pictures for each new view. When the cameras are ready, Station compares the saved views automatically. Use **Setup details** for the full result and manual controls. Check lighting, focus, the camera mount and the work area if a view fails. Existing references cannot be overwritten by a retry. A new assignment or changed camera needs new approval.
4. Only for a setup assigned the grid method, print the linked target with its white border. Mark its position and orientation for each camera. Place it in the same spot with the same wrist reference pose for every check. Save each approved view once. Station compares a fresh picture automatically. A moved target can cause the same warning as a moved camera. A symmetric grid cannot identify a 180-degree rotation. For a new lens, optional calibration uses 10 to 25 distinct grid views and records a matrix, image dimensions, distortion and pixel error. Remove the target before recording examples.
5. Station rechecks the assigned setup when you open it and before a new shift. Resolve any reported issue. A changed hardware assignment requires new examples. The initial checks expire after 30 minutes if a shift has not started. The shift continues to observe and report faults. Station cannot stop an arm.

### Status sources

- **Hiwonder NexArm** uses [the manufacturer’s PC software](https://wiki.hiwonder.com/projects/NexArm/en/esp32-version/docs/1_Getting_Started_NexArm.html) for arm setup. Station reads the existing bench at `GET http://127.0.0.1:8737/api/status` without opening the serial port. Its position, connection and fault status are separate from calibration. With the bench's optional Hiwonder SDK reader installed, Station checks that the SDK reads all six servos and decodes the same position from the same timed controller reply. It shows the firmware version locally. A missing or conflicting reading from an active reader puts the check on hold. The [ESP32 controller guide](https://wiki.hiwonder.com/projects/NexArm/en/esp32-version/docs/6_External_Controller_Integration.html) documents position feedback. We have not verified an automatic calibration report from the stock firmware. If no adapter supplies a result, the installer can record a completed check in **Hardware → Record a Hiwonder check**. Resolve any earlier movement discrepancy first. The note stays in the local journal. This records who supplied the result, with no motion or controller changes.
- For a genuine NexArm manufacturer adapter, call `vendor_report.publish` with the assigned profile, explicit status booleans, the bench feedback connection and `checked_at` in Unix seconds. Use the time of the actual check on every refresh. Never infer success from a pose or renew a stale check by changing its timestamp. An active adapter supersedes any local record. A new connection, equipment change or fault requires a current result.
- **Anvil OpenYAM** uses [Anvil Web](https://github.com/anvil-robotics/anvil-web) 2.2.0 on this computer. Station reads the local robot, workcell, zeroing status and available zeroing plans under `http://127.0.0.1:8026/api/v1/`. It checks the arm and actuator counts, advancing telemetry, controller faults and homing. **View zeroing options** opens the manufacturer's settings. A plan describes a possible procedure. It never starts that procedure or confirms its result. Never send a controller key to Station. For one arm, confirm the manufacturer's actual check in Station or supply its result through the controller. A two-arm installation needs separate results.
- **I2RT YAM** uses the existing [I2RT SDK](https://github.com/i2rt-robotics/i2rt) process. The reader below supports the 1.1.2 MotorChainRobot and DMChainCanInterface path. It checks joint limits, per-motor reply ages and errors. Joint movement, gripper setup and simulation cannot establish arm calibration.
- For another controller, have the already running vendor program write `robot-status.json` in the station folder about every 10 seconds. The profile ID must match and a timestamp older than 30 seconds is offline. See [vendor_report.py](station/vendor_report.py). Do not open a second controller connection. For a generic driver, use `publish` or write the file atomically with this shape, replacing the example time with current Unix seconds.

```json
{"id":"HW-123456ABCDEF","driver":"vendor","at":0,"connected":false,"calibrated":false,"sim":false,"fault":true}
```

Both methods check camera framing. Local OpenCV matches distinctive points across the work area or measures the target corners. The normal limit is 1.5% of the normalized frame. Scene matching needs enough stable detail spread across the frame. It cannot verify that an initial view is correct. Station stores scene features and the approval name and time, or target measurements, in the private local file `alignment.json`. The check does not retain pictures or change controller settings. Job evidence uses its own retention settings.

For any scene profile with a wrist camera, **Automatically correct wrist camera shifts** enables a local framing correction. Use it only when the job allows a change in framing. The original internal NexArm profile enables it by default. Other saved profiles keep their existing behavior. Grid checks and fixed views stay strict.

Station checks all fixed views first, then checks each wrist independently. Two fresh wrist frames must agree against the original reference, with at least 80% overlap, detail on both sides and no more than 1.5% remaining corner error after translation. Zoom, rotation or a moving camera can prevent recovery. NexArm checks pose readings. The other adapters report equipment readiness only. Station discards corrections when the setup changes, a required view drops out, or the reported NexArm pose changes during setup. It never accumulates offsets or changes approval, evidence pictures, arm coordinates or motion permissions. A successful match cannot verify physical calibration.

The paired service receives a setup ID, the camera check method, a shift counter, arm status, confirmation, result source where available, optional measurement counts and the camera roles that matched or are missing. Hardware reports exclude images, operator notes, controller identifiers and poses. The separate job evidence workflow still sends the agreed job photos.


### One button for the technician

**Check robot** reads the latest controller evidence and asks a local, previously installed adapter for a fresh check. A result that arrives during the next 30 seconds is picked up by the existing status loop. For a fault, changed controller, timeout or service intervention, resolve the cause and press the button again. An installer can record an actual Hiwonder result when no automatic source exists. Independent measurements still have to pass when the physical setup calls for them. The screen displays the arm result separately from any camera checks.

### Connect the running controller once

For the integrator, add the extracted Station package to the controller's Python import path. Open the assigned Station. In the existing controller process, create one reader per controller session. The reader takes job and setup references from the extracted package and checks them against the paired Station. It never starts a robot or opens a bus. For a private Jobs session without an extracted job file, use `Controller(job_id, hardware_id)` with the two references shown by Station.

```python
from station.manufacturer import Controller

reader = Controller.from_package()    # Once at startup after opening Station
# In a non-realtime loop, once per second, with the already running YAM objects
reader.tick([left, right])            # For a single arm use [arm]
# When the controller session ends
reader.disconnect()
```

The example above reports health only. For automatic verification, pass `results=read_service_results` to `tick`. The trusted local function must return one current boolean result per assigned arm in order, or no result when unavailable. For Anvil or another manufacturer's program, use `reader.report(read_status)` in the same loop. Its local callback supplies the current `connected`, `simulated`, `fault` and `calibrated` booleans plus `arm_results` for a pair. The reader handles the session and request ID. If a controller cannot report calibration, leave it pending. Use a new reader after replacing or reconnecting an arm.

### Existing status writers

The controller integration is installed once per approved model. Its read-only check cannot be supplied as code or a URL by a job.

1. In the manufacturer's existing loop, use the current Station folder and assigned profile from `station.json` under `equipment`. Never start a second controller for a status check.
2. For a live status source, use `station.vendor_report.publish` every 10 seconds. Report actual connection, calibration, fault and simulation flags. When available, send the controller session identifier in `connection`. For two arms set `armCount` to 2 and pass `arm_results` as two booleans from the manufacturer, in the installed order. Missing, stale, simulated or conflicting results cannot confirm the installation. For I2RT pass the existing driver objects to `vendor_report.i2rt`. On a pair, pass the two calibration booleans as `calibrated`. Joint reads alone never establish calibration.
3. To respond on demand, also call `vendor_report.on_check(folder, profile, inspect)` from that same loop. Station writes a private, single-use `robot-check-request.json` with the setup ID, status source, arm count, time and request ID. The helper claims a matching unexpired request once. Your local `inspect()` must return the keyword arguments for `publish` from current manufacturer evidence, including explicit simulation status. It must never move, enable, home or zero a robot. Continue publishing current status after the check. For NexArm also provide the current bench connection and real service-check timestamp.
4. With I2RT, use `vendor_report.on_check(folder, profile, inspect, yam_arms=arms)` in that loop. Pass one or two already connected SDK objects in installation order. Here `inspect()` supplies the same fields as `i2rt` except the arms, including the individual calibration results. The helper checks the joint readings automatically. Each on-demand response is tied to that press. A late response cannot approve the next press.
5. Validate the adapter against the specific controller, firmware and tooling before field use. The built-in fixtures exercise the protocol without physical equipment.

### Unattended calibration for this installation

Use **Jobs → the job → Station → Unattended calibration**. The setting starts off for every new installation. A person approves the first camera references in Station and completes any required manufacturer setup and physical trial. When the paired Station reports a qualified controller and matching views, the team can choose **Allow unattended calibration** once. There is no per-run confirmation.

Station then checks the controller and all assigned views when it opens, between shifts and when a completed off-shift check expires after 30 minutes. Leave Station and its local readers running. A browser camera needs an open Station window with existing camera permission. With an approved background reader, the window may close. Open Station for a fresh live comparison before monitoring. Starting a shift is always separate.

**On hold** means the result was withheld. Follow the site's fault procedure, resolve the problem and choose **Recheck after resolving** in Hardware. A restart, new shift, returning camera or healthy heartbeat cannot clear the hold. A changed installation, test procedure or reference requires a new approval. Turn off unattended calibration in Jobs to service the installation, update its references or return to supervised checks. Re-pairing, restoring the office or assigning a new setup removes the approval.

Station requests observations only. It cannot home, move, re-zero, reset or stop the equipment. Its hold blocks verification for new monitoring. During monitoring, Station reports a loss of protection without starting another calibration. The on-site safeguards and controller must independently detect faults, maintain a safe condition and prevent unintended restart even if Station, Jobs or their connection fails. The status file is a report from trusted local software. It cannot establish physical safety by itself.

#### What the integrator supplies

Use the same manufacturer's reader as above. A live stream alone is insufficient. Answer Station's one-time request and keep sending fresh status, including an explicit simulation flag, a distinct connection identifier per session and the actual calibration result for every arm. Include a `protection` dictionary from the installation's validated supervisor. For I2RT pass the function as `reader.tick(arms, results=read_service_results, protection=read_protection)`. For other manufacturers include the dictionary in the result of `reader.report` or `vendor_report.on_check` and in ordinary publications. For networked UR and xArm installations include it in the existing `Runner.tick` inspection result. All callbacks must be read-only and run outside the real-time control loop.

| Local field | Required observation |
| --- | --- |
| `setup`, `asset`, `revision` | Assigned hardware ID, stable installed asset ID and revision of the tested procedure. Include all devices and their order in the asset identity. Change the revision if the failure coverage or response changes. |
| `at` | Unix seconds when the supervisor observed the current state, at most 12 seconds old. A requested reply needs a new reading after the request. |
| `monitoring`, `holdReady`, `clear`, `idle` | Explicit booleans for protection online, containment available, no unresolved fault, and equipment idle. All must be true to start or pass a check. Only idle may be false during the authorized shift. |
| `tests` | A dictionary keyed by the failure cases below. Each case has separate boolean `detected` and `held` results from commissioning. Both must be true for every reported case. |
| `cameras` (optional) | Each assigned role mapped to a unique native device `id` and `size` as [width, height]. Include only when the controller already has the matching camera feeds and the background reader is installed. |

Use the actual failure tests for this procedure. The minimum cases are `controller` (connection loss), `guard` (safeguard unavailable), `feedback` (missing or stale feedback), `timeout`, `camera` (lost, frozen or incorrect view) and `disagreement` (conflicting results). Include `wrongArm` for two arms, `instrument` for an independent measurement and `program` for a workcell plan. Include additional site-specific cases as needed. Do not synthesize successful tests from a healthy reading. Report unavailable protection and keep faults latched at the source. The site's assessment determines whether these checks may be left unattended.

Send the same asset, procedure, test coverage and camera identities on the requested reply and the continuous reports. A later healthy status cannot replace a failed reply. If the reader or its configuration changes before approval, use **Check robot** in Hardware to get a new response.

For a background check, call `station.calibration_feed.on_check(folder, profile, connection=connection, video=video, roles=roles, devices=devices)` from a separate local camera worker. Use the same live controller session and device map as the status report. Map each Station role to its name in the existing `optical_feed.Stream` source. The worker reads two new synchronized sets, compares each directly to its original reference and returns measurements locally. No browser-only wrist correction is applied in the background. It never opens a camera or saves an image. An unavailable source, expired request or mismatch cannot fall back to another camera.

The office sends permission only on a current off-shift check-in. A calibration round lasts at most 30 seconds. Its local record is written before the request. A lost connection or unfinished check requires attention. The approval is bound to this job, Station, hardware, asset, procedure, camera identities, original measurements and any independent plan. The office receives an opaque identifier and limited status, including whether background checks are available or were used. Camera IDs, controller sessions, measurements, test details and images stay local to calibration.

### Movement evidence

Camera framing, arm setup and a successful job have separate results. The internal NexArm lift experiment is optional and is excluded from the normal Jobs path. A saved correction or completed experimental sequence cannot qualify a manufacturer check. Diagnostic photos, commands, serial data and service notes remain local.

For a manufacturer that measures movement independently, select **Verify movement with an independent instrument** on the job. Configure the local manufacturer's program to send a connection ID and a measurement series via `vendor_report.publish` or `vendor_report.i2rt`. Renew status at the usual interval. Anvil additionally checks its live homing, fault and simulation status. Keep the approved sequence in `motion-plan.json` in the private station folder. The local contract is in [movement.py](station/movement.py) and [the tested two-axis example](tests/test_movement.py). The plan sets the controller, independent instrument, hardware ID, revision, axes, per-axis tolerances, starting position and ordered targets. All times are Unix seconds. Each step supplies readings from before and after settling, plus an independent travel vector. Use the same physical units on both instruments. Partial, expired, simulated or conflicting results keep verification pending. A reconnection needs fresh measurements.

[The optional stereo reader](station/stereo.py) accepts independently surveyed tool and base geometry and two fixed camera calibrations. A manufacturer's tracker can supply corresponding image points to `Stereo.pose`. The JPEG reader uses two existing, measured ArUco 4×4 markers. Neither path is required for ordinary scene matching. A calibration for the top face of a cube cannot supply the pose of a raised gripper.

## Workcell checks for a managed installation

The Hardware page can compare the installed tool, tool load, tool tip, fixture and job program against one approved setup. The job software stays in control. Station sends no trajectories, creates no new control session, changes no limits and grants no physical safety clearance. The measured movement option is separate. The grid option still applies only to the assigned camera layout.

### Before travel

For a job with a program check, the bundled Station verifies its camera library and job settings on launch. Optional offline checks and **Start here.txt** are in **Support** or the Mac app’s **Contents/Resources** folder. Use **Check software.cmd** on Windows, **Check software.sh** on Linux or the Mac executable with **--check**. In source packages run **Check software.py** with the same Python as Station. These diagnostics display local versions without opening a device. The SDK may be in the separate job program’s environment. Check that environment as well. Obtain the manufacturer's software separately. Bring the exact control equipment and the approved installation drawing. Do not attach a second process to a robot bus.

1. Install the approved equipment, controller package, guards and Station. Follow the manufacturer's procedures for the actual installation. Station cannot verify physical safeguards.
2. Station checks the live controller, parts, settings, motion limits and camera alignment against the proven setup. A mismatch holds control and goes to Fullshift on the office connection. The installer cannot accept mismatched readings. Resolve any wiring, camera permission or device selection issue at the computer.
3. Check the guard and show the team how to stop the robot. Tick the single box at the robot and choose **Start unpaid test**. The first normal cycle is part of this test. Fullshift checks that the first view shows unfinished work and verifies the results and rate. If the first view is unclear or the work is already finished, Station shows the failed result on the next office check. Adjust the starting view and retry. Later unclear results stay uncounted. The paid term begins only after the test passes.

The instructions above apply to the managed V2 setup. A monitoring-only bench can still use its local program review and example photos. It cannot qualify a production job.

### Connect the existing external program once

The following Python API runs in the trusted local integration, outside Station's web server. Install the released Station package on the approved computer. Use the directory containing the supplied `station` module as an import root. Look in **Support** or extract **Contents/Resources/Station tools.zip** from the Mac app. Start Station for this job first. Use one Runner per controller session. Its folder is discovered using the assigned job and hardware IDs. Create a new instance after reconnecting. A second local copy needs an explicit folder.

```python
from station.workcell import Runner, subscribe_ur

observer = Runner.from_package()
# For a same-computer assignment without job.json, use Runner(job_id, setup_id).
# UR only, once on a dedicated, already connected official RTDE output client:
# subscribe_ur(output_client)

# Call from a non-real-time status loop. read_live_job is supplied by the
# external software. It reads the current state without changing the robot.
observer.tick(read_live_job, client=output_client)
# On loss of the source or shutdown:
observer.disconnect()
```

Call on every phase transition and regularly while connected. Keep status current within 12 seconds. The read callback supplies a fresh dictionary. It must never echo the desired settings as observations.

| Key | Trusted source |
| --- | --- |
| at | Actual Unix time of the current observation, at most three seconds old |
| asset | Stable local equipment identifier, including both arms in an ordered pair |
| simulated | Explicit boolean from the installation. Refuse unknown mode. URSim must supply true. |
| tool, fixture, program | Current tool ID, workspace revision and loaded program version from the job system |
| phase, attempt | ready, running, completed or failed. Use one unique attempt ID from running through completed or failed. For an installation trial keep reporting completed until inspected. |
| checked | UR and xArm only. Current result from the approved manufacturer or service process, false if unverified. Neither protocol supplies this general proof by itself. |
| model | UR only. Actual PolyScope 5 Dashboard model result, e.g. UR5 or UR10. Check e-Series identity and software version separately. |
| kg, tcp | YAM and NexArm only. Configured mass in kilograms and three tool translations in millimetres from the external program. For two arms use a single approved matched tool setup. Verify each arm separately. |

Use short alphanumeric identifiers with spaces, dot, plus, underscore or hyphen, up to 80 characters. No URLs, passwords, personal details or commands. Translation comparison rounds the report to 0.001 mm and mass to a whole gram for representation. These are comparisons of settings, never claims of measured precision. This version assumes a constant configured mass and one active tool. Changing payload programs need a separate qualified setup. Orientation, fixture geometry and physical accuracy remain site checks.

- **Universal Robots UR5e and UR10e** use the [manufacturer RTDE Python library](https://github.com/UniversalRobots/RTDE_Python_Client_Library/tree/28db033e2cde98f782431452eb810fb76ebad17c) 2.8.4. Use PolyScope 5.6 or later in the 5.x family with the required [outputs](https://docs.universal-robots.com/tutorials/communication-protocol-tutorials/rtde-guide.html). The subscription starts output synchronization only. Read the actual [Dashboard model](https://www.universal-robots.com/manuals/EN/HTML/SW5_26/Content/prod-dashboard/Dashboard_table.htm) in the existing integration. Use a dedicated output client with receive access. The adapter checks controller time, power, mode, safety status, runtime state, joint values, mass and tool offset. Use one arm per assignment.
- **UFACTORY xArm 6** uses the existing [Python SDK](https://github.com/xArm-Developer/xArm-Python-SDK) 1.18.18 XArmAPI object as client. Requires a type 6 arm with six axes and recent rich reports of at least 417 bytes. Do not substitute the Lite series. The version-specific checks include the report timestamp, simulation bit, motor status, error and warning codes, configured mass and offset.
- **I2RT YAM, Anvil OpenYAM and the internal NexArm** retain their own arm checks. Pass no client to Runner.tick. The separate program stream cannot replace their service results. An I2RT installation still needs the existing Controller.tick connection. NexArm remains an internal test.
- For a setup using an independent instrument, keep the assigned measurement plan and provide the existing movement record in the UR or xArm callback under movement. The installed observer's connection identifies that session. Other controllers retain their original movement integration.

Device records and local camera alignment references stay at the installation. The office receives setup status, controller fingerprint and the assigned work evidence. Only allow the trusted operator and job software to write local records. Station cannot distinguish a dishonest controller report from genuine measurements. A controller, its integration and any model must be delivered with the approved equipment.

## Shift handover

The site owns material flow. Fullshift supplies the program requirements and finish check. The technician installs the kit, checks the guard and teaches the team how to stop the robot. Keep Station open and awake during work and uploads. A person at the robot starts each shift.

One verified miss gets no credit and requires no routine ticket. Three consecutive misses surface a quality note. A note never changes motion, opens a repair or clears a fault. Handle physical hazards under the site's emergency procedure. Check the message logic with `node tests/quality.mjs` from this directory.

## Station control

On the paired computer open Shift. For normal work choose **Start**. The planned hours end the shift automatically. **End early** withdraws run permission and requests an early end to monitoring. Check the machine locally. Use machine controls and site procedures for hazards. On a connection failure confirm that the office received the end. A new shift requires a fresh local start.

Fullshift approves a program and its measured configuration once for each proven setup. Station compares the live asset, job, hardware, camera layout and program at each installation. A mismatch holds control until corrected. Monitoring-only jobs continue to use the assigned job software.

### Connect an approved workcell

A controller integrator attaches `station.production.Executor` to the same Runner that observes the installation. Use guarded, commissioned routines. Never load instructions from a listing. The SDK is in Station tools.zip on Mac or Support on Windows and Linux.

At qualification, use station.qualification.export_reference(home) on the measured lab setup. Include the resulting station-view-reference.json in the local controller kit. Deliver it into the paired Station folder for every matching installation. Do not reuse lab pairing credentials. The reference stays with the controller. Do not learn the expected view from the first photo at a new site.

Supply read_setup as a function that reads the effective controller configuration every time it is called. Return three non-empty dictionaries named parts, settings and limits, with stable named readings (strings or finite numbers). Include effective motion limits and the actual installed equipment and controller settings, independent of the expected values. Use stable model and configuration identifiers. The individual serial is checked separately. Submit the fingerprint from station.production.recipe(executor.profile) with the proven setup once. A new controller revision, view reference or configuration needs a new qualification. Missing measurements cannot qualify a site.

```python
from station.production import Executor

executor = Executor(
    runner, asset=equipment_serial, revision=approved_controller_revision,
    camera=approved_role, crop=approved_roi, classes=approved_classes,
    tolerance=validated_distance, margin=validated_margin,
    max_seconds=maximum_cycle_time, protected=guard.current,
    start=guard.begin_routine, renew=guard.renew_permit, stop=guard.inhibit,
    read_setup=controller.read_effective_setup,
)
```

Call `executor.tick()` immediately after each fresh `runner.tick(...)` at least four times per second. Always call `executor.close()` on exit. When it holds, it keeps the reason as a word of `station/stops.json` in its report, and `tick()` goes on writing that report once a second and does nothing else. So keep calling it: the office is then told why, and not only that the setup does not match. The guard is the actual installation's independent controller interface. It must enforce travel, speed, access protection, a non-restarting timeout and a latched fault response. Keep this loop outside the real-time control loop. Leave control off where this integration has not been validated.

- The model runs locally. Align the input fixture and supply a normalized crop [left, top, width, height]. For each allowlisted routine provide either a calibrated RGB centre or a 16 × 16 RGB centroid flattened in row order. Use one format throughout. Include the empty scene as the reserved class **idle**. Fit centroids from labelled images of this installation. Set maximum error and minimum separation using held-out examples. Distances are Euclidean RGB error averaged as root mean square over pixels. Ambiguous or idle frames issue no request. Two consecutive confident readings must agree. After a cycle, Station must observe the empty fixture before starting another. This model requires a fixed presentation and separable classes. Validate changed lighting, obstructions, wrong items and empty inputs in the actual cell.
- The local guard checks real readiness immediately before any motion. Only start for a fresh item. Accept one named routine and unique attempt ID, enforce the supplied permit duration independently and return True only on actual acknowledgement. Reject duplicate attempts. Renew only that attempt. Inhibit on cancellation or loss of protection. If acknowledgement is uncertain, inspect the equipment. Never replay a command.
- Echo the attempt ID through Runner during running and completed, then return to ready for a new item. Runner supplies timing. The office verifies work from separate pictures. The controller can never record a pass or start billing.

The included test uses synthetic camera samples and controller telemetry. It qualifies no physical installation.

### Rented robot inference

The optional `station.dream_control.DreamRun` adapter uses an approved Dream Labs model in the controller environment. Install `dreamlabs-client==1.1.33` there. Fullshift must authorize the provider, billing limit, checkpoint, and camera and state sharing for this installation. The site must agree to the views. No key or model ships in a download. Use a scoped key from the controller's secret store. Keep the SDK pointed at the approved provider. The adapter disables the SDK's additional recording option. Inference still sends the agreed frames and state to the service. Review the provider’s data terms first.

Use a commissioned six-joint right arm with a gripper or a commissioned pair of I2RT arms. Register a checkpoint qualified for the exact number of arms, camera layout and units. A single arm uses `state.right_arm` and `state.right_gripper`. A pair adds `state.left_arm` and `state.left_gripper`. Both sides must return the same number of rows for the same observation. The controller must accept or reject the pair as one buffer. The local visual check identifies the part and selects an approved instruction. Dream supplies the movement predictions. A site posting cannot supply instructions, limits, keys or code. Use the normal paired setup and local start. A new model or limit changes the approval fingerprint. The controller package needs a measured setup reader and a registered, selected profile. The [approval and rollback instructions](RECORDS.md#register-and-select-an-installed-version) also apply to previously installed adapters. An earlier consent flag alone cannot enable inference.

```python
from station import deployments
from station.dream_control import DreamRun

options = dict(
    guard=commissioned_controller, read_setup=read_measured_setup,
    checkpoint=approved_model_id, model_version=approved_version,
    estimate_micro_usd=quoted_microdollars_per_call,
    prompts=approved_instruction_by_class, views=model_role_to_station_view,
    limits=measured_joint_and_grip_bounds, step=allowed_change_per_sample,
    hz=model_sample_rate, horizon=approved_rows_per_buffer,
    max_age=approved_observation_age_seconds, calls=maximum_provider_calls,
    asset=equipment_serial, revision=controller_revision, camera=approved_role,
    crop=approved_roi, classes=approved_classes, tolerance=validated_distance,
    margin=validated_margin, max_seconds=maximum_cycle_time,
)

# During installation, after this exact configuration has qualified.
profile = DreamRun.describe(runner, **options)
key = deployments.register(
    station, profile, physical=physical_trial_reference,
    commercial=commercial_approval_reference, sharing=site_inference_reference,
    until=earliest_expiry_unix_seconds, by=approver_reference,
)
# The trusted controller package maps this key to these installed options.
# The operator selects a version in Records while the cell is idle.

# At a subsequent controller launch, using only that installed mapping.
selected, generation = deployments.selected(runner.folder)
run = DreamRun(
    runner, key=provider_key, consent=approved_provider_and_site,
    **installed_options[selected],
)
```

- `read_measured_setup()` returns the current `parts`, `limits` and `settings` dictionaries. Station checks them against the approved setup and view references. Keep the exact installed options available for rollback. For an unknown price use `None`. Store the key in a secret store separate from the mapping.
- Use this adapter in place of the bare Executor. Run `run.tick()` after each fresh Runner sample, fast enough for the approved buffer and observation age, at least four times per second. Call `run.close()` on exit. The integrator supplies the controller interface described above. Its `start` only arms one empty buffer under the expiring permit. It must never run a second program alongside the predictions.
- `needs_chunk(attempt)` returns a boolean. `observe(attempt)` returns a monotonic capture timestamp, seven measured values per arm in model order (left then right for a pair) and a dictionary from approved Station view to resized JPEG bytes. Supply synchronized, fresh inputs. Each `limits` pair gives a lower and upper bound in the controller’s verified model units. Include the gripper last in each group of seven. Use the same order for `step`.
- `submit(attempt, sequence, captured_at, hz, rows)` must atomically recheck the permit, sequence starting at zero, capture age, current pose and all local restrictions before acknowledging with True. It receives at most half a second of setpoints. The controller enforces its own limits, holds on an empty buffer and purges outstanding motion on cancellation. Withhold further requests as the task finishes, and report the cycle through Runner. Results arriving after a stop cannot restart it.
- `calls` limits inference requests over this adapter's lifetime. Configure billing limits with the provider too. On expired input, unexpected output, missing acknowledgment, request failure or exhausted allowance, the adapter withdraws permission. Investigate before a fresh start. It never resends an uncertain command. No physical setup or live cloud call was used to validate this release.

### Locally hosted OpenPI on paired YAM arms

For a model that runs inside the controller itself. One on another computer uses [the open model](#two-yam-arms-with-an-open-model) below.

`station.openpi_yam.OpenPiYamRun` connects an already provisioned `pi05_yam` policy to the same registration, selection, approval and local control process. In the Dream example replace `DreamRun` with `OpenPiYamRun`, remove `checkpoint` and `model_version`, then add `version`. Use the verified 64-character lowercase SHA-256 digest of the deployed manifest covering the actual task weights, normalization statistics, configuration, library revision, view preprocessing and physical units. At launch pass `acquire=load_verified_policy` instead of a key. The adapter includes no model, license, or physical qualification.

- The trusted controller provides `load_verified_policy(version)`. Only return the qualified policy for this exact task. Never substitute base weights. The lease exposes `version`, `layout="pi05_yam.absolute-joints.v1"`, `hz`, `infer(observation)` and `close()` to release that attempt's resources. Provide OpenCV and NumPy in the controller environment.
- Map `cam_high`, `cam_left_wrist` and `cam_right_wrist` to the approved synchronized views. The adapter presents `images` as channels-first RGB, a 14-value `state` and the approved `prompt`. Check the [YAM configuration](https://github.com/RoboColosseum/robocolosseum-finetune-yam/blob/main/configs/openpi/yam.py) and [Aloha transforms](https://github.com/Physical-Intelligence/openpi/blob/main/src/openpi/policies/aloha_policy.py) against the installed version. Return finite floating-point `actions` shaped `[N, 14]` in absolute commissioned units, left then right. Resolve any transformations inside the pinned policy.
- Verify the physical safeguards at the installation. Offline fixtures cover the adapter interface only. Finding a public model or selecting a benchmark in Office cannot authorize motion. Releasing a session does not guarantee that rented infrastructure stops billing. Check actual provider invoices.

### The robot's own page: it says its job, and one Start

`python -m station.robot FOLDER` is the program that holds two YAM arms for the first tries. Its page opens on the robot's computer and nowhere else, and it is the same one for an arm on a desk (`station.desk`). The robot speaks for itself.

| The page says | What is there |
| --- | --- |
| "I put the jars into the tray, six in each." | A job that is there already is the heading, and nobody types. **Start**, and above it what has to be so before every press. **Do it differently** opens a field |
| **What should I do?** | Only a robot without a job asks, in one field |
| "Putting jar 4 into the tray." | The picture, one line of what it does now, how much is left where the job can say it, and **Stop** as a bar at the lower edge |
| **Stopping**, then **Stopped** | The second only when the arm stands still. Then **Bring my arm back** |
| **Done**, **I could not pack this jar**, **Is it done?** | What the AI says about it, and what a person can do. On somebody's own bench a field for the next thing |
| **Is it right?** | Only for a job that is done with one thing after the other, until it does the rest by itself. **Yes, next one** goes on with the same press. After three in a row it is **Yes, do the rest** |
| **I look around** | The first time in a new place, and after a camera was moved. Then it starts with the job by itself |
| **Cut my power now** | By itself, when nobody can stop the arm any more |

Everything else lies under **Details**: the whole job, photos, the job file, lessons, whether the last try was right, cameras, each step, earlier tries, a word to the AI while it works, and folding the arms by hand. Only on somebody's own desk also the AI, seconds and dollars.

- **A button that moves the arm hears nothing in its first second, and never the Enter key.** It never stands where Stop stands. Stop and Esc work at once. A Stop that the program has not heard is said again until it has.
- **Behind a guard** somebody ticks before the first movement of a session, and again after half an hour without one, that nobody is near. On a desk the sentence over Start says how far away people have to be.
- **The AI makes a clear job of what a person says**, in one call (`station.fill`): the job in the robot's own sentence, what to put out, right when and wrong when. When there is a job, it also says whether this is another one, the same one done differently, or only a hint how to do it better. It makes nothing up: a part with a number or a colour that nobody said is thrown away. Without an answer within 12 seconds the words alone have to do.
- **Another job never inherits.** The earlier one goes aside with its lessons and photos (`jobs/`, as job files), and comes back when somebody says it again in the same words.
- **No word about a job is fixed in the program.** `job.md` brings it: "In one sentence", "Put out", and "Also before every press" ("and the machine stands still").
- **The words for switch, plugs and distance come from the kind of arm**: `assets/arms/NAME/words.json` with its drawings, by the arm's name, or `words` of the arm's own program. Where an arm says nothing, the sentence is left out.
- **The one line** comes from the AI's own calls: each has a word for it (`say`) and how many come after it (`left`). A call without it is told from its steps (`station.plain`), which also has the one sentence for each thing that goes wrong.
- **Which camera is which**, on a desk, the AI sees by itself. The computer's own camera and phones are left out by their names, before they are opened. Without a camera above it says so and waits until there is one. A person is asked when the AI cannot tell, when it sees it otherwise than last time, or when a camera has no name (`station.whichcam`).
- **What it could not do counts as not right** without a question. That it is right only a person says: with **Is it right?**, or under Details.
- `python -m tests.browser.states` shows every state of the page with made-up data.

**No real arm has been moved with this yet.** It ran with simulated arms and with real AIs. The camera, guard and arm connections for real hardware are written after their makers' documents and tested against stand-ins only: `examples/virtual_box.py` is a pretend ABC Box, down to the messages of its motors, and this program runs on it unchanged.

**The job is a folder**: `job.md`, which anybody can read and change, and photos. **Save this job as a file** makes one zip of it. Open it on the next robot and it starts with what this one learned. Camera places, limits and keys stay with each robot, because they are measured there.

**The customer can write the job on Fullshift's page** and approve it there (`station/approved.py`). The answer to the check-in then names that job and its version, and the robot fetches the whole of it once (`POST /robot/job`). It takes it over between two tries, never during a try or a batch, and keeps the lessons of the same job. Another job's folder goes to `jobs/` and gives its lessons back when that job returns. If somebody wrote or changed the job at the robot, nothing is overwritten: the page shows both and a person chooses. `One round` says what the robot does from one start to its finish, `Over when` how it sees that nothing is left.

**Which AI thinks for the arms is chosen in Fullshift's Office, never here.** The program checks in every 20 seconds, and at once when something happens (`POST /robot`), hears its name, kind, address, model, key and price, and uses it from the next try on. The entry may also say how long it thinks (`"think": "low"`) and how it points (`"points": "yx1000"` for Google's models, which always give [y, x] from 0 to 1000). A price may say what repeated text costs (`"cached": 0.1`). The page never shows any of it. Without an answer from the Office the last one stays.

| Kind | What it is |
| --- | --- |
| `chat` | Any AI behind the usual chat API that can see and call tools. It reads the whole job with its photos and lessons, and says in metres where a hand should go |
| `act` | Open robot models behind an `/act` address, such as Amazon FAR's Ora (Apache 2.0). They give the movement itself and get one short sentence of the job. The computer must be near: Ora sends a sixth of a second at a time |
| `openpi` | Open robot models behind openpi's websocket, such as our own trained π0.5 |
| `dream` | Dream-1, for our own tests only: its [API terms](https://platform.dreamlabs.ai/legal/api-terms) (10.7) do not allow paid work without another agreement |

Astra (`gpt-6.3-astra`) and Sol (`gpt-6.2-sol`) use the existing `chat` settings with the base URL `https://api.openai.com/v1`. Station sends the tools and thinking setting through OpenAI Responses. It requests `store: false` and passes encrypted reasoning back only within the current conversation. It discards old pictures as new ones arrive.

**A robot model can have a boss.** It is quick, but it understands one short sentence and knows no rules. So the Office may send a second AI with it, in the field `boss`: a `chat` AI, described like every other one. The boss has the whole job, the rules and all tools of a chat AI, and one more, `task`, which gives the robot model one short sentence such as "Put the red block in the white tray".

- **A task ends** when the model says that it is done, 1.5 seconds after a hand has let go, when both arms are back in their start pose, when something goes wrong or a person says something, when a motor is too hot, or after 45 seconds. The arms stay where they are, and the boss gets the reason and new pictures. It is told never to believe "done" without looking.
- **The model hears only that sentence.** The program gives it no rule and no word of a person. While something is open, `task` is refused and the boss does with `move` what the rule asks for.
- With empty hands the arms go back to their start pose before each task, because such models have learned to begin there. With something in a hand they begin where they are. Whether a real model can do that has to be tried.
- If the boss cannot be reached, the try ends and the arms go back, as with every AI. The model never works on alone.
- A try costs the boss's words and the model's hours. It counts under the one name of the entry, so give a model with a boss a name of its own in the Office.

Without the field a robot model works alone, as before. All of this ran with scripted bosses and pretend robot models only.

**What an AI can do**: look, ask where a point of a picture is, move the hands in steps, ask the person, finish. It cannot send setpoints. Station plans each way, checks all of it for reach, speed, the other arm, the table and the walls, and refuses with a reason before anything moves. `station.pair` checks it once more and moves only while its permit is renewed.

**When something is wrong both arms hold, as long as they have power.** The page says why, and which arm and joint it was. The first rule is always the same: **leave the door shut, because the arms can drop when it opens.** Somebody looks from outside and lets the arms go back by themselves, slowly and under the same checks. Folding them back by hand is only offered on a real robot once the installer has tried it there, or once every arm has lost its power and lies down already. Arms that stand stretched out get hot, so they also go back while an AI thinks for longer than 40 seconds, and a job ends at 75 °C.

**An opened guard or a pressed stop drops both arms**, because it cuts their power, unless they lie in their start pose. An arm falls alone when one of its motors fails or its cable comes out, and the other one holds. Then nobody goes to them, and Fullshift is called: a pressed stop lets the other one down too. Once both lie still, choose **Fold the arms by hand instead** under Details, fold both arms, shut the guard and press **They are folded**. The program then connects them again by itself, and each hand closes and opens once. Between two tries the arms lie folded. When somebody opens the guard then to lay things ready, only the hands nod down a few centimetres, and **Start** connects them again..

**Who hears of it.** Fullshift's Office hears within a second why the arms stopped (`station/bell.py`), again and again until it has heard, and once more when the arms are back. Every reason is one word of `station/stops.json`, with its sentence and with who has to come. The Office has a copy of that file and of `station/names.json`, the names that are taken out of what an AI says before the site reads it. While arms hold stretched out, 65 and 70 °C are told as well, and the page says how long it is until 75 °C at that pace. Before the program ends it says goodbye, so that a silent robot is one that lost its power or its internet. A computer that died in a job says so at its next start. Nothing of this waits for an AI, and the arms never wait for the Office. An Office that does not know these words yet still gets the check-in it knows, and is tried with them again every ten minutes.

**Pictures of a stop** go to the Office only once the site has said yes to it on its own page there. From then on `station/past.py` keeps the last half minute of a try in memory: a picture a second from each camera, and five times a second where the arms are and how hot. When the arms have stopped, up to 18 pictures from 20 seconds before until two seconds after go into the folder of the try (`tries/…/stop`), with those readings in `past.json`, and to the Office when it asks (`POST /robot/pictures`). It may ask for new ones once more, never for more than 25 in all. With them go the names of the last ten tools that the arms' AI used, and none of its words. A camera on a hand is sent whole. Of one that stands still only the inside of the box is, and nothing at all until somebody has clicked its two corners on this page (`"inside"` in `cell.json`). All of this runs beside the arms and beside the check-in: a slow line, a full disk or a broken camera delays neither. Simulated arms send no pictures.

**The red button** stands at the top of every page: somebody is hurt, or there is smoke or fire. It says whom to call before anything is sent, so it also helps without internet. The arms stop as with **Stop**, and no try starts until somebody at the robot writes a name and ticks that the emergency is over. The name stays in `alarm.json` on this computer.

**Another AI watches along** while the robot works, on a desk and behind a guard (`station/along.py`, `station/watch.py`). It only decides: every 2 seconds it gets the newest small pictures and a few closed questions, and answers with chances. What follows from that is fixed here:

| It sees | What happens |
| --- | --- |
| A person's hand or arm at the robot, sure in two answers running | The arms are held at once, just as by Stop. A person has to press to go on |
| A camera is covered, dark, frozen or was moved | Nothing moves until it is clear. After 30 seconds the try ends with one sentence for the person |
| Something fell, was pushed away or stands wrong | No stop. The AI at work hears it with its next answer: "The watcher saw: the red cube fell, slipped out of the hand or was pushed away. Now it is beside its goal." Where a robot has rules for trouble (below), its rule counts |
| Something strange lies on the table, or a thing is damaged, sure in two answers running | Asked only where a robot has rules, and then the rule counts. What looked so from the start is how it is there |
| Nothing has moved on for 90 seconds, or a grip failed a third time at one place | The AI at work hears that too |
| It is not sure, or there is no answer | Neither "all is well" nor a stop. After five looks in a row a person reads one line |

It costs about 50 cents for an hour of work. Every look is in `looks.jsonl` beside the try. Fullshift's Office chooses this AI (`.checker.json` in the robot's folder, as `decide.make` takes it). Without one, or without the internet, the robot works as before and the page says "Nobody is watching along". **It is a help and protects nobody:** a hand is seen some seconds late, or not at all.

**What it notices by itself**, without anybody measuring anything:

- **Before every try** (`station.placed`, a third of a second): a camera that gives no new picture, sees only black or plain white, or no longer stands where it stood. A camera that measures distance is checked by the height and slope of the table, also one on a hand. One that stands still is also checked by the edges in its picture, and so are the feet of the arms in it. A camera that is too far off refuses the start, or the robot looks for it by itself where it had found it before (`station.knowing`). A small shift is only said.
- **During a try** (`station.agent`): a hand that lost its part, slid open, sticks, squeezes much too hard, or stopped more than 2.5 cm from its place, and a hand's camera that does not fit its arm. The AI hears it at once, and the page shows it after "I noticed", during the try and with its result. **Done** is refused when no arm has moved or a hand is stuck.
- **In the morning**, for a minute (`station.health`): **Check the robot first**, under Details, makes one small slow movement of each joint under the same distance checks, and says what is wrong and what to do, or "All fine". It also asks that the guard was once seen to cut the power, and no try starts before that.
- **From try to try**: a few plain numbers against this robot's own last days. They warn and never stop anything. **Take it as usual from now on** begins anew after a repair.

The Office hears why the arms stopped (`station.bell`), and now also why a start was refused. What Station only noticed in a try that went on stays on the page.

All limits come from simulated arms and drawn pictures. Nobody has compared them with a real robot yet. `python -m examples.trouble` puts about 300 troubles into the real program, and `python -m examples.trouble.days` plays whole days.

**When something else goes wrong the rules of the site count** (`station/rules.py`, for robots behind a guard). One line is one rule: when, what to do, anything more, whom to tell.

```text
Dropped: pick it up first. A dented case goes to the red tray. Tell nobody.
Dropped glass: leave it. Tell the manager.
The box is full: ask.
```

- **Where they stand.** Every robot brings ten basics. `house.md` in its folder holds for all jobs there, and the part "If something goes wrong" of `job.md` for its own job. The most careful one counts, and none reaches the guard, the stops or the limits. Under **Details** a person says a rule in their own words or shows a photo of their sheet, reads what the robot will do, and says yes once.
- **What to do** is one of six: go on, pick it up first, set it aside, leave it, ask, stop. The AI hears the rule at that moment. Until it is settled a hand takes nothing that the rule does not allow, and the job cannot end as done.
- **Who notices it.** The hand feels a lost part and grips on nothing. The AI that watches along sees what fell, a strange thing on the table and a damaged one, where it is sure in two answers running. The AI at work reports the rest, so it can miss it. If the watcher was wrong the AI at work may say so, and that is written down.
- **The page** says it in its own words: one line while the robot works, one sentence after it. Nobody presses for having read it. After a stop nothing starts until somebody has pressed **It is put right**. All of it is under Details as **What went wrong**, and in `log/log.jsonl`, where a line that somebody changed later is noticed.
- **The program tells people, never the AI**: with the check-in in one more field, `events`, and after five minutes without a press the next one in the line. An Office that does not know the field gets the rest, as before. Where the arms stopped, or a batch ended and calls somebody of the site, the rule does not call the same person again.
- **In a batch** a round with trouble never counts as right. If something fell and lies aside now, the batch goes on: the next rounds hear what lies there and where, no hand may take it, and the checker does not count it as left. It ends after two rounds in a row with trouble, and at anything broken, strange or for a person. At the end the page says what lies aside and why (`"aside"` in `batches/`).
- A robot model hears no rules. With a boss it stops and the boss does what the rule says. Without one the arms go back and a person takes over.

An arm on a desk has no such rules. `python -m examples.rules_kept` makes trouble in the simulated cell and says from the simulation whether the rule was kept. All of it ran with scripted AIs and simulated arms: **no real AI and no real arm has tried it.** The site stays responsible for its own safety.

**This page protects nobody.** It may only be used with the closed guard, its stop button outside and a person watching. It gives no permission for paid or unattended work: that still needs the approved setup further down.

#### One press, a whole batch

Once a job says what **one round** is and when it is **over** (`## One round` and `## Over when` in `job.md`), and a person has marked three tries in a row right with these words, cameras and arms, **the same Start does all the rest**. There is no other button for it: the program knows whether a press is one try or a row of rounds (`station/batch.py`), and the page says which. Each round is a fresh start of the AI with the job and the newest pictures, so an old mistake is not carried along.

After each round the program decides, and no AI alone. It believes that a round went right only when the AI that worked says so **and** a second AI, the checker, sees it in the pictures. It begins another round only when both see something left.

| After a round | What follows |
| --- | --- |
| Right, and something is left | The next round |
| Right, and nothing is left | The end, all well |
| The AI says that it did not work | Once more with a fresh start. Twice in a row: it stops |
| The checker says no, or is not sure | A second look, with new pictures of all cameras and the question the other way round. Still not yes: it stops and asks a person, with the picture |
| A hand, something strange, something fallen, a moved camera, no clear picture | It stops, after a second look. A hand that is plainly there: at once |
| The guard was opened (also for a moment between two rounds), a hold, Stop, no answer from an AI, no new picture | It stops |
| More than 2 of the last 10 not right, 60 minutes, 100 rounds, or as much as it may use | It stops |
| Warm motors | They rest until they are down to 50 °C, then it goes on by itself |

**A batch that has stopped never starts again by itself.** Somebody looks and presses **Go on**, also after the program ended in the middle. **Stop** holds both arms at once. **Stop after this one** lets the round end first. Every round is kept as a try with what the checker said, and every batch in `batches/`. If somebody has to come, Fullshift's Office hears it within a second (`station/bell.py`, the word `waits`), although the arms rest. If nobody has pressed after five minutes, its phone rings.

**The checker** is one of the AIs that only decide (`station/decide.py`). Fullshift's Office sends it with the check-in as `"checker"`, beside `"ai"`, and the page never shows it. Its questions and the lines between yes, no and not sure are in `station/check.py`. They were set with pictures of the simulated table, so they have to be measured again with real ones. **No batch has run on real arms yet.**

**Measured on the simulated table, 30 December 2026.** Six batches with 41 blocks and cans: 35 right, 5 cans knocked off the table, 1 not reached. The checker saw every fall. In three of four cases the AI that worked had not noticed it and reported that all was well. No batch stopped without need. One thing took 85 seconds and 6 cents on average, of which the checker cost less than a tenth of a cent. On 72 drawn pictures that no wording had been tried on, it missed one of 35 needed stops: a block lying on the rim of the tray. It sees a camera that was pushed by a few pixels only by half, so `eyes.moved()` has to notice that. Trouble that begins right after a check is seen after the next round.

`python -m examples.batch_troubles FOLDER --url ... --model ... --trouble tape` runs a whole batch on the simulated table with trouble in the middle, and counts what went through and what stopped it.

#### One small arm on a desk

`station/desk.py` gives the same page, job and tools to a hobby arm that takes a place and a time instead of a hundred setpoints a second, such as Hiwonder's NexArm. There is no guard, so its rules are others:

- **A person stands beside it** and starts every single try. Stop on the page, Esc on the page, Enter in the program's window and the arm's own power switch all stop it. The arm then stays where it is, and only a press brings it back. A page that is closed for 12 seconds stops it too, because its Stop button is gone. A window around the page that hears Esc from everywhere sets `window.fullshiftWindow = true` before the page loads, and then nobody is told to keep the page in front.
- **Nothing moves when the program starts.** The AI looks at one picture of each camera and says which is which. A person is asked when it cannot tell, or sees it otherwise than last time.
- **The cameras learn the desk from the hand itself.** On the empty desk the closed fingertips go to a few places, and a person clicks the tip in each picture. After that `where` gives metres in the arm's own numbers, for things about 2 cm high. A camera on the arm only shows how things look.
- **"Done" is only believed when a second look agrees.** An AI that only decides (`station/decide.py`) compares the pictures from before and after with the two questions by which Fullshift's Office judges finished work. The AI that works hears a no and may go on, twice.
- **Every try is kept**: pictures of all cameras before, during and after, what the AI said and asked for, seconds, tokens, dollars, and one film of all cameras side by side.

The program of the arm brings a small object with `read`, `plan`, `go`, `rest` and a few more, described at the top of the file, and opens the page with `desk.serve(desk.Desk(folder, arm, cameras, ais, second))`. It needs `numpy pillow opencv-python-headless imageio-ffmpeg`. Station has been tested with made-up arms and cameras only. The limits of a real arm belong into its own driver.

#### Try it without a robot

```bash
python -m pip install i2rt==1.4.11 pillow
```

```bash
FULLSHIFT_AI_KEY=... python -m station.robot --practice --url https://address-of-an-ai/v1 --model its-name
```

Two simulated arms, a table, three things and a tray, with the maker's own arm model and gains. For a batch add `--things 8 --checker gemini-decision-2`: eight things, one for each round. On a computer without a screen set `MUJOCO_GL=egl`. Grip, weight, light and heat are guesses there, so it shows whether an AI, the instructions and the checks work together, and never that a job works. Robot models have only learned from real pictures and are refused in practice, also with a boss.

#### It gets to know the place by itself

With a camera on a hand that tells distances, nobody has to describe the place: a table, two tables of different height, a shelf, bins, a slope, the opening of a machine, a post, a cart. The first **Start one try** begins with "I am getting to know this place". The hands look around, each time only through room that a camera has already seen empty, until nothing more comes of it, or for 40 looks. Then the AI says once what the places are called, and the program ties each name to a surface: where it is, how large, how high, how level, how high its walls are and how much room there is above it. The page shows these names in the robot's own pictures, and you can put one right.

Before every later try the robot goes back to the few spots that showed the most, compares, and forgets and looks again wherever something is not as it was, whether or not the AI called it movable. If one camera keeps contradicting the map, it was knocked, or something keeps moving in front of the robot. Then the arms go home and the try ends with a sentence that says what to look at.

- **What no camera has seen counts as solid** for the hands. Walls, posts and shelves need no ruler. Only the upper arm and the forearm still swing by the room and the blocks of the setup where no camera looked.
- **Keep 10 cm around both arms free in their start pose.** No camera can check that before the first movement. In the simulator this was the one way in which an arm touched something while it looked around.
- **Clear glass and mirrors are not seen** by such cameras: they look like empty room. The AI is asked to outline them, before the first movement and again when it names the places, and the program closes the room there. Without an AI that finds them, or where it misses one, nothing protects them but the arm's own stop when it does not follow. Black and shiny things are seen in part, and what was not measured stays closed.
- What a hand holds is taken for a ball as large as the hand was high over the table when it closed. It touches nothing on the way, but where it was taken and where it is let down from above. A long thing reaches further than that, and nobody knows.
- A camera that was knocked by 3 cm and 5 degrees was noticed in 16 of 20 simulated rounds. A smaller knock mostly passes. A thing that moves by itself, such as a running belt, is not followed.
- **Without a distance camera on a hand there is no map.** The robot then works as before: on the table of the setup, with the room and the blocks that somebody measured. Two looks from beside each other in place of distances were tried. They showed a third of a table with a strong grain and nothing of a shelf or a bin, so that is not in it.

**Leave it off on a real robot until a person has watched it there.** In the simulator one UR5e folded its hand camera against its own forearm, and that is not repaired yet. It is off until somebody installs what it needs: [Open3D](https://www.open3d.org) (`open3d-cpu` on Linux, `open3d` elsewhere), and [OMPL](https://ompl.kavrakilab.org) (`ompl`, Linux) to find a way round things. Without Open3D everything is as before: the table of the setup. `--place shelf` practises it, with cameras that have the faults of real ones. **No real camera or arm has done this yet.**

#### Set up a real one

The arms' maker talks to them over Linux only, so this needs a computer with Ubuntu beside the robot. I2RT's ready-made [ABC Box](https://i2rt.com/products/abc-box) and [YAM Box](https://doc.i2rt.com/products/yam-box.html) have one inside. Neither has been tried with this, only a pretend one. Both come without a guard and with their stop button between the arms, so a second one outside is needed. The YAM Box ships with the password `root` or `123`: change it on the first day.

Station knows whole setups by name, each with its own driver, sizes, cameras and limits (`station/setups.py`):

| Name | Setup | Tried |
| --- | --- | --- |
| `two-yams` | Two I2RT YAM arms on a table | simulated |
| `abc-box` | I2RT ABC Box | simulated |
| `yam-box` | I2RT YAM Box | simulated |
| `one-yam` | One I2RT YAM arm on a table | simulated |
| `two-piper`, `two-arx`, `aloha`, `two-lite6`, `droid`, `fr3-duo`, `two-so101` | [Other arms](#practise-with-other-arms-and-cameras) that Station has no driver for. It does not start real ones | simulated |
| `own` | Anything else, written down whole | nothing |

1. Install `i2rt==1.4.11 pillow pyserial opencv-python-headless`, and `pyrealsense2` for RealSense cameras, on the robot's Ubuntu computer. [Connect the folder](#connect-this-computer) to Fullshift's Office, then start `python -m station.robot FOLDER`. **The Office says which setup this site bought**, and the program compares it with what is plugged in. Without the Office, write `FOLDER/cell.json` with `{"setup": "abc-box"}`.
2. `cell.json` holds only what differs here. **Any camera will do**: a USB one (`"/dev/video0"`), one on the network (`"rtsp://..."`), a RealSense (`"realsense:serial"`), or your own (`"module:function"`). Add as many as you like, and set one that the setup has to `null` to leave it out. Another maker's arms need a driver: a function `"module:function"` that opens one port and gives an object as `station.pair` describes it. For example:

   ```json
   {"setup": "two-yams", "cameras": {"above": {"source": "/dev/video2"}, "wrist2": null}}
   ```

   **Nobody measures or clicks anything.** The first time somebody presses Start, the robot gets to know the place by itself, in about three minutes, and then does the job. Its hands go to fifteen places or more, high and low in turn, and open or close there. They stay 15 cm over the table, and go lower only where a camera on the hand has measured what lies below. Every still camera sees the fingers change, and the arm knows where they are. So OpenCV finds where the camera stands, its lens if it does not tell that itself, and where the right arm really stands (`station.selfsee`). A RealSense on a hand sees the same marks on the table from several sides, which shows how it really sits there and how high the table is. Five of the places are kept out of the sums and have to come out right. Before every start Station compares what the still cameras see with what they saw then, and measures again by itself if one was moved (`station.knowing`). If it cannot, the page says in one sentence what to do, such as "Something covers the camera above", and only then offers to click points of the table by hand.

   A still camera is good to 2 cm as a rule and 3 cm at worst: it is there to find things. The hand cameras are there to grip them, to 5 mm. Without a camera on the hand that measures distances the AI is told to go in small steps, by sight. [A D405 is made for 7 to 50 cm](https://realsenseai.com/products/stereo-depth-camera-d405/), so the one above the ABC Box, about a metre from the table, is used like any other camera.

   What no camera can tell stays as the setup says it: how much room the closed guard leaves, and where a post stands. The site needs at least that much room. Only a setup that is written down whole (`own`) still asks for a ruler. Once the site has said yes to pictures of a stop, somebody also clicks the two corners of what Fullshift may see of a camera that stands still (under Details).
3. `guard` is a USB serial plug. Its RTS pin goes through a spare contact of the safety relay to its CTS pin, so the program sees whether the guard is shut. **The relay itself has to cut the arms' power.** This wire only tells the program. Name the plug as it stands under `/dev/serial/by-id`: that name stays when it is pulled out and put back. With `"stop": true` a second wire tells a pressed stop button from an open guard: the plug's DTR pin goes through a spare contact of the stop button to its DSR pin. Without it both read as "the guard is open or the stop is pressed".
4. Write whom to call into `cell.json`, if it is not 911: `"emergency": "112"`. The other numbers come from the Office. Write `"hands": "tried"` only after you have folded the arms by hand here with this relay: until then the page does not offer it while an arm still has power.
5. Put both arms in their start pose, folded back on their stops, before every start of the program. **They fall when it ends in any other pose.**

### Two YAM arms with an open model

`station.open_model.OpenRun` and `station.pair.Pair` run one commissioned pair of I2RT YAM arms with an open policy on a computer that Fullshift runs. The policy answers with short stretches of setpoints. `Pair` checks them and plays them on the arms. The model's computer never reaches an arm, and no job starts before the usual approvals and the local start.

**No real arm has been moved with this yet.** It was run against I2RT's own simulated arms in MuJoCo, and against the recordings of 75 public runs of π0.5 on two YAMs (see [Check it without arms](#check-it-without-arms)). Neither shows a grasp. The first real installation needs the physical trial that every new setup needs, with somebody at the stop button.

#### Before anybody is near the arms

- **Starting the program moves the grippers.** I2RT's SDK closes and fully opens both of them to measure them, whatever the guard does. Empty them, keep hands away and close the guard first. A part left in a gripper falls, and the gripper then takes its width for closed.
- **Ending the program drops the arms.** YAM arms have no brakes. When their power is cut, or 0.4 seconds after the program that holds them ends (Ctrl-C, a closed terminal, a restart of the computer), they sink, and fast. After a hold the program therefore goes on holding them and does not end by itself. Bring both arms to rest or support them before you end it.
- **An arm whose own control has failed falls.** On a motor error or a lost bus the maker's software lets go of that arm. Station can only hold the other one.
- **Swapped cables go unnoticed**, and the check of the distance is blind then too. Prove `wrongArm` in the physical trial, before the first job.

#### The model's computer

Serve a fine-tuned checkpoint with openpi's `scripts/serve_policy.py`. That server checks no key and listens on every network: bind it to 127.0.0.1 and put a proxy with TLS and a key in front, unless it runs on the controller computer itself. Give its training configuration `policy_metadata={"version": "..."}`, and a new version for every new set of weights. A server that names another version gets no picture. `OpenRun` first asks one question with black pictures and waits up to three minutes, as a server that has just started answers its first question slowly.

The expected input is openpi's Aloha format with `adapt_to_pi=False`: `cam_high`, `cam_left_wrist` and `cam_right_wrist`, and 14 values, the left arm first, six joints in radians and the gripper from 0 (closed) to 1 (open).

#### The arms and the program

Use two standard YAMs with a `linear_4310` or `crank_4310` gripper. The maker marks this arm with a warning for high duty-cycle production, so check the hours of the job with them first. The controller computer needs `i2rt==1.4.11 msgpack pillow "websockets>=15"`. The openpi client package cannot be installed beside I2RT's.

```python
import time

from i2rt.robots.get_robot import get_yam_robots
from i2rt.robots.utils import GripperType
from station import deployments
from station.manufacturer import Controller
from station.open_model import OpenRun
from station.pair import Pair
from station.workcell import Runner
from station.yam import Gap, Yam

gripper = "linear_4310"  # from the type plate. The arms cannot tell
arms = get_yam_robots([{"channel": left_bus}, {"channel": right_bus}], gripper_type=GripperType(gripper))
left, right = map(Yam, arms)
apart = Gap(gap=0.05, right=measured_place_of_the_right_base, turn=measured_turn, gripper=gripper)
assert apart.fits([left, right])
health, job = Controller.from_package(), Runner.from_package()

shared = dict(limits=measured_ranges, step=([0.08] * 6 + [0.15]) * 2, max_age=0.6)
pair = Pair(left, right, cameras=newest_pictures, interlock=guard_is_closed, apart=apart,
            home=start_pose_of_the_demonstrations, **shared).run()
options = dict(guard=pair, server=approved_wss_address, model=approved_model, model_version=approved_version,
               views={"cam_high": "above", "cam_left_wrist": "robot", "cam_right_wrist": "wrist2"},
               hz=30, horizon=50, calls=maximum_calls, **shared, **the_rest_as_for_one_arm)

# Once, after the physical trial: OpenRun.describe(job, **options) and deployments.register, as above.
deployments.selected(job.folder)
run = OpenRun(job, key=model_key, consent=approved_provider_and_site, **options)

def report():
    job.tick(lambda: {**installed_tool_and_program, **pair.report()})

try:
    while not run.closed:
        health.tick(arms, results=read_service_results)
        report()
        run.tick()
        time.sleep(0.05)
finally:
    try:
        run.close()
    finally:
        pair.close()
        report()  # so that Station records the job as interrupted
        print("On hold:", pair.fault or "the run has ended", "- the arms stay up only while this program runs.")
```

- **`interlock`** is read a hundred times a second and must answer at once. It is True only while the guard is closed and the stop is released. It backs up the hardware stop and never replaces it.
- **Any doubt holds both arms, under power**: an open guard, a permit that Station stopped renewing, an arm that trails its setpoint too far or presses on something for half a second, arms closer than half of `gap`, a refused movement or a camera that sends the same picture twice. The gripper keeps its last setpoint, so it does not let go. An arm that was stopped on the move with something heavy in its gripper can still sink a few centimetres.
- **To go on after a hold**, read `pair.fault` and leave the door shut: without power the arms drop. Somebody looks from outside that nothing is caught and nobody is near. Then call `pair.again(confirmed=True)` and plan the way back to the start pose. Only arms that have lost their power and lie still are folded by hand: call `pair.free(confirmed=True)` first. Then make a new `Pair` and a new `OpenRun` with the same arms, and start locally again. Never end the program for this.
- **Opening the guard ends the run, also between two jobs.** Bring parts in and take them out without opening it.
- **Start pose.** Both arms must be in it, put there by hand, before `Pair` is made. A job is over when an arm has left it and both are back for `rest` seconds. Use this only for a task whose demonstrations end there, and set `rest` longer than their longest pause in it. In the installation trial use `pair.report(keep=True)` until the review is saved.
- **`newest_pictures`** returns when the oldest of its pictures was taken, by `time.monotonic()`, and the JPEGs by their role in Station. Take the time where the picture is taken, never where it is read. `robot` is the camera on the left wrist and `wrist2` the one on the right: cover one lens and see which picture goes dark.
- **`limits`** are the ranges of all demonstrations with a little room. Ranges from a few runs stop good work. A joint outside them, or one that asks for more than twice `step` at once, is refused. A gripper is only slowed, as people close it in one jump.
- **`step`** times `hz` is the top speed of a joint: 0.08 at 30 a second is 2.4 rad/s. The arms need room to stop, so a faster step needs a wider `gap`. Start the first trial much slower.
- **`Gap`** knows the two arms and where you say they stand: `right` is the right base seen from the left one, in metres forward, to the left and up, and `turn` how far it is turned to the left. It knows nothing of the table, the fixture or what a gripper holds.
- **An arm can press before it is noticed.** A joint that is less than 0.15 rad (0.3 at the wrist) from where it is wanted counts as arrived. In the simulator an arm 0.45 rad from its setpoint pressed with about 48 N.
- **The approval covers** the model, its receiver, `limits`, `step`, `home`, `near`, `rest` and the values of `Gap`. A change needs a new one.
- **Cost.** A rented computer costs money for every hour it is on, also while the arms wait. Record that as a cost, not per call.

#### Practise with other arms and cameras

`python -m station.robot --practice` opens the page of a simulated cell. Two choices change what stands in it:

| | | |
|---|---|---|
| `--arms` | `yam` | two I2RT YAMs, by their maker's own model. Without a choice it is these |
| | `yambox` | the same arms as they stand on I2RT's YAM Box, with its lower camera. The size of the post and the housing between them is guessed from pictures |
| | `ur5e` | two Universal Robots UR5e, 90 cm apart, each with a plain gripper that opens 85 mm |
| | `piper` | two AgileX PiPER, 60 cm apart, with their own gripper, 70 mm |
| | `arx` | two ARX L5, 60 cm apart, with their own gripper, 88 mm. Benchmarks use the X5, which differs by less than a centimetre from joint to joint and has no model here |
| | `aloha` | ALOHA 2: two ViperX 300 S face to face, 94 cm apart, with their own gripper, 58 mm |
| | `lite6` | two UFACTORY Lite 6, 60 cm apart, with their own gripper. It holds only what is 24 to 36 mm wide, so the things are smaller |
| | `fr3` | one Franka FR3 with the UR5e's plain gripper, alone at its table as in [DROID](https://droid-dataset.github.io/droid/), the setup of the [RoboArena](https://robo-arena.github.io/) benchmark |
| | `fr3duo` | two Franka FR3 on Franka's own mount for a table, with the UR5e's plain gripper. The [DuoBench](https://duobench.github.io) benchmark uses this pair, with other grippers |
| | `so101` | two small SO-101 arms of [LeRobot](https://huggingface.co/docs/lerobot/so101), 40 cm apart, with their own gripper |
| `--cameras` | `wrists` | one above and one on each hand. Without a choice it is these |
| | `above` | only the one above |
| | `side` | one above and one at the left edge of the table |
| | `wrist` | one above and one on the hand, for one arm |
| | `droid` | one on each side of the arm's foot and one on the hand. Without a choice `fr3` has these |

The job, the tools, the limits and the page stay the same. The AI hears where the arms stand, whether they are soft or stiff and which cameras there are. The count of right tries starts again with each choice.

- All but the YAMs need `pip install mujoco-menagerie==2026.12.10`, and the internet once for each arm, to fetch its model (up to 32 MB). The models are Google DeepMind's. PiPER is under the MIT licence, the UR5e, ARX, ALOHA 2 and Lite 6 are under BSD-3-Clause, the FR3 and the SO-101 under Apache-2.0. They stay in that package's own folder and are no part of Station.
- **Only the YAMs can be real arms.** Station has no driver for any other and none of their numbers was measured on one: the gains are those of the models, and the gripper of the UR5e and the FR3 is made of boxes. A real one also has its own limits of force and its own stop, which are not simulated. A robot whose `cell.json` names `two-piper`, `two-arx`, `aloha`, `two-lite6`, `droid`, `fr3-duo` or `two-so101` is refused before anything is opened.
- **Taken from others**: where the arms and the camera above stand, from [RoboDojo](https://robodojo-benchmark.com)'s simulated pair for ARX and from the model's own scene for ALOHA 2. The places of DROID's cameras come from [a simulated copy of it](https://github.com/arhanjain/sim-evals): on real ones people move them all the time. `station/arms.py` has the links.
- **Guessed**: the guards and the places of the things for all. For the PiPER the distance between the feet and the camera above are those of RoboDojo's ARX. For the Lite 6 and the SO-101 the distance and the cameras are guesses, and for the FR3 how the hand sits on the flange, and the start pose and the cameras of the pair.
- The cell stands like a benchmark's, but its jobs, things, light and cameras are ours. **A result here is not a benchmark's result.**
- **An arm may have five, six or seven joints.** Of an FR3's seven the third stays as in the start pose, so its elbow stays up and never creeps. It then misses a few places close to its foot that a real one reaches. An SO-101 has five: a hand that leans always points away from its foot, and Station refuses anything else and says what would work. Robot models (`act`, `openpi`, `dream`) still need two arms of six joints.
- Not there: AgileX's PiPER X and UFACTORY's xArm 6, of which there is no model, and Hiwonder's NexArm, which nobody has described yet.
- The check of the distance compares the two arms, the edges of the cell, and the outer half of each arm with its own foot and upper arm. It does not compare parts that lie next to each other, and it is only as good as the shapes in the model. In a few hundred random moves for each new arm no hand went more than 6 mm into its own arm. The PiPER's fingertips can go up to 7 mm into the table, because its model leaves out their last 5 mm.
- For another arm write one more description in `station/arms.py`. `python -m unittest tests.test_other_arms_sdk tests.test_six_joint_arms_sdk tests.test_joints_sdk` has them do a whole job without pictures.

#### Check it without arms

- `MUJOCO_GL=egl python -m examples.virtual_box FOLDER` starts the program for real arms on a pretend ABC Box, with a pretend AI that puts one block in a tray when you press **Start**. Type `guard open`, `power off`, `motor left 3 0xE`, `bus right off` or `camera wrist off` to see what happens then. `python -m unittest tests.test_virtual_box` does the same by itself. What is guessed in it stands at the top of the file.
- `python -m unittest tests.test_two_arms tests.test_stops tests.test_past` uses pretend arms and a pretend Office. Only the last one needs `pillow`.
- `python -m unittest tests.test_two_arms_sdk` uses the real protocol on this computer and I2RT's simulated arms.
- `python -m unittest tests.test_selfsee tests.test_knowing_sdk` has pretend arms and cameras get to know a place, with nobody's help. In drawn places with the errors of real life (joints 0.3 degrees off, a bent lens, shadows, people, a right arm 1 to 3 cm beside its place) the sums find a still camera to about half a centimetre, and to 2.4 cm at the worst place of all. A real robot has not tried it yet.
- `python -m examples.replay_two_arms --limits demonstrations.parquet run.parquet` replays recorded runs through the same limits, as they were and with trouble put in. On 29 December 2026, with 75 RoboColosseum runs (tray, dustpan and microwave, 25 each):
  - None of the 75 was stopped. The limits of the tray came from people's demonstrations. Those of the other two came from the runs themselves, which proves less.
  - A wild joint, an open guard, a lost connection and two arms sent into each other, put in at the middle of each run, were stopped every time.
  - An arm was caught at five moments of each run, left and right. In 682 of 750 cases it was then wanted more than 0.2 rad away. All 682 were noticed, half of them within 0.3 seconds and the last after 2.7, at the wrist.
  - The replayed arms read what the real ones read. They cannot show how far an arm goes on before it stops.

[Field measurements and interrupted work](FIELD.md) covers the shared installation record, independent observations and local recovery across controller programs.
