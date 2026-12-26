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
