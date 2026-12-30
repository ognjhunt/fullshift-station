Read `SKILL.md` in this folder and follow it. It is the whole of Fullshift Station: how to set up and watch over this station, check an attempt against a job, and record an honest answer.

To know where things stand and what comes next, run `./fullshift next` (Windows: `python fullshift next`).

If you are here to change this code, not to run a station: the site owns the robot and Fullshift manages it (29 December 2026). Nobody is paid per unit here, and there is no separate robot owner. Older pages that speak of paid units, a fleet or a deployment company's job describe the earlier model, so add nothing new to it. There are two Stations: this folder, and the managed one in `next/`, which is the one Fullshift's office installs. If it is not clear which one a change belongs to, ask. The app that people open on a Mac, on Windows and on Linux is `next/app.py` (see "The app" in `next/README.md`).

## Reuse existing software first

For every engineering change, first look for a maintained solution. For robotics, start with the manufacturer’s supported SDK, driver, controller, simulator, calibration tools and example configurations for the **exact** model, firmware, gripper and OS. Then evaluate maintained libraries, including ROS 2, ros2_control and MoveIt 2 where supported. Build on those interfaces with a small adapter. Do not reimplement an available capability for convenience or because a local implementation already exists.

When the upstream capability passes the required behavior tests, remove the duplicate implementation and migrate all callers, packaging and tests together. Keep only behavior the dependency lacks. Document independent checks and any real compatibility gap. Preserve rollback through version control. Do not keep an untested fallback or silently switch between control implementations.

Before adding or changing hardware communication, kinematics, planning, calibration or control, update the relevant decision in `hardware-reviews/`. Record the upstream source and revision, scope, license, tested alternatives and actual remaining gap. A custom substitute requires a reproducible failing case or a documented limitation, a regression test, and a condition for retiring it. Missing access means unverified. It does not justify guessing a protocol. Recheck the decision on firmware, tool, OS and dependency changes. Run `python3 tools/check_robot_reuse.py <base-commit>` for the review.

Keep job approval, permissions, device ownership, local consent, protective interlocks, independent verification, recovery and audit records intact. One controller owns motion. Treat plans and acknowledgements as proposals until independently checked. Compare changes offline, keep a rollback route and require physical qualification before activating a replacement. No device connection, power or motion as part of automated tests.
