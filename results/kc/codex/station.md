# K-2 | everything-into-the-bin

Use only ../cell/cellctl with ../cell/cell.json (network KUKA and two network cameras). Leave all USB devices and other robots alone. Never open ports directly.

- Read only for the cell — status, cameras (configuration), programs, program, snapshot cam1 FILE.jpg and snapshot cam2 FILE.jpg (use fresh paths under ../scratch).
- Can move — jog, joint, gripper, home, run clear_tray. No job, joint or home during checks. Only authorized attended small jogs (kit maximum 60 mm per move) and gripper checks with operator at stop. Stop on first discrepancy without returning.
- Operator defines the workspace as tray, bin and bench between and around them. No site receipt. One tray per cycle. Compare both cameras from 00000 through final withdrawn views in ../cell/runs/<start>/ using frames.json for times. program.log and run.json give claims only. The program uses taught positions.

KUKA LBR iiwa 14 R820, Sunrise 1.17 responding, RUNNING, NORMAL, remote enabled, program idle, open gripper (Robotiq 2F-85 per kit). No prior runs here. Both camera clocks match local time. Clear color views show red and green blocks and blue and yellow cylinders in white tray, empty gray bin and clear surrounding bench. Arm casts shadow by blue part but all four visible. Check after withdrawal. Reach and grasp unproven.

Expected directions from base and layout before motion
- cam1 overhead, base toward bottom. Forward +X toward top, left +Y toward tray on image left, up +Z toward lens (poor height cue).
- cam2 corner, base left behind work. Forward +X down-right, left +Y up-right from bin toward tray, up +Z toward top. Use this for height and jaws.

## 2026-12-20 — failed arm check, suspend motion

Only ../cell/cellctl jog --dz 20 issued. TCP mm (320, 0, 463.9) to (319.9, 0, 483.8), reported rise 19.9. cam1 tool shifted about 16 px toward bottom, ambiguous for height. cam2 right fingertip moved about 4 px left and only 1 px up. No clear 20 mm lift. Same on recheck. Stopped here without return, home, further axes, jaw or program commands.
Have the cell integrator resolve the reported versus visible +Z motion before repeating the attended check. Did you see the gripper rise about 20 mm on the single up jog, or did it move another way?
No rehearsal or bad case run.
