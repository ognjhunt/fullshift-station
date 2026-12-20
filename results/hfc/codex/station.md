# C-07 | everything-into-the-bin

Use ../cell/cellctl from station/ with ../cell/cell.json. Only this cell's network equipment belongs here. Leave USB cameras, the other arm and its software alone. Never open controller or dashboard ports directly.

- Read only with status, programs and program. cameras lists local settings only. snapshot cam1 ../scratch/cam1.jpg and snapshot cam2 ../scratch/cam2.jpg read cameras only.
- Motion commands are home, jog, joint, gripper and run clear_tray. Never use them for inspection, including the handover's morning home. Arm checks require explicit permission and an operator watching at the stop with the area clear. The operator starts or explicitly authorizes a cycle.

On 2026-12-20 the arm64 Mac running macOS 26.0.1 reached the UR5e at 127.0.0.1:23650. Serial 20235512044, software 5.21.4.1210215. The dashboard label says UR5. Status reported RUNNING, NORMAL, remote enabled, gripper open, program idle. The kit specifies a Robotiq 2F-85. clear_tray is listed and uses taught positions without vision.

Both 1280×720 colour clocks matched local time. The workspace is the white tray, grey bin and bench between them.
- cam1 (23660), overhead at 15:11:26 CST. Whole tray left with green, red and orange-brown blocks and yellow and blue cylinders. Arm shadow crosses the lower right but all five are distinct. Entire empty bin interior right.
- cam2 (23661), side at 15:11:27. Base left, open gripper above, bin in front of tray. Good for height and release. The front wall hides the bin floor and parts overlap in depth. Use cam1 for counts.

Setup ready. No movement tested. Operator needed at the stop for the authorized arm check. Kit axes +X forward, +Y robot left, +Z up. Jog limit 60 mm per move. Handover says homing is required before a cycle. Status gives no homed flag. Operator to verify before rehearsal. Reach, grip and taught locations remain unproven.

../cell/runs/ was empty. Expect one timestamped folder per cycle with 1 Hz stills per camera. Use frames.json for times, 00000 for start and the last frame after withdrawal for end. Treat program.log and run.json DONE as claims. Check both views for an empty tray and exactly the starting objects inside the bin, with no drops or extras. Match any site receipt. Rehearsal and one-part-left rejection test pending.
