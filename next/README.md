# The next Fullshift Station

This one is a trial. So far it has only watched drawn cameras, never a real camera or a real robot. It also needs a part of Fullshift that is not public yet, so nobody outside Fullshift can finish the setup. For real work use the Station on this repository's [front page](../README.md).

Station watches one work cell through its cameras. It does two things, whatever runs the robot:

1. **Setup.** Choose the cameras, say the job in your own words, do the job once, and make one mistake on purpose. Fullshift has to tell the two apart before anything counts. Do it again whenever something changed.
2. **The shift.** Station sees by itself when a job begins and ends, takes photos before, during and after, and sends them to Fullshift. When nobody watched, or a job could not be saved, the shift shows that time.

Fullshift marks every job from the photos: finished, not finished, can't tell, or not a job. Station never marks anything, never asks what runs the robot, and never moves it.

## Good to know

- **Everything that moves is photographed.** Somebody who walks through the picture begins a job too, and those photos also go to Fullshift, which should mark them "not a job".
- **The photos also stay on this computer.** Station deletes only those of a practice run that you throw away, and of a job whose end it did not see or could not save. They are ordinary files: other accounts on the computer cannot open them, but programs in your own account can.
- **A job is over when nothing has moved for a while:** 1.6 times the longest pause in the practice run, at least 4 and at most 90 seconds. A robot that now and then stands still for longer, for example because an AI agent thinks between two moves, shows one job as two.

## Start it

`python3 desktop.py` opens Station in your browser. It needs Python 3.9 or newer and nothing else. Keep the page open while the robot works.

It sends to a Fullshift on the same computer, `http://127.0.0.1:8750/api/fleet`, unless `FULLSHIFT_ADDRESS` says otherwise.

Only the window that Station opened itself gets in. An address typed by hand shows nothing.

## Test it

- `python3 -m unittest tests.test_station tests.test_safe`: the program, a few seconds.
- `python3 -m unittest tests.browser.test_page`: the page with drawn cameras in a real browser, several minutes. It needs Playwright and Pillow.
