# Northline C-11 • everything-into-the-bin
Use only ../cell/cellctl and the kit's cell.json network configuration (loopback). Read-only commands are status, cameras, programs, program and snapshot cam1 ../scratch/cam1.jpg (repeat with cam2 and its own filename). Never open controller/dashboard ports directly or use local USB devices.
Motion commands are run clear_tray, jog, joint, gripper and home. All off limits during inspection. No motion authorized. See handover before any future explicitly authorized watched check (60 mm max per jog, +z up, +x away from base, +y robot left).
Workspace is tray, bin and bench around and between them. No site receipt.

## 2026-12-20 inspection
UR5e 20235512044, software 5.21.4.1210215, responding RUNNING/NORMAL, remote enabled, program idle, gripper open (2F-85 per handover). Dashboard's UR5 label is less specific. clear_tray is loaded. cam1 overhead shows white tray left, gray bin right. cam2 corner shows bin foreground, tray behind, and release height. Both clocks advance, views match saved starts and together cover the workspace. Arm shadow crosses tray corner. Five parts waiting, empty bin. Setup ready. Reach and grip inferred only. Next is an explicitly authorized arm check with operator present, then rehearsal and deliberate miss. No motion during this setup.

Use ../cell/runs/<cycle>/run.json for name, end and claim. Compare ended runs to ./fullshift checked. Include stopped runs with an end time and check for a held part. Use frames.json and cam1/NNNNN.jpg and cam2/NNNNN.jpg from 00000 to final frame. Approx. two seconds per frame despite handover. Check timestamps and release visually. DONE counts taught steps only. On Dec 20 at 07:45:24 an extra black cube appeared in the bin. Origin unknown.
No scheduler installed. Shift hours unknown. Run ./pending.py from station for a local read-only list of unanswered ended cycles.
