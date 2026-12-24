# Run Station without a terminal

For one workstation, job and daily shift per signed-in desktop account. A robot that already works and saves compatible records is required. Monitoring never commands hardware. Have a qualified person commission the equipment, verify safety and test one good and one deliberately bad unit before production.

The Linux desktop archive targets x86-64 with glibc 2.39 or newer, starting with v0.4.1. On older systems use the source with your system Python and Tk. The v0.4.0 Linux archive needs glibc 2.42.

For [camera incidents and email alerts](CAMERAS.md#remote-updates-through-fleet), approve the diagnostic setup locally and opt into sharing during Fleet pairing. Existing pairings continue sending ordinary reports only. Each person can turn on email in Fleet after the first camera report.

1. Get the [desktop build](https://github.com/ognjhunt/fullshift-station/releases) for your computer, unpack it into a permanent folder, and open Fullshift. Preview builds are unsigned. Follow your site's software policy. From source, use Python 3 with Tk and run `python desktop.py`.
2. Choose the folder with this cell's work records. If V2 gave you a reusable setup file, open it here. Confirm the job ID, role and local hours. All day starts at midnight. Choose **Start monitoring**. Leave the computer awake and signed in. The startup checkbox resumes when you sign in again. Clear it in Settings and start monitoring again to remove startup.
3. Watch a finished unit appear. Unmatched receipts and failures need attention. **Files** opens the private reports folder. V2 can read `shift.json` locally. Never share settings.json, which holds upload credentials.
4. For remote monitoring, choose **Add station** in [Fullshift Fleet](https://tryblueprint.io/sign-in?fleet=1) and paste the code into **Connect Fleet** in the app. Existing connections resume automatically. Open the station in Fleet to see current results and the last 30 completed shifts. Use **Team access** to grant a site or operator access to just that station. Use one uploader per cell.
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

Two more columns are optional, in any order: `started`, when the attempt began, and `setup`, which setup it ran on. Counts and reports do not need them. [The watch](WATCH.md) reads `runs/` and `attempts.csv` by itself, and with `started` it also notices an attempt that got stuck.

A unit that a person finished is not the robot's work. When Station's answer says so (`"finished_by": "person"` in its facts), it stays pending until the site's receipt or a person says that it counts.

A unit that ended between two shifts, is dated in the future or has no usable time is counted in no shift. It is named under the shift it came after, and every other unit still counts. A unit made while something was wrong with the station is held: it stays pending, and keeps its shift from being submitted, until a person decides it, the site's receipt settles it, or it is checked again after the trouble was over.

**Site list** — export the complete assigned order list as `orders.csv`, one row per order. Replace an assigned row with its final receipt. Use the exact attempt that earned it. Only matched, undisputed receipts earn site acceptance. Extra attempts need their own checks. A missing list means unknown coverage. A partial list can hide missing orders, so verify the upstream export is complete.

A line that cannot be read as it stands (another word for the status, a date that is no date, one order with two answers) costs only what it names: that order waits, that day's coverage is not known, and the page and the desktop say which line it is. No shift is submitted to a job while there is such a line. When nothing of the list can be read, finished shifts wait until it can.

```csv
day,order,status,attempt
2026-01-02,A,accepted,r1
2026-01-02,B,rejected,r2
2026-01-02,C,assigned,
```

**Controller** — use the existing [operations export](FLEET.md) or `controller.csv`. Have the controller log every transition and repeat its state at least once a minute, including the shift boundary. States are running, idle, fault and calibration. Down means measured unplanned downtime. Assisted means a person is intervening. Idle alone proves neither. Rising edges count once. Gaps of 90 seconds or more or missing initial coverage leave totals unknown: nothing is sent as a total, and this computer shows what was seen in the rest of the shift. A fresh status can still show the current fault. Check alerts on this computer or in Fleet.

```csv
at,state,down,assisted
2026-01-02T09:00:00,running,0,0
2026-01-02T09:00:20,fault,1,0
2026-01-02T09:00:40,fault,1,1
2026-01-02T09:01:00,running,0,0
```

For a full shift, Station times human help from continuous `assisted` samples. To capture connection stops even between orders, optionally append a fifth column `network_down`. Use 1 only while the connection is causing unplanned downtime (`down=1`), otherwise 0. Station uses each available continuous duration instead of the corresponding attempt sum. It never adds them together. Controller time alone cannot identify which orders needed help.

Site and robot IDs, review details and raw inputs stay local. Connected Fleet members see counts, timestamps, setup flags, controller status and any AI usage summaries. The local V2 file also names the job ID, role and source types. The agent-based visual checks remain separate and use the provider selected by the operator.

## Robot AI

Keep your existing local model, cloud API, vendor software or combination. Connect its logging once. Station reads usage automatically when a work attempt ends. With **Connect Fleet**, Station syncs costs, provider and model names, calls, errors, timing, unassisted orders, human help and connectivity downtime automatically. Existing connections also update available shifts since pairing, up to 30 completed shifts. Owners, viewers and technicians on that station can read them. **Connect job** never shares these additional fields. Without Fleet you can still choose **Files** and open or watch `shift.json` in V2. Keep credentials, images, prompts and service URLs out of the export. No AI account or API key is needed in Station.

**Choose one input.** Add an `ai` object to each finished or stopped production `run.json`, or put a cumulative `ai.csv` alongside your existing exports with one row per attempt. Use the same fields in JSON except for `attempt`, which is already the run ID. Record all attempts including retries. Use short public display names. Empty model is OK. Use a new attempt ID for a real retry, even on the same order.

```csv
attempt,provider,model,calls,cloud_calls,errors,elapsed_ms,cost_usd,human_s,offline_s
r1,Local,Arm v1,3,0,0,60,0,0,0
r2,Example,Vision,2,2,1,420,0.0125,8,3
```

**Python option.** Copy [ai_usage.py](ai_usage.py) into the robot software. Wrap its existing request, whether local or remote. The timer counts failed calls and re-raises errors so normal recovery stays with the robot. For asynchronous calls keep the await inside the timer. Save the record in the existing completion or stop handler.

```python
from ai_usage import Usage

usage = Usage()  # once per attempt
with usage.request("Example", "Vision", cloud=True):
    result = existing_model_call()
# After all calls and retries for this attempt, before writing run.json
run["ai"] = usage.report(cost_usd="0.0125", human_s=8, offline_s=3)  # example values
```

The helper measures counts and time. Supply actual AI charges from your provider or recorder, plus observed durations. Leave them out if unavailable. Never assume a local model is free. The example numbers are fictional.

- **Usage** counts calls, calls made remotely, calls ending in error, and total elapsed milliseconds across all calls, including failures. The average is total elapsed time divided by total calls. The cloud fraction counts attempts with at least one remote call.
- **Cost** is the sum of reported USD charges across all attempts, including failures, divided by matched site acceptances for the per-order figure. Up to six decimal places. An order needs a site receipt even if the robot claimed success. The figure can change as receipts arrive. Hardware, electricity, subscriptions and labor are excluded unless reflected in the supplied AI cost.
- **Human help** and **connection downtime** are measured whole seconds during the attempt. Record a positive duration for any intervention. Count only stops caused by a connection failure. A timeout alone doesn't prove downtime. Avoid double counting overlapping events. These times exclude gaps between attempts. An accepted order is unassisted only when all its attempts this shift report zero human help. A remote AI call is still autonomous.
- Use blank CSV cells or JSON null for unknown cost or time. Zero means measured zero. Incomplete attempt coverage suppresses shift metrics. Missing charges or receipts leave cost per accepted order unknown. Invalid usage never changes order decisions or payments. Fix a bad export in place and Station rereads it automatically.

## Camera incidents

For a compatible diagnostics feed, open **Camera review** and follow [the enrollment and recovery guide](CAMERAS.md). When pairing Fleet, one yes shares [open trouble, camera state and check results](FLEET.md#when-something-is-wrong) with your approved team for dashboard updates and optional email alerts. Photos, order IDs and private evidence stay local. Job submissions receive no incident data. Held shifts require separate order review. Use an independent local equipment safety system and an external on-call plan.
