# The next Fullshift Station

Managed installations can include a **Computer, software and accessories** list under Hardware. Check the quantities and any items marked Bring or Confirm before the visit. This list is for preparation only. Editing the list alone preserves camera references and commissioning checks. Station never installs software from it. If the computer runs a different operating system from the one assigned, Hardware shows a reminder. This advisory check runs locally and does not confirm that drivers or devices work.

This one is a trial. The private NexArm trial reads three real cameras and live controller status. Automatic positioning has only been tested with simulated movement. It also needs a part of Fullshift that is not public yet, so nobody outside Fullshift can finish the setup. For real work use the Station on this repository's [front page](../README.md).

Station watches one work cell through its cameras. It does two things, whatever runs the robot:

1. **Setup.** Choose the cameras, say the job in your own words, do the job once, and make one mistake on purpose. Fullshift has to tell the two apart before anything counts. Do it again whenever something changed.
2. **The shift.** Station sees by itself when a job begins and ends, takes photos before, during and after, and sends them to Fullshift. When nobody watched, or a job could not be saved, the shift shows that time.

Fullshift marks every job from the photos: finished, not finished, can't tell, or not a job. Station never marks anything, never asks what runs the robot, and never moves it.

## Good to know

- **Everything that moves is photographed.** Somebody who walks through the picture begins a job too, and those photos also go to Fullshift, which should mark them "not a job".
- **In standalone mode, photos stay on this computer.** Station deletes only those of a practice run that you throw away, and of a job that it gives up while its page is open, for example because the computer slept. If the page is closed in the middle of a job, the photos taken so far stay here and are never sent. They are ordinary files: other accounts on the computer cannot open them, but programs in your own account can.
- **A job is over when nothing has moved for a while:** 1.6 times the longest pause in the practice run, at least 4 and at most 90 seconds. Leave the finished work in the picture until the page says "Waiting for the next job". Whatever moves sooner, a hand or the next job, counts as the same job. And a robot that stands still for longer in the middle of its work, for example because an AI agent thinks between two moves, shows one job as two.

## Managed jobs

A managed launch locks the station to one job. Use only the dedicated work cameras. The paired receiver can schedule monitoring, receive camera health and outstanding upload counts, and return corrections for previously acknowledged photos. The camera page shows when monitoring is off. If the connection drops, Station cannot extend the agreed shift on its own.

New photos for a managed job expire according to that job’s retention period. Station checks them while running, even without a network connection. On expiry it removes unchanged photos and keeps the numerical records. Unsent work with expired photos cannot count. Check local files if Station reports a changed or inaccessible photo.

## Start it

`python3 desktop.py` opens Station in your browser. It needs Python 3.9 or newer and nothing else. Keep the page open while the robot works.

It sends to a Fullshift on the same computer, `http://127.0.0.1:8750/api/fleet`, unless `FULLSHIFT_ADDRESS` says otherwise.

Only the browser that Station opened gets in. Any other one only tells you to open Station from its icon.

## Test it

- `python3 -m unittest tests.test_station tests.test_safe tests.test_managed`: the program, a few seconds.
- `python3 -m unittest tests.browser.test_page`: the page with drawn cameras in a real browser, several minutes. It needs Playwright and Pillow.

## Managed hardware checks

An assigned profile adds **Hardware** beside Setup. It names the required camera roles and a read-only status source. A profile never supplies an executable, credentials, an arbitrary URL or a robot command. Choose **Hardware → Check robot**. Station reads the assigned controller and reports the next step. A connected arm can still be out of calibration. This check does not require matching the cameras, use cloud AI, start a controller, move an arm or change a joint offset.

1. Install `opencv-python-headless==4.14.0.94` in the Python environment used for the optional image worker. Set `FULLSHIFT_HARDWARE_PYTHON` to that environment's Python executable if Station runs separately. A station without a profile does not need it.
2. Allow the dedicated cameras in the browser's site settings. Assign each role by checking the picture. If the robot has exclusive use of its own cameras, configure Station for its separate webcam and check the robot views with the manufacturer's tools.
3. Open **Hardware** and choose **Check robot**. If a result is missing, follow the assigned manufacturer's procedure and check again. For the separate camera check, compare the live views to the installation plan and keep the wrist in its reference pose. Enter the approver's name and choose **Save and check views**. Station compares two fresh pictures for each new view. For NexArm, opening Hardware checks the saved views automatically once the cameras are ready. **Check all views** also runs the comparison on demand. Check lighting, focus, the camera mount and the work area if a view fails. Existing references cannot be overwritten by a retry. A new assignment or changed camera needs new approval.
4. Only for a setup assigned the grid method, print the linked target with its white border. Mark its position and orientation for each camera. Place it in the same spot with the same wrist reference pose for every check. Save each approved view, then compare a fresh picture. A moved target can cause the same warning as a moved camera. A symmetric grid cannot identify a 180-degree rotation. For a new lens, optional calibration uses 10 to 25 distinct grid views and records a matrix, image dimensions, distortion and pixel error. Remove the target before recording examples.
5. Repeat verification before the next shift or after reopening Station. A changed hardware assignment requires new examples. The initial checks expire after 30 minutes if a shift has not started. The shift continues to observe and report faults. Station cannot stop an arm.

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

### Movement evidence

Camera framing, arm setup and a successful job have separate results. The internal NexArm lift experiment is optional and is excluded from the normal Jobs path. A saved correction or completed experimental sequence cannot qualify a manufacturer check. Diagnostic photos, commands, serial data and service notes remain local.

For a manufacturer that measures movement independently, select **Verify movement with an independent instrument** on the job. Configure the local manufacturer's program to send a connection ID and a measurement series via `vendor_report.publish` or `vendor_report.i2rt`. Renew status at the usual interval. Anvil additionally checks its live homing, fault and simulation status. Keep the approved sequence in `motion-plan.json` in the private station folder. The local contract is in [movement.py](station/movement.py) and [the tested two-axis example](tests/test_movement.py). The plan sets the controller, independent instrument, hardware ID, revision, axes, per-axis tolerances, starting position and ordered targets. All times are Unix seconds. Each step supplies readings from before and after settling, plus an independent travel vector. Use the same physical units on both instruments. Partial, expired, simulated or conflicting results keep verification pending. A reconnection needs fresh measurements.

[The optional stereo reader](station/stereo.py) accepts independently surveyed tool and base geometry and two fixed camera calibrations. A manufacturer's tracker can supply corresponding image points to `Stereo.pose`. The JPEG reader uses two existing, measured ArUco 4×4 markers. Neither path is required for ordinary scene matching. A calibration for the top face of a cube cannot supply the pose of a raised gripper.
