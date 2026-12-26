# The next Fullshift Station

This one is a trial. So far it has only watched drawn cameras, never a real camera or a real robot. It also needs a part of Fullshift that is not public yet, so nobody outside Fullshift can finish the setup. For real work use the Station on this repository's [front page](../README.md).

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

An assigned profile adds **Hardware** beside Setup. It names the required camera roles and a read-only status source. A profile never supplies an executable, credentials, an arbitrary URL or a robot command. The technician confirms the manufacturer's checks. A connected arm can still be out of calibration.

1. Install `opencv-python-headless==4.14.0.94` in the Python environment used for the optional image worker. Set `FULLSHIFT_HARDWARE_PYTHON` to that environment's Python executable if Station runs separately. A station without a profile does not need it.
2. Allow the dedicated cameras in the browser's site settings. Assign each role by checking the picture. If the robot has exclusive use of its own cameras, configure Station for its separate webcam and check the robot views with the manufacturer's tools.
3. Open Hardware. Print the grid with its white border. Mark its position and orientation for each camera. Place it in the same spot with the same wrist reference pose for every check. Approve a reference only after verifying the intended view. Capture a second picture to compare. The default flags a corner displacement over 1.5% in normalized image coordinates. This is a visual drift check. A moved target can cause the same warning as a moved camera. A symmetric grid cannot identify a 180-degree rotation.
4. For a new lens, optional calibration uses 10 to 25 distinct grid views. Station saves the fitted camera matrix, image dimensions, distortion and pixel error to `alignment.json` locally. It does not write settings to the camera or controller. Only corner measurements enter the alignment record. Example and shift photos have their own retention rules.
5. Remove the grid before recording examples. Repeat verification before the next shift or after reopening Station. A changed hardware assignment requires new examples. The initial checks expire after 30 minutes if a shift has not started. The shift continues to observe and report faults. Station cannot stop an arm.

### Status sources

- NexArm reads only `GET http://127.0.0.1:8737/api/status` from the already running bench. Anvil reads only `GET http://127.0.0.1:8026/api/v1/robot` from Anvil Web. Never send a controller key to Station. Neither connection runs a calibration procedure.
- For another controller, have the already running vendor program write `robot-status.json` in the station folder about every 10 seconds. The profile ID must match and a timestamp older than 30 seconds is offline. See [vendor_report.py](station/vendor_report.py). For the I2RT driver, call `i2rt(folder, profile, arms, calibrated=..., fault=..., simulated=...)` from the existing program with its own arm objects. Use the manufacturer's actual calibration and fault results. Only `get_joint_pos()` is read. Do not open a second controller connection. For a generic driver, use `publish` or write the file atomically with this shape, replacing the example time with current Unix seconds.

```json
{"id":"HW-123456ABCDEF","driver":"vendor","at":0,"connected":false,"calibrated":false,"sim":false,"fault":true}
```

The paired service receives a setup ID, a shift counter, arm status, confirmation and lists of missing and aligned camera roles. Hardware checks do not upload frames. The existing job evidence workflow still sends the agreed job photos.
