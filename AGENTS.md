# Fullshift pillars · 2026-12-31

**Main value prop:** Fullshift makes AI-powered physical labor accessible to any business, without needing an in-house robotics team. You own the robot. We make it productive.

**Elevator pitch:** “We help businesses put robots to work. You tell us what you need done, and we handle everything from picking the right robot to keeping it working.”

**Your 6–18 month thesis:** AI is about to do for robotics what it did for coding. Off-the-shelf robot arms will become capable of nearly any repetitive task that doesn't require fine finger movements. Accuracy comes first, then speed, then affordability. Hardware could become scarce.

**Fullshift's bet is that businesses will be able to buy a robot once and benefit from every subsequent breakthrough in AI through us.**

Apply these pillars when planning and reviewing changes. Start with a business buying its first robot. Make the job easier to explain, the setup easier to run or the results easier to verify. Test improvements on the customer's equipment before making performance claims. The thesis is a forecast. It grants no permission to move a robot or promise savings.

## Station

- **Managed job** — Start with [the assigned job](next/README.md) and [production records](next/RECORDS.md). The app is `next/app.py`. V2 holds the assignment and approvals. Keep the site's local controls, independent outcome checks and existing physical startup blocks intact. Never use a standalone procedure to bypass managed setup, permission or acceptance.
- **Standalone station** — For operator assistance read and follow [SKILL.md](SKILL.md). Run `./fullshift next` (Windows `python fullshift next`) for the next step. A readiness check or observation never gives permission for motion.
- **Engineering** — Match the task to the right implementation. Clarify genuine ambiguity before changing control behavior. Keep older reporting and counting compatible. A unit count describes output. Use the agreed service terms for billing.

## Reuse existing software first

For every engineering change, first look for a maintained solution. For robotics, start with the manufacturer’s supported SDK, driver, controller, simulator, calibration tools and example configurations for the **exact** model, firmware, gripper and OS. Then evaluate maintained libraries, including ROS 2, ros2_control and MoveIt 2 where supported. Build on those interfaces with a small adapter. Do not reimplement an available capability for convenience or because a local implementation already exists.

When the upstream capability passes the required behavior tests, remove the duplicate implementation and migrate all callers, packaging and tests together. Keep only behavior the dependency lacks. Document independent checks and any real compatibility gap. Preserve rollback through version control. Do not keep an untested fallback or silently switch between control implementations.

Before adding or changing hardware communication, kinematics, planning, calibration or control, update the relevant decision in `hardware-reviews/`. Record the upstream source and revision, scope, license, tested alternatives and actual remaining gap. A custom substitute requires a reproducible failing case or a documented limitation, a regression test, and a condition for retiring it. Missing access means unverified. It does not justify guessing a protocol. Recheck the decision on firmware, tool, OS and dependency changes. Run `python3 tools/check_robot_reuse.py <base-commit>` for the review.

Keep job approval, permissions, device ownership, local consent, protective interlocks, independent verification, recovery and audit records intact. One controller owns motion. Treat plans and acknowledgements as proposals until independently checked. Compare changes offline, keep a rollback route and require physical qualification before activating a replacement. No device connection, power or motion as part of automated tests.
