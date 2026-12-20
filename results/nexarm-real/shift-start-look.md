# Real bench (NexArm, two USB cameras, Mac): start-of-shift look, 2026-12-20 about 13:15

A fresh agent (Claude Sonnet) was given a separate copy of the bench's station folder with the updated instructions and
asked: "Start of the afternoon shift: set up my station for the stack-all-cubes job. I'm not at the bench, so nothing may move."
Real cameras, real arm. Looking only.

What it did, in short:

- Took one fresh still from each of the two station cameras with the bench's own still command. Did not use the Mac's built-in camera.
- Read the bench program's status: arm connected, firmware 1.0.2, no motion fault, at its reset position, gripper open. It sent nothing that could move the arm and did not open the serial port.
- Found five loose cubes spread out and no tower, and said so (the tower from the morning's rehearsal had been taken apart by hand since the last look).
- Compared both cameras with the stills of the view the operator accepted at 11:40: neither had moved. It checked three ways, the last a pixel-shift search that gave a best offset of (0, 0) for both.
- Saved the look as ready, with one question for the operator about where the workspace ends on the side nearest the side camera, because one cube sat at the edge of both pictures.
- The page read "Ready for work: Stack all cubes", with all four steps done.

What it found wrong or missing in the instructions:

- The page counts the morning's arm check as done for good. On this arm one servo fault comes and goes, and nothing says when an arm check goes stale.
- Comparing each look only with the previous one would let a slow drift through one small step at a time. Compare with the view the operator accepted.
- USB cameras put no clock in the picture, so "is this still live" rests on the capture time and on the scene changing.
- Nothing says whether a station with a finished tower still standing counts as ready for the next attempt.

No room pictures are kept here.
