# The next Fullshift Station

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

An assigned profile adds **Hardware** beside Setup. It names the required camera roles and a read-only status source. A profile never supplies an executable, credentials, an arbitrary URL or a robot command. Station reads NexArm results automatically. For other drivers the technician confirms the manufacturer's checks. A connected arm can still be out of calibration.

1. Install `opencv-python-headless==4.14.0.94` in the Python environment used for the optional image worker. Set `FULLSHIFT_HARDWARE_PYTHON` to that environment's Python executable if Station runs separately. A station without a profile does not need it.
2. Allow the dedicated cameras in the browser's site settings. Assign each role by checking the picture. If the robot has exclusive use of its own cameras, configure Station for its separate webcam and check the robot views with the manufacturer's tools.
3. Open **Hardware**. For the usual camera check, compare the live views to the installation plan and keep the wrist in its reference pose. Enter the approver's name and choose **Save and check views**. Station compares two fresh pictures for each new view. For NexArm, opening Hardware checks the saved views automatically once the cameras are ready. **Check all views** also runs the comparison on demand. Check lighting, focus, the camera mount and the work area if a view fails. Existing references cannot be overwritten by a retry. A new assignment or changed camera needs new approval.
4. Only for a setup assigned the grid method, print the linked target with its white border. Mark its position and orientation for each camera. Place it in the same spot with the same wrist reference pose for every check. Save each approved view, then compare a fresh picture. A moved target can cause the same warning as a moved camera. A symmetric grid cannot identify a 180-degree rotation. For a new lens, optional calibration uses 10 to 25 distinct grid views and records a matrix, image dimensions, distortion and pixel error. Remove the target before recording examples.
5. Repeat verification before the next shift or after reopening Station. A changed hardware assignment requires new examples. The initial checks expire after 30 minutes if a shift has not started. The shift continues to observe and report faults. Station cannot stop an arm.

### Status sources

- NexArm reads only `GET http://127.0.0.1:8737/api/status` from the already running bench. Station shows the starting range, progress and current result. An out-of-range pose holds setup. For the three-camera setup, Station calculates a single raised approach locally. The web page can only show the plan and the unmatched views. It cannot send it. The controller-side adapter requires independent travel measurements from the installation. Do not substitute a manual reset or checkbox. A completed raised-lift check is valid for up to 15 minutes and the enabled correction covers one run. The optional overhead jaw gap is a local estimate in pixels. It cannot prove actual travel or tabletop accuracy.
- Anvil reads only `GET http://127.0.0.1:8026/api/v1/robot` from Anvil Web. Never send a controller key to Station. Neither connection runs a calibration procedure.
- For another controller, have the already running vendor program write `robot-status.json` in the station folder about every 10 seconds. The profile ID must match and a timestamp older than 30 seconds is offline. See [vendor_report.py](station/vendor_report.py). For the I2RT driver, call `i2rt(folder, profile, arms, calibrated=..., fault=..., simulated=...)` from the existing program with its own arm objects. Use the manufacturer's actual calibration and fault results. Only `get_joint_pos()` is read. Do not open a second controller connection. For a generic driver, use `publish` or write the file atomically with this shape, replacing the example time with current Unix seconds.

```json
{"id":"HW-123456ABCDEF","driver":"vendor","at":0,"connected":false,"calibrated":false,"sim":false,"fault":true}
```

Both methods check framing, not physical accuracy or the robot's pose. Local OpenCV matches distinctive points across the work area or measures the target corners. A shift over 1.5% in normalized image coordinates fails the check. Scene matching needs enough stable detail spread across the frame. It cannot verify that an initial view is correct. Station stores scene features and the approval name and time, or target measurements, in the private local file `alignment.json`. The check does not retain pictures or change controller settings. Job evidence uses its own retention settings.

The paired service receives a setup ID, the camera check method, a shift counter, arm status, confirmation and lists of missing and aligned camera roles. Hardware checks do not upload frames. The existing job evidence workflow still sends the agreed job photos.
