# Run Station without a terminal

For one workstation, job and daily shift per signed-in desktop account. A robot that already works and saves compatible records is required. Monitoring never commands hardware. Have a qualified person commission the equipment, verify safety and test one good and one deliberately bad unit before production.

1. Get the [desktop build](https://github.com/ognjhunt/fullshift-station/releases) for your computer, unpack it into a permanent folder, and open Fullshift. Preview builds are unsigned. Follow your site's software policy. From source, use Python 3 with Tk and run `python desktop.py`.
2. Choose the folder with this cell's work records. If V2 gave you a reusable setup file, open it here. Confirm the job ID, role and local hours. All day starts at midnight. Choose **Start monitoring**. Leave the computer awake and signed in. The startup checkbox resumes when you sign in again. Clear it in Settings and start monitoring again to remove startup.
3. Watch a finished unit appear. Unmatched receipts and failures need attention. **Files** opens the private reports folder. V2 can read `shift.json` locally. Never share settings.json, which holds upload credentials.
4. Optional **Connect Fleet** sends status and totals to your own [private Fleet](https://tryblueprint.io/sign-in?fleet=1). Pick Add station there when ready, then paste the temporary code in the app. Use only one uploader for this cell. No need to run the command-line uploader.
5. Deployment companies can separately choose **Connect job**. After both parties enable shift sharing, get a job code from the agreed job for the correct shift number. Use this only when this station covers the whole job on that shift. Starting with this shift, completed shifts with a complete site list, matched results and no pending attempts go to the site's review automatically. No money moves. Corrections and unusual shifts such as a 25-hour day need manual review. Revoke on the job page to invalidate the key.

Keep Station open or minimized. The local read runs every 15 seconds when available. Fleet uploads about once a minute. During outages keep saving source files. Station retries and rebuilds from the files after restart. Completed reports are replaced by date and hours. Never rotate out work or reuse IDs while a connection is active. Use Settings and a new dedicated folder for a new job. Revoke old connections on the website.

## Connect an existing export once

Use a dedicated directory containing only the agreed production runs for one cell and job. The files below are cumulative UTF-8 exports. Replace each atomically. Local timestamps use the station computer's zone. Include UTC offsets for ambiguous times. Use the actual shift start date for overnight work. Never include manual completions, tests or rehearsal rows. If a vendor cannot export these records, an adapter is still needed. No camera or AI plan is needed for exact receipt matching.

**Work** — use existing Station `records/` with matching job ID, the recorder's `runs/<id>/run.json`, or `attempts.csv`. Use a stable attempt ID on both feeds if combining them. Station decisions override its prior answers. A controller claim alone stays pending. For a recorder, use `{"run":"r1","state":"finished","ended":"2026-01-02T09:01:00","order":"A"}`. The order defaults to the run ID. Running, rehearsal and test runs are ignored. Finished and stopped runs require an end time.

```csv
attempt,order,ended
r1,A,2026-01-02T09:01:00
r2,B,2026-01-02T09:02:00
```

**Site list** — export the complete assigned order list as `orders.csv`, one row per order. Replace an assigned row with its final receipt. Use the exact attempt that earned it. Only matched, undisputed receipts earn site acceptance. Extra attempts need their own checks. A missing list means unknown coverage. A partial list can hide missing orders, so verify the upstream export is complete.

```csv
day,order,status,attempt
2026-01-02,A,accepted,r1
2026-01-02,B,rejected,r2
2026-01-02,C,assigned,
```

**Controller** — use the existing [operations export](FLEET.md) or `controller.csv`. Have the controller log every transition and repeat its state at least once a minute, including the shift boundary. States are running, idle, fault and calibration. Down means measured unplanned downtime. Assisted means a person is intervening. Idle alone proves neither. Rising edges count once. Gaps of 90 seconds or more or missing initial coverage leave totals unknown. A fresh status can still show the current fault. Check alerts on this computer or in Fleet.

```csv
at,state,down,assisted
2026-01-02T09:00:00,running,0,0
2026-01-02T09:00:20,fault,1,0
2026-01-02T09:00:40,fault,1,1
2026-01-02T09:01:00,running,0,0
```

Site and robot IDs, review details and raw inputs stay local. Reports contain only totals, timestamps, setup flags and controller status. The optional local V2 file additionally names the job ID, role and source types. The agent-based visual checks remain separate and use the provider selected by the operator.
