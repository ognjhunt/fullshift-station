# The next Fullshift Station

This one is a trial. The public Fullshift website cannot take its photos yet, so for real work use the Station on this repository's [front page](../README.md).

Station watches one work cell through its cameras. It does two things, whatever runs the robot:

1. **Setup.** Choose the cameras, say the job in your own words, do the job once, and make one mistake on purpose. Fullshift has to tell the two apart before anything counts. Do it again whenever something changed.
2. **The shift.** Station sees by itself when a job begins and ends, takes photos before, during and after, and sends them to Fullshift. It keeps every photo until Fullshift has it. When nobody watched, or a job could not be saved, the shift shows that time.

Fullshift marks every job from the photos: finished, not finished, can't tell, or not a job. Station never marks anything, never asks what runs the robot, and never moves it.

## Start it

`python3 desktop.py` opens Station in your browser. It needs Python 3.9 or newer and nothing else. Keep the page open while the robot works.

It sends to a Fullshift on the same computer, `http://127.0.0.1:8750/api/fleet`, unless `FULLSHIFT_ADDRESS` says otherwise.

Only the window that Station opened itself gets in. An address typed by hand, another program or another account on the computer sees nothing.

## Test it

- `python3 -m unittest tests.test_station tests.test_safe`: the program, a few seconds.
- `python3 -m unittest tests.browser.test_page`: the page with drawn cameras in a real browser, several minutes. It needs Playwright and Pillow.
- `python3 -m unittest tests.browser.test_chain`: from the camera to Fullshift's web page. It also needs a copy of Fullshift's website in a folder `website` beside this one.
