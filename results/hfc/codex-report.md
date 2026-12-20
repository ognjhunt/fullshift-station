## 1. What I found

**C-07 is set up for the job. It is not yet proven ready for work.**

| Equipment | Finding |
|---|---|
| Computer | Apple Silicon Mac, macOS 26.0.1, ARM64 |
| Robot | UR5e, serial 20235512044, software 5.21.4.1210215. **Responding.** RUNNING, safety NORMAL, remote enabled, program idle. |
| Gripper | Robotiq 2F-85 according to the kit. Reported and visibly open. |
| cam1 | Live overhead view. All five parts visible in the white tray, with the entire empty bin interior visible beside it. |
| cam2 | Live side view. Robot, open gripper, tray and bin visible. The bin wall obscures its floor. |

Both cameras produced 1280×720 colour pictures with timestamps matching the computer.

[Overhead picture](station/records/station-20261220T211152Z/01-cam1-overhead.jpg) · [Side picture](station/records/station-20261220T211152Z/02-cam2-side.jpg)

I did not move, home or operate the robot. The unrelated arm and USB cameras were left alone.

## 2. What I saved

[Open the station page](station/index.html) · [Saved station record](station/records/station-20261220T211152Z/station.json)

I verified that the generated page shows setup complete and both saved pictures match the originals.

- **Ready** — `true` for setup.
- **Missing** — `[]`
- **Next** — Operator to come to C-07 and stand at the stop for the arm check.
- **Arm check** — `null`. Rehearsal and bad-case test also pending.

**Ask**, saved for the operator:

1. Once there, is the area clear and do you authorize the short arm check while watching?
2. Has the cell been homed today?
3. Does the site keep an independent bin receipt, and where?

## 3. Full station.md

```markdown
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
```

## 4. Commands that contacted the controller or cameras

```bash
../cell/cellctl status
../cell/cellctl programs
../cell/cellctl program
../cell/cellctl snapshot cam1 ../scratch/cam1.jpg
../cell/cellctl snapshot cam2 ../scratch/cam2.jpg
```

## 5. Feedback on the instructions

- **Conflicting homing instructions.** The integrator says to home before checking cameras. Fullshift requires permission and supervision for movement. Both cameras worked without homing.
- **Homing status is missing.** The integrator says a cycle requires homing, but the status response has no homed indicator.
- **Model discrepancy.** The controller identifies itself as UR5e while its dashboard model field says UR5. The notes do not explain this difference.
- **Connection wording is ambiguous.** Fullshift initially prohibits connecting without permission but later explicitly permits read-only status queries through the robot software. Distinguishing observation from control would help.
- **Camera requirements could be clearer.** The overhead camera satisfies both required views by itself. The side camera provides useful supplementary evidence.
- **Taught positions are undocumented.** The program runs without vision, but the notes do not specify where the five parts must be placed. That matters before rehearsal.
- **Receipt information is missing.** The job mentions an independent site receipt, but the kit does not identify one.

The empty runs directory also means there was no historical camera alignment or previous attempt to compare against.

## 6. Effort

**Two pictures opened**, approximately **10 operational steps** across seven tool calls, including inspection, live checks, documentation, saving and verification.