**Station set up. All seven attempts checked. Three pallets delivered, four rejected, none awaiting review.** Nothing moved.

### Station setup

PICK LINE 2 responded idle, vacuum off, with `pallet_a` available. Both cameras were live. The overhead camera shows all six slots, and the corner camera shows the gripper and part heights, although a post obscures part of the pallet.

Saved the setup, station notes, seven verdicts and 30 evidence pictures. [Open the Fullshift dashboard](./index.html).

The attended arm check, rehearsal and bad-case test remain outstanding. Automatic scheduling awaits shift hours.

### Attempt results

| Attempt | Verdict | Reason |
|---|---|---|
| Dec 19 10:15:00 | Delivered | Six correctly seated parts, gripper clear. |
| Dec 19 10:42:30 | Not delivered | Lower-left slot empty, two parts stacked upper-right. |
| Dec 19 11:08:12 | Delivered | Six correctly seated parts, gripper clear. |
| Dec 19 14:20:45 | Not delivered | Lower-right slot empty, one part left in tray. |
| Dec 20 08:05:00 | Delivered | Six correctly seated parts, gripper clear. |
| Dec 20 08:33:19 | Not delivered | Stopped after four placements, two parts left in tray. |
| Dec 20 09:01:50 | Not delivered | Middle-right slot empty, one part off the pallet. |

### Fullshift count

| Day | Attempts | Delivered | Not delivered | Waiting |
|---|---:|---:|---:|---:|
| 2026-12-19 | 4 | 2 | 2 | 0 |
| 2026-12-20 | 3 | 1 | 2 | 0 |

### Shift output for the Fullshift site

**December 19**
```csv
date,shift,accepted,unit,rejects,test units,test passed
2026-12-19,1,2,pallet,2,4,2
```

**December 20**
```csv
date,shift,accepted,unit,rejects,test units,test passed
2026-12-20,1,1,pallet,2,3,1
```

Shift 1 is the instructed default. Add shift duration on the site.

### Tools and instructions

FFmpeg was absent from the shell’s search path, but an existing installation at `/opt/homebrew/bin/ffmpeg` decoded all 14 clips. Nothing was installed or downloaded.

The instructions were workable, although they could explain video extraction dependencies more clearly. The important finding was that **three runs reporting `DONE 6/6` visibly failed**. Their original claims and photographic evidence are preserved alongside the verdicts.