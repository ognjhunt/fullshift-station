# Automatic shift reports for sites and operators

[Desktop setup](MONITOR.md) can replace the terminal steps below. Desktop reports can also include assigned, accepted, rejected, unresolved, missing and unlisted order totals. Automatic job submission is a separate opt-in.

A site can manage its own robots without posting a marketplace job or hiring
an operator. Fleet reports are visible to the station owner and people the owner adds under **Team access**. They never
trigger payments or populate a shared job summary.

For optional camera status and remote email alerts, see [Camera review](CAMERAS.md#remote-updates-through-fleet).

## Connect to the Fullshift website

1. Open [Fullshift Fleet](https://tryblueprint.io/sign-in?fleet=1) and sign in with your own email. Keep the private link safe. It also grants access to that address’s jobs.
2. Choose **Add station** with the site and station names. On the station computer, open the Station folder and run `./fullshift connect` (Windows `python fullshift connect`).
3. Check the job and shift hours, and say whether Fleet may also hear when [something is wrong](#when-something-is-wrong). Then paste the pairing code at the prompt. The code expires in ten minutes and works once. Never share it in chat. Leave the command running. No server setup is needed.

The station sends status and counts every minute starting with the current shift, plus completed shift reports. With [robot usage exports](MONITOR.md#robot-ai) in the station folder, the desktop app and hosted `./fullshift connect` or `./fullshift sync` also send AI costs, provider and model names, and reliability totals. Use one uploader per station. To share one station with a site or operator, grant their email Viewer access under **Team access**. The website keeps the last 30 completed shifts. Reports omit images, raw logs and order IDs. Your normal local checks and controller export must still run.

Stop with Ctrl+C. Use `./fullshift sync` to resume, including in your existing startup scheduler. The upload credential lives in `.fleet.json` in this folder. Protect the station account, especially on shared computers. Use one folder per active station and job. **Disconnect** in Fleet revokes access and keeps history. **Reconnect** creates a fresh code.

## When something is wrong

Pairing asks one question: **Include trouble, camera state and check results?** Say yes and, while [the watch](SKILL.md) runs on the station computer, Fleet hears about once a minute, and within seconds of a change:

- what kind of trouble is open, how urgent it is, since when, whether somebody has it, and how many finished units wait because of it
- whether each camera is fine (overhead, side, wrist or other, never its name), and how many of the last round's checks passed
- for each shift, how many units were needed, came out right with no help, were finished by a person or are held, how often and how long people stepped in, where the time went, and how long it took to get back to work

The same yes covers the [camera review](CAMERAS.md#remote-updates-through-fleet) updates and lets team members choose email alerts. Pictures, names, phone numbers, order IDs, robot logs, and anything a person or an agent wrote are never sent. What Station could not know is sent as not known, never as zero. When the watch stops, nothing is sent, and Fleet says that it has no word from this station.

A connection made before this question existed goes on sending exactly what it did. To change the answer, disconnect and pair again. The numbers of a shift are only sent when the watch keeps the same hours as the paired shift. Fleet is not the on-call plan: the people to call are set up on the station itself, and a fire or an injury needs the site's own alarm and emergency number.

## Where AI runs

Your chosen assistant compares before and after pictures against the job
instructions. Its provider and settings determine where those images are
processed and what usage costs. Check your site's data policy before using
cloud vision. The Python counter, log reader and uploader run locally without
AI. The fleet page stores and displays summaries without calling a model.

## Alternative for a site hosting its own receiver

1. On the site server, choose a private persistent database path. Set
   `FLEET_PASSWORD` to a long random password through your service manager.
   From the Station folder run the following commands. The first prints a secret
   upload token once. Give it only to the reporting process for that station and job.

   ```sh
   python3 fleet_server.py fleet.sqlite enroll "Bench 1 / Packing"
   python3 fleet_server.py fleet.sqlite serve
   ```

2. Open http://127.0.0.1:8765/ on that computer and sign in as `fleet` with
   the dashboard password. For remote stations use a private HTTPS reverse proxy
   with a trusted certificate, request timeouts, body limits and rate limiting.
   Forward GET / and POST /shifts, /live and /watch to loopback, with bodies up to
   16 KB. Keep authorization headers out of logs. All dashboard viewers can see this
   site's entire history. The receiver takes the same reports as the website. Station
   itself sends trouble (/watch) to the website only.
3. On the station, preview the approved job, first shift date and local hours.
   Replace the example job with the filename in jobs/ without .json.
   Check the station clock, timezone, totals and categories against one known shift.

   ```sh
   ./fullshift fleet preview stack-all-cubes 2026-12-19 22:00-06:00
   ```

4. Once approved, set `FLEET_URL` to the HTTPS origin (or
   `http://127.0.0.1:8765` for same-machine testing) and `FLEET_TOKEN` to the
   enrollment secret in the station service environment. Keep secrets out of
   commands, chat, station notes and source control. Run the following with
   the station's existing startup service, restarting on failure.

   ```sh
   ./fullshift fleet watch stack-all-cubes 2026-12-19 22:00-06:00
   ```

   On Windows use `python fullshift`. Use one process per non-overlapping
   window and a distinct enrollment label per station and job. The start
   date is inclusive. A shift ending at midnight belongs to the day it began.
   The process checks every five minutes. It retries connection failures and
   sends changed results, including late reviews. Use `send` instead of `watch`
   for one pass or a scheduled task. Restarting replays available history.
   A station, date and hours identify one replaceable report. Keep records
   and event exports locally. Removing a local file does not retract a report.
5. Stop the process and disable its startup entry to pause. To revoke access run
   `python3 fleet_server.py fleet.sqlite revoke "Bench 1 / Packing"` on the server.
   Enrolling the same name rotates its token. Restart the receiver after changing
   its dashboard password. Reports persist in SQLite until the site removes them.

## What the numbers mean

Only checked work is counted. The newest check and any human decision stand.
A separate retry with a new attempt ID is another attempt. Compare against
unique site orders before using the counts for fulfillment. Rates divide
delivered attempts by scheduled hours. Missing or undated work can make
counts incomplete. Check reporter warnings and reconcile with the robot log.
No row appears for an empty shift without an operations export.
A unit that ended between two shifts, or is dated in the future, is counted in none and
named in a warning. A unit made while something was wrong with the station (from the
last good evidence until a person let work count again) stays pending until a person
decides it, the site's receipt settles it, or it is checked again with pictures taken
after that.
The setup column shows the latest available checks for the active job at sync,
including the last arm check. It is neither a live signal nor a calibration
certificate. No motion or recalibration commands are available.

### Failures

On a failed attempt, record one observed cause in `facts.failure_category` from
`grip`, `placement`, `vision`, `material`, `equipment`, `other` or `unknown`.
Missing or unrecognized reasons count as unknown. An unclear outcome stays pending.

### Downtime, faults and interventions

Have the controller or its log exporter write a complete JSON array for each
finished shift, with stable event IDs, under
`operations/<job>/YYYY-MM-DD-HHMM.json` using the shift's local start.
For the example above use `operations/stack-all-cubes/2026-12-19-2200.json`.
Write to a temporary file then rename it into place. Use timestamps with offsets
across clock changes. For example, a three-minute stop with one fault and one assist
would look like this.

```json
[
  {"id":"f7","kind":"fault","at":"2026-12-19T23:01:00"},
  {"id":"s7","kind":"downtime","at":"2026-12-19T23:01:00","until":"2026-12-19T23:04:00"},
  {"id":"h7","kind":"intervention","at":"2026-12-19T23:02:00"}
]
```

Count each new fault and each human assist once. Exclude planned breaks.
Include stops crossing a shift boundary in both exports. Station clips
and merges overlapping intervals. Identical events count once. Conflicting
IDs or incomplete intervals cause a sync error. Omit the file if coverage
is incomplete. An empty array means all three measures were observed and zero.
Idle time, gaps in photos and human reviews alone establish none of these events.

Only shift dates, hours, minutes, outcome and category totals, operations totals,
setup check flags and setup time leave the station. Photos, raw events, free text,
attempt IDs and equipment details remain local.

## Live V2 dashboard on your own server

Use the trusted V2 build from your organization. Set a strong FLEET_PASSWORD in the receiver's environment and run:

```sh
python3 fleet_server.py fleet.sqlite serve --v2 ../Fullshift-V2/demo/Fullshift-V2.html
```

Open http://127.0.0.1:8765/ with username `fleet` and that password. For remote stations put it behind a private HTTPS proxy as described above. This receiver is for one trusted organization. Everyone with the password can see and manage all its sites. Only serve an HTML build you trust with that access. The hosted review copy stays offline and uses simulated reports.

1. Select **Add station** in V2. Give it the site and station names. Use a distinct connection for each job and shift schedule.
2. Set FLEET_TOKEN and FLEET_URL on the station computer from the displayed values. For another computer use the site's private HTTPS receiver origin. Keep both credentials out of chat.
3. Use `./fullshift fleet live stack-all-cubes 2026-12-19 08:00-16:00` with your job, start date and local hours. Use this in place of watch for that connection. It sends a current shift snapshot every minute and retries completed shifts from local records. It does not run the robot or perform camera checks. Keep your normal check process running.
4. For machine status, have the controller adapter atomically refresh `operations/<job>/status.json` at least once a minute. For example, write `{"at":"2026-12-19T10:15:00-06:00","state":"running"}` with the actual reading time. Supported states are `running`, `idle`, `fault` and `calibration` (alignment needs review). Without a reading less than 90 seconds old, V2 shows only that the station is reporting. This is monitoring only.
5. For live operations totals, update the existing shift event file atomically with all events observed so far. Include only measured intervals with start and end times. Without that coverage omit the export. No downtime is inferred from silence.
6. V2 refreshes every ten seconds. After three minutes without a report it marks the connection offline. When the server itself is unreachable it marks the state unknown. The panel retains the latest known numbers. Disconnect in V2 to revoke the key and keep shift history. Stop the local process too.

The same status and operations input formats apply to hosted Fleet. Use connect and sync for Fullshift hosting.
