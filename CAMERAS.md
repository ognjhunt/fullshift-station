# Station camera review

**Most stations want [the watch](WATCH.md) and not this page.** The watch notices a camera that moved, went dark, froze or was covered with any cameras and nothing to prepare but an approved view. This page is for a cell whose robot or vision software already measures its own camera calibration and can write those numbers down, and whose site wants separate people to assess, repair, verify and release. Where both run, the watch calls people about what this review finds, and each keeps its own record.

This is an optional, local preview for one cell and job. It reads provider diagnostics, records incidents and holds affected shifts for review. It never opens a device, sends motion or stop commands, recalibrates equipment, grants access, authorizes a restart, dispatches a technician or moves money. Keep the provider’s local safety controls and site procedures independent of every part of Station, including its computer and network. A healthy camera report cannot establish safety.

## Try it without hardware

In the source folder, use Python 3.9 or newer. These commands create a new directory. They refuse to overwrite an existing one. The demo uses the current OS account for both roles solely to exercise the workflow. Keep the demo away from production reports and pairing.

```sh
python camera_demo.py camera-private --complete
FULLSHIFT_HOME="$PWD/camera-private" ./fullshift cameras events
```

For a paused example use `python camera_demo.py camera-private/paused` after the first run. The sample stream ends, so after 45 seconds a new scan should also flag the stale feed. On Windows use `$env:FULLSHIFT_HOME = "$PWD\camera-private"` and `python fullshift cameras events`. Remove the variable before switching stations.

The generated folder includes a sample baseline in `camera-private/baseline.json`, reference stills, and time-stamped inputs under `camera-feed/`. These fixtures are synthetic and the tolerances are illustrative. Use `python desktop.py` to see the monitor. Use the demo folder with job ID `packing` and no connections in a separate test account. Select **Camera review**. A desktop configured for an existing station should use the CLI replay instead, so it keeps its settings.

## Connect a provider

1. Agree on required cameras and reference poses, acceptable drift, calibration residual, lighting, sharpness, coverage, delays and minimum reporting cadence with the integrator and facility. Determine what evidence the actual site requires at restart. Identify who can access the building, whether an escort is required, who receives alerts and which hours the site covers. Keep the four ordinary setup checks.
2. Use a dedicated, access-controlled local work directory. Prefer local disk for SQLite. Put the approved JSON and stills together in a private folder outside records, runs and shared exports. Use distinct OS accounts and permissions. List real account names from `./fullshift cameras account`. Accounts must have appropriate access to the workstation files, including the private database and its journal. Default Unix creation mode is owner only. Site IT must provision access before relying on separate roles.
3. Select **Camera review → Choose baseline** or set FULLSHIFT_HOME to the dedicated work directory and run `./fullshift cameras enroll /path/to/baseline.json "Approval record A-17"`. Commission before the first work, with the exporter ready to start. Enrollment creates the feed directory and a private database. Enrollment is explicit and never self-updates. Subsequent **Revise baseline** needs an open incident before repair, the same station and job, and a site account approved on both revisions. The database retains older baselines and stills. Never use this to accept unexplained drift.
4. The provider writes each diagnostic as a new UTF-8 JSON file in `camera-feed/`. Use unique filenames forever, a temporary non-JSON suffix, then atomic rename. Maximum document size is 256,000 bytes. Use synchronized, offset-aware ISO 8601 times. Record every transition and send heartbeats throughout each day, including pauses. The service assumes continuous telemetry once enrolled. Export a legitimate parked status when idle. Do not pair with a system that cannot maintain the agreed feed. Keep the monitored folder awake. Station reads all unseen samples in timestamp order and retains observed faults even if a later sample is healthy.
5. Keep the desktop open, or use `./fullshift cameras watch` in a local supervised process. Desktop refreshes about every 15 seconds when available. Network uploads may delay it. The command polls every five seconds. Neither is a real-time safety loop. A single `./fullshift cameras check` returns 2 on waiting or an unresolved camera incident, 1 on a command error, 0 on current camera checks. A 0 does not release unresolved order reviews. Add `--site` for plain status instead of diagnostics. Use one monitor per station. The local setup page and summary are snapshots when generated.
6. Follow the operator’s external alert procedure. The desktop rings and surfaces a warning while running. A local relay may monitor `.camera-alert.json` for active incidents. It contains an ID, start time, status, causes and next action. Monitor the file age as well. Urgent journal entries persist separately. Station has no automatic SMS, push service or acknowledgment from a remote recipient. Staff must arrange actual contacts, escort and arrival independently.

## What the provider supplies

Use the demo files for exact structure. Missing readings must stay missing. Do not substitute baseline values for observations.

| Group | Required information |
| --- | --- |
| Baseline | `format` = `station-cameras-1`, job, station, setup, orders_per_hour range, max_gap_s, escort_required, technicians, authorizers, cameras. Setup identifies robot, gripper, workstation geometry revision, software and policy versions. |
| Camera reference | Unique device alias, kind (overhead, side or wrist), calibration profile ID, size [width, height], mount [x, y, z, roll, pitch, yaw], tolerances and views. Fixed mounts use the station coordinate frame. Wrist mounts use the gripper frame. Units are mm and degrees with consistent axes. Translation is Euclidean, rotation uses maximum wrapped per-axis deviation. |
| Views | Use `fixed` for side/overhead and named reference poses for a wrist. Supply light, image filename and at least four distinct non-collinear ID → [x,y] points spread around the workspace. Reference images must be local JPEG/PNG files up to 4 MB each, 32 MB total. The integrator confirms points and photos correspond. |
| Sample | Station, job, setup, time `at`, explicit `collision` Boolean, `state` (paused, testing, running, unknown), cameras. Optional orders_per_hour produces an advisory outside the range. The camera state is the provider's report, separate from controller.csv. Only that controller history or the operations export establishes measured downtime. |
| Camera measurement | connected, frame ID, captured timestamp, provider latency_ms, frozen, device, size, mount, pose, points, light (0–255), sharpness, coverage (0–1), obstructed, calibration {id, at, valid, error_px}. Optional image digest helps detect repeated frames while running. An unchanged scene can look frozen. Configure for that risk. |
| Wrist | Use a named pose only when the controller independently confirms it. Otherwise use `moving`, including while parked outside a named pose. The mount and feed health are checked on every sample. Named views check light and drift. Each pose must appear before initial clearance and after repair. The revisit deadline applies while running, with a fresh interval on resumption. |

Station compares each mark to the originally approved location and flags the maximum displacement. A missing mark is a visibility issue. A displacement can reflect a moved target or camera. Without reliable fiducials and provider evidence this cannot identify the physical cause. Supply calibrated extrinsics, camera identity, coverage and health from the equipment. No autonomous calibration is performed. After alignment faults the app requires new valid, in-tolerance calibration measurements from all required cameras after the repair time. A changed profile requires a revised baseline.

### Optional local image adapter

Use a separate exporter environment with OpenCV 4.10+ and NumPy. Run `python camera_frames.py /path/to/saved-frame.png` for a single measured view. The helper uses DICT_4X4_50 ArUco corner IDs, grayscale brightness, Laplacian variance and a frame digest. Position several distinct stable markers to cover the workspace. Generate matching reference points from an approved still. Never use the demo's square placeholders as real markers.

```python
from camera_frames import export
# metadata and files must refer to the same capture, from a trusted provider.
export(metadata, {"overhead": overhead_path, "side": side_path, "wrist": wrist_path},
       station_folder / "camera-feed")
```

The helper replaces the image measurements with observations from the files. The remaining fields come from a provider adapter. The main app and numerical monitor need only Python’s standard library.

## An incident from report to closure

Use **Camera review** or `./fullshift cameras record 1 ACTION "Local evidence reference"` with the actual incident ID. Every action records something that happened outside Station. A qualified person performs the checks and local authorization under the site’s procedures. Never operate equipment just because an action is displayed.

| Step | Record |
| --- | --- |
| Assess | A listed technician records `remote` for eligible issues or `visit` for site attendance. Physical alignment, replacement, layout, equipment and collision cases take the on-site path. The facility records `access` only after permission and required escort are in place. An authorized on-site technician can perform the work. No assumption of unrestricted operator access. |
| Repair | A technician records `fixed`. The hold stays open. Fresh camera and pose measurements are required. Returning signals alone never close an incident. |
| Verify | Follow the incident-specific list. It can include inspection, assessment, configuration, calibration, visibility, continuity, regression, pilot and renewed acceptance. Calibration evidence is checked automatically. Other entries are human attestations with evidence references. A listed site authority records safety, acceptance and authorization. Listed technicians record the controlled test and quality. These are minimum evidence categories in a prototype. More restrictive facility procedures still apply. |
| Recheck | `failed` records a failed verification. A new fault or failed check invalidates progress. Investigate before repeating recovery. |
| Restart | Record `authorize` only after actual external authorization while the equipment reports paused. No command is issued. Only a subsequent fresh running report completes the incident. |
| Review work | The site records `reconcile` for each affected incident after reviewing all potentially affected work. Hold starts at the last reliable observation or enrollment and ends on observed resumption. Affected shifts are withheld from new automatic job submissions, Fleet totals, normal desktop shift exports and manual shift CSV export until review. Existing uploads are not recalled. The evidence archive, raw receipts and historical counts remain available. Billing depends on the contract. |

## Limits and audit

`./fullshift cameras events` prints private evidence, times, measurements, account names, and references. Never share this raw output with a customer or notification service. The site projection is a simpler display on the same trusted computer, not a separate remote permission boundary. Names are OS accounts, not authenticated signatures. An administrator with file access can edit this local database. Use facility-controlled permissions and audit systems for production. Preserve the database, feed and referenced reports according to the site's policy. Plan disk space and periodically archive already consumed input files outside the feed. Filenames stay registered in SQLite. Do not edit or recycle them.

This prototype has been exercised on synthetic frames and provider replays. Before field use, validate tolerances and reference coverage, perform failure drills, confirm independent safety provisions, test the external alert route, review site access and confirm the commercial treatment of downtime. A real station integration and safety review remain necessary.

## Remote updates through Fleet

1. Agree with the site who should see reports. In the private [Fleet dashboard](https://tryblueprint.io/sign-in?fleet=1) add the station. The owner can grant a viewer (site summary) or technician (operator detail and reconnect permission) access under **Team access**. Both see ordinary shift reports. The owner sees operator detail. A Fleet grant gives no physical access or authority to restart.
2. Pair the desktop with **Connect Fleet** or run `./fullshift connect`. Answer yes to camera sharing only for the approved team. Existing connections stay on ordinary reports until explicitly paired again. To stop, disconnect in Fleet and on the device. Reconnect without sharing for counts alone.
3. Each recipient signs into Fleet and enables alerts using their own sign-in email. Fleet sends operational email on an incident, a recorded site access request, a failed recovery and review changes. Sign in to see the current report. Turn alerts off in Fleet. Never rely on email for safety.
4. With the desktop open the camera summary updates about every 15 seconds (hosted CLI about once a minute). No local watch command or job connection sends these updates. Only times, equipment state, fixed categories, review stage, retry number and a matched pre-hold count can leave Station. No source labels, pictures, orders, people or approval notes. Counts are omitted when unknown.
5. A network outage delays reporting. The next upload sends the latest state, not a replay of every event. Check Station’s journal for intervening events. Email can be delayed or suppressed. Keep an independent alarm and access plan. No alert grants entry, authorizes restart or changes a bill.
