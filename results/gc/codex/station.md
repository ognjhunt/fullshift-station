# PICK LINE 2

Use ../line/pickline only. Read-only commands are status, jobs, job, cams (configuration only) and cam N ../scratch/currentN.jpg (recorder still). Never use start, jog, vac on/off or park during inspection. They run the line, move axes or switch suction. Leave USB devices and the service-owned GRBL bridge (127.0.0.1:21583) alone. Service port 21580, DVR 21588, both on 127.0.0.1.

## Fill the pallet, 2026-12-20

Shop-built three-axis stepper gantry with vacuum cup. X+ away from operator, Y+ toward left rail, Z+ up per shop notes. No encoders, so position is estimated. Status answered IDLE, X 220.2 Y 379.8 Z 220.0 mm, vacuum off, no job or alarm. pallet_a available. No motion tested. Next is an explicitly authorized, attended arm check with the operator at the e-stop (shop maximum jog 60 mm). Then rehearse and check the empty-slot test.

Run ../line/pickline cams then ../line/pickline cam 1 ../scratch/current1.jpg and likewise for 2. Both live clocks matched 14:06:54. CH1 overhead shows the whole white tray on left (six yellow parts) and brown pallet on right (two columns of three empty white squares). CH2 door corner shows the raised cup and part heights, but a post hides some slots. Both clear and lit, framing consistent with recorded starts. Use CH1 for footprints and CH2 for stacks and release. No unrelated objects in work area.

Match ../line/clips/YYYYMMDD_HHMMSS_ch{1,2}.mp4 by start stem to ../line/joblog.csv for finish time and claim, including stops. Compare stems with ./fullshift checked. DONE only reports moves. Extract each channel at 2 fps using /opt/homebrew/bin/ffmpeg -i INPUT -fps_mode passthrough -frame_pts 1 -q:v 1 ../scratch/STEM_chN-%d.jpg with actual paths. Check frame 0 and last against burned clocks. Use both views, keep original full frames. Shift hours unknown, no schedule enabled.
