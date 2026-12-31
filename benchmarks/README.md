# Measuring Station offline

Run these commands in the repository root with a trusted checkout. All output paths must be new and should be outside the working tree. Only the benchmark tools use the extra packages. The ordinary Station commands still work with their usual dependencies.

See [the fixture map](COVERAGE.md) for controller, camera, SDK and platform coverage and the separate field checks.

## Two starting points

For a short cross-platform check on any supported Python with no browser or equipment, use

```sh
python -B benchmarks/run.py quick --revision HEAD --samples 3 --profile --output ../short.json
python -B benchmarks/report/gate.py ../short.json
```

The gate checks bounded reads and writes, counts, exports, and a retried upload. It does not set a machine speed threshold. To run the packaged apps, use a disposable desktop account with Python 3.12, Tcl/Tk and a browser. Provision a separate virtual environment with `python -m pip install -r benchmarks/requirements.txt` and `python -m playwright install chromium` before going offline. Use the same interpreter throughout. Linux needs a display and the browser's native libraries. For a nonphysical display, prefix the command with `xvfb-run -a` and record that choice. On Python builds with relocated Tcl/Tk, point TCL_LIBRARY and TK_LIBRARY at the matching directories under the base Python installation. Check with `python -m tkinter`.

The following commands build from a commit, launch the actual programs, and retain logs in separate directories. Choose one mode per machine at a time.

```sh
python -B benchmarks/report/native.py smoke --revision HEAD --output ../smoke
python -B benchmarks/report/native.py managed --revision HEAD --browser chromium --limit-inspector --output ../managed
python -B benchmarks/report/native.py standalone --revision HEAD --output ../standalone
```

- **smoke** covers packaged startup, setup, timed and camera-only work, the Tk desktop and a separate instrumented button test. Use it before committing a machine to a shift.
- **managed** includes ten launches, five idle minutes, an eight-hour shift with 480 jobs and a separate 16-minute trial with a ten-minute receiver outage.
  For the managed plan, `--limit-inspector` bounds the Chromium debugger during the shift and outage. The dedicated runner uses it with Chromium, Chrome or Edge. Omit this flag for Firefox or WebKit. See the driver details below.
- **standalone** includes returning desktop launches, five idle minutes and 480 actual CLI recordings over eight hours while the packaged monitor and Watch run. The CLI supplies four distinct stills per job. Standalone does not run the browser movement observer.
- Use `--browser chrome` or `--browser msedge` for an installed channel with an isolated browser process, or install the matching Playwright engine for `--browser firefox` or `--browser webkit`. WebKit is a browser engine test. Native Safari needs a separate field check. The launch test includes a running isolated browser, a new context and a first populated heading after two animation frames. Setup, first video frames and real input actions are measured separately.
- The no-argument launcher needs local port 8757 free. The driver preflights a disposable URL handler to collect the ticket for Playwright. No click on the user's icon, existing session or personal browser is needed. `--serve` isolates launch on an ephemeral port for development and omits that handoff. Do not use a serve-only result to qualify the no-argument launcher.

Keep real stations, credentials, equipment, personal cameras and alerting integrations out of the lab. Use an isolated host with only loopback available to test processes, an interactive session and stable power. Leave the machine's security settings intact. These tools use temporary homes, synthetic browser streams, simulated controller timing, synthetic records and a local receiver. The Python audit hook is a second check in the driver. It cannot control networking in a separate executable. The driver checks for at least 1.5 GiB of reserve plus expected scratch before large steps. Allow ample additional headroom for the OS, packaging, virtual memory and retained output. Preserve partial results when interrupted and start a new trial in a different directory.

## Comparing revisions

Keep this directory and `next/tests/browser/cameras.js` fixed throughout a comparison. Pass the two product revisions as arguments. The driver exports them using Git. Replace BASE and CANDIDATE below with exact trusted commits. The comparison helper alternates AB, BA, AB on one host. Each pair member gets new temporary data. Use the same timezone, workday, display, browser, power policy, camera settings and background load. Do not flush the system cache.

```sh
python -B benchmarks/report/pair.py --before BASE --after CANDIDATE --output ../state state --samples 34 --profile
python -B benchmarks/report/pair.py --before BASE --after CANDIDATE --output ../gallery gallery --timing signal --browser chromium --samples 34
python -B benchmarks/report/pair.py --before BASE --after CANDIDATE --output ../signals edges --samples 102
python -B benchmarks/report/pair.py --before BASE --after CANDIDATE --output ../pictures state --samples 34 --images --profile
python -B benchmarks/report/pair.py --before BASE --after CANDIDATE --output ../backlog drain --attempts 8 --samples 34 --images
python -B benchmarks/report/pair.py --before BASE --after CANDIDATE --output ../retries retry --samples 34 --images
python -B benchmarks/report/pair.py --before BASE --after CANDIDATE --output ../signals browser --timing signal --views 2 --height 720 --period 12 --attempts 34 --samples 34
python -B benchmarks/report/pair.py --before BASE --after CANDIDATE --output ../readers interfaces --samples 34 --profile --height 1080
python -B benchmarks/report/pair.py --before BASE --after CANDIDATE --output ../stream rtsp --samples 34 --height 720
python -B benchmarks/report/pair.py --before BASE --after CANDIDATE --output ../save photos --samples 34 --profile --height 720 --views 2
python -B benchmarks/report/pair.py --before BASE --after CANDIDATE --output ../steady watch --identical --views 4 --height 1080 --seconds 76
python -B benchmarks/report/pair.py --before BASE --after CANDIDATE --output ../local local-http --samples 34 --images --height 720 --views 2
python -B benchmarks/report/pair.py --before BASE --after CANDIDATE --output ../pairing tk --attempts 1 --samples 34 --sizes 0 --pair-delay 0.25
python -B benchmarks/report/history.py --before BASE --after CANDIDATE --samples 102 --size 10000 --output ../alternating.json
# Test 1,000 days of records at ten jobs per day. The ordinary multi-day fixture uses 480 per day.
python -B benchmarks/report/history.py --before BASE --after CANDIDATE --tasks page --size 10000 --per-day 10 --images --samples 102 --output ../long-history.json
# Repeat the monitor's local read for an open shift. Choose a recent time today (UTC) at least 480 seconds after both local midnight and UTC midnight.
python -B benchmarks/report/history.py --before BASE --after CANDIDATE --tasks refresh --images --size 480 --same-day --samples 102 --through UTC_TIME --output ../refresh.json
python -B benchmarks/report/history.py --before BASE --after CANDIDATE --tasks revise --images --size 10000 --samples 102 --through UTC_TIME --output ../revise.json
python -B benchmarks/report/open_report.py --before BASE --after CANDIDATE --browser chrome --same-day --samples 102 --size 10000 --output ../pages.json
python -B benchmarks/report/history.py --before BASE --after CANDIDATE --tasks record --images --size 378 --same-day --samples 102 --through UTC_TIME --output ../save-cost.json
```

The retry trial advances the outbox clock through a ten-minute HTTP 503 outage. One job a minute, six photos per job, a check-in every ten seconds and real loopback requests reproduce the retry schedule. Every successful body must match its local photos. Rejected bytes count job bodies alone. Drain time is virtual. The separate packaged outage test measures real recovery.

The drain trial times groups of queued jobs through the actual upload path, verifies each numbered acceptance and counts TCP connections. Repeat with `--close-each` for receivers that close after every response. Caller CPU excludes receiver threads. The process total includes the local fake. Neither measurement simulates WAN delays or TLS.

The static-page comparison uses the same seeded records and a fresh page for each observation. It times first visible article plus two paint frames, then the real Check an attempt action. The first and last pairs also compare each article’s words, order, image links and labels and open the last details by keyboard. Use `--no-script` for a separate static visibility check with scripting disabled. Omit `--same-day` for a history spread across shifts. Check `offscreen_prompts` for every scripted run. A listed sample had no prompt text in the viewport at the second frame and fails visible feedback regardless of its timing. The list retains the side (`a` before or `b` after) and observation number.

To compare clean build time and package sizes, use `python -B benchmarks/report/pair.py --before BASE --after HEAD --output ../managed-builds build managed`. Repeat with a new output folder and `build standalone`. Each build runs in a fresh temporary directory, including its PyInstaller cache. The system file cache is left alone. The results keep build logs, check times, installed bytes, archive sizes, hashes and failures. Build a separate copy to run the UI.

For a packaged comparison, build both launchers from the same driver. Pass both build directories so the driver can verify their manifests. Use `standalone` and `tk-open --attempts 4 --sizes 0 480` for a stock desktop check. Each packaged `tk-open` launch also records `running_tmp_bytes` and `left_tmp_bytes` in a private temporary directory after the first report and after the injected exit. They measure logical sizes at two points, excluding links. Report these separately from installed files, download size, peak allocation and total bytes written. For Tk button measurements only, add `--tk-probe` to both standalone builds and use `tk --attempts 4 --samples 9 --sizes 0 480`. Never release the instrumented build.

The release build also extracts its own archive into a new folder outside the source tree. It checks all packaged file bytes and link targets, verifies the macOS signature and runs the extracted launcher’s `--check-build`. On Windows the download is the executable, so this test measures a local copy. `install_seconds` covers extraction or copying. `installed_check_seconds` is a separate build check. Download time, operating-system security prompts, dispatch and real device installation remain separate field checks.

```sh
python -B benchmarks/build.py managed --revision BASE --output ../base-app
python -B benchmarks/build.py managed --revision CANDIDATE --output ../candidate-app
python -B benchmarks/report/pair.py --before BASE --after CANDIDATE --packages ../base-app ../candidate-app --output ../startup launch --samples 4 --via-icon
```

### Paired comparisons across hosted desktops

In **Offline packaged performance**, choose `history` or `packages` and supply the full commit SHA of a trusted baseline in the selected branch's history. Each hosted worker runs both builds in three alternating pairs. The history plan measures managed state with and without images, plus standalone reporting. The packages plan uses the shipped entry points, twelve launches per revision and 102 jobs per revision in each edition. The hosted package comparison uses Chromium. The target and browser selectors apply only to dedicated shifts.

The six hosted runner labels cover Windows, Linux and macOS on x64 and ARM64. Check the actual architecture, Python and recorded errors on each worker. Windows on ARM uses the runner's existing Python. A missing wheel, display or unsupported binary is a failed or blocked case. Keep those results separate from machines that ran the test. These short comparisons cannot certify a shift.

Run either plan locally in an isolated environment with the benchmark requirements installed. Replace `BASE_SHA` with the full commit ID.

```sh
python -B benchmarks/report/runner_pairs.py history --before BASE_SHA --output ../history-pairs
python -B benchmarks/report/runner_pairs.py packages --before BASE_SHA --output ../package-pairs
```

## Workloads

Use `python -B benchmarks/run.py WORKLOAD --revision HEAD --output ../trial.json` to run one profile. The default history sizes are 0, 480, 2,000 and 10,000. Adjust them with `--sizes`. Use the same past ISO timestamp with a UTC offset in `--through` for paired standalone, record, imports, tk and tk-open profiles to avoid changing the day split during measurement.

| Workload | Question answered |
| --- | --- |
| state, open, sequence | How long do warm and edited state, polling, process startup and a permanent number reservation take? Can an old file change lead to reuse of a number? Use [sequence with --after-import](COVERAGE.md#file-changes-and-upload-numbers) for the first reservation after importing many records. |
| overlap | How long does requesting a page take just as history verification or upload numbering begins? Use two indexed revisions with `--samples 34 --images`. Add `--coarse` to force matching timestamps. Thread CPU and wall times are separate. This forces contention, so it cannot establish how often it happens. |
| background, maintenance, uploads | What work do idle and pending checks do? What happens to retained records, corrections, expiry and lost acknowledgments? |
| setup, launch, idle | Can an operator go from an empty home to a counted job? How quickly does it reopen? What is the five-minute camera-off cost? |
| gallery | How much data does revisiting a shift with 40 jobs load? Does keyboard review reach the oldest job and open the right images? |
| edges | How long from signal file change until a waiting window is notified and can read the new state? This excludes camera and screen latency. |
| control, watch | How much of the process-tree cost belongs to drawing simulated streams alone, and how much to live monitoring? Use a matched duration. For steady views use `--identical` with both commands. Frames still arrive at 30 fps. The `watch` test times the two-second camera check when all incoming views match their previous samples (`full_frame_ms`). Keep inclusive usage visible. |
| vision, drift, look, worker | Separate view comparison, fresh sampling and optional calibration worker startup and computation. Use `--profile` for call counts or renderer hotspots. Run worker in environments with and without OpenCV. |
| browser, shift, outage | Time actions, camera cadence, photographs, queueing and receipt. Compare stored files and uploads, view identities, image tags, timing, local results and screen totals. |
| local-http | Reuse one local connection for a short reply, the authenticated state and an entire JavaScript file. With `--images`, upload the same practice photos as in `photos` and verify saved bytes, roles and timing labels. Times include the client and local service. Header time runs from sending the request to receiving the headers. Body time covers the remaining wait and read. |
| photos | Time practice start, each managed JPEG save and finish without the browser or HTTP. Use one to four views, including a wrist view from three up. Check the raw bytes, checksum, camera and moment on disk. Each sample uses new 720p or 1080p before and after photos and three 640×360 motion photos. The optional profiler uses one additional practice run outside the samples. |
| rtsp | Standalone network camera with FFmpeg 5+ and libx264 installed. Use 720 or 1080. One synthetic H.264 stream on loopback, 30 frames per second, one key frame per second, different join positions. Repeat with `--b-frames 2` to exercise frame reordering. Check each saved JPEG against a separate decode of the same bytes. Record time through RTSP playback, full time to picture, video payload including TCP interleaving headers, fixture thread CPU, Station thread CPU and POSIX decoder CPU. This measures a snapshot, excluding video generation. No real camera or driver. |
| interfaces | Use all nine standalone reader fixtures with socket pairs or loopback UDP. Check request whitelists and outcomes. Measure a local image, newest-file lookup among 0–10,000 older names, HTTP and MJPEG bytes in memory and FFmpeg argument construction with a stub for RTSP, AVFoundation, V4L2 and DirectShow. No devices or external connections. Add `--profile` for parser costs and Python allocation peaks. |
| exports | In fresh CLI processes, write the summary and the complete pack. Both commands include their normal startup and durable file writes. Separately check the summary, archive, photo contents and counts after each repetition. |
| standalone, record, imports | Generate reports, open an existing latest-day page with `--images`, export, record two stills per view per new attempt and reconcile external records with independent site receipts. Use `standalone --same-day` or `record --same-day` for a dense day ending at least three hours after local midnight. |
| tk, tk-open, tk-idle, tk-run, tk-shift | Separate button responses, report readiness on stock launch, idle resources and live CLI-to-report latency. In the instrumented build, `quit_ms` covers the Quit handler. `quit_to_exit_ms` also includes the final probe write, interpreter shutdown, launcher cleanup and parent notification. Both start after any operator decisions. Keep these separate from forced exits in recovery tests. `tk --pair-delay 0.25` replaces the Watch interaction with a simulated failed connection and records the artificial wait separately. |

For repeated exports use a fixed local history. Choose an ISO time in the past to hold the number of active records constant across trials. For example, run the following in the repository with a new output folder.

```sh
python -B benchmarks/report/pair.py --before BASE --after CANDIDATE --output ../exports exports --sizes 0 480 --images --samples 34 --through 2024-01-08T20:00:00+00:00
```

The output includes the size of the files, summary content digest excluding the time of export, total elapsed time and child CPU where available. Times include writing the files. Reading the archive back, checking CRCs and comparing image hashes are outside those times. Each sample opens both commands, and `pack` itself writes a new summary. The latest 480 jobs have images with `--images`. Files are replaced on each iteration. A long batch with pictures can write many gigabytes. Use `--samples 1` for a short screen and add larger histories separately.

The standalone `record` and `tk-run` workloads accept zero to four views. Use `--views 0` for an independent synthetic machine reading. Other counts supply distinct before and after files including wrist and opposite views at three and four cameras. These are stills with a supplied verdict, so they do not measure a video driver.

The synthetic job log includes the scheduled start delay, the end signal, the next ready signal and the time the driver observed the next scene assignment. A delayed generator may leave no time for a final frame. Count the failure and look at `end_to_ready_ms` before attributing a missing photo to Station. Never count a held attempt as successful.

Standalone `tk-run` and `tk-shift` separate generator wall and CPU time from CLI time, while retaining scheduled-to-saved latency. On Windows the CLI counter uses [the process handle and GetProcessTimes](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-getprocesstimes). Python [os.times](https://docs.python.org/3/library/os.html#os.times) cannot provide Windows child CPU time. Missing handle access leaves combined CPU unknown.

For camera trials, vary `--views 1` through `--views 4` and `--height 720` or `--height 1080`. The synthetic source targets 30 fps. Record measured rates and device roles. A source setting is insufficient evidence of actual delivery. Use `--timing camera`, `signal`, `loss`, `reconnect` or `loss-reset` in short trials. In camera timing the fixture alternates work and reset motions. Preserve the expected reset verdict. Vary the period and count with `--period` and `--attempts`. Record the duration beside each tested rate and verify sustained capacity separately. Full shifts fix the count, period and standard views. Use stock builds for qualification.

The `receipts` workload measures the repeated reads a live desktop and Watch make of attempts.csv and orders.csv. It checks the dashboard, the Watch reader and the page regeneration request after an in-place verdict correction with unchanged length and modified time. A stale page fails the run. For example, run `python -B benchmarks/run.py receipts --revision HEAD --samples 34 --profile --output ../receipts.json`.

### Watch history

Use `python -B benchmarks/run.py incidents --revision HEAD --sizes 0 480 2000 --samples 34 --profile --output ../incident-reader.json` to measure a cold list, checking holds, the Watch status command and opening a named incident. Use `tk-incidents` with a graphical session and Tk for the corresponding window refreshes. Each nonempty fixture leaves one incident open and marks older incidents as false alarms. It starts no watch or alert channel. Keep first reads separate from warm samples. Default fixture files age during a run. Use `--incident-age recent` to keep the reader's clock at the last write and force verification of recent files. Use `--incident-age settled` to wait 1.1 seconds before starting the timer. The latter still checks actual bytes on Windows and coarse volumes. For comparisons, use the same workload arguments with `benchmarks/report/pair.py` to collect three alternating pairs.

## Capacity

Compare several periods with the same built release on one isolated host. For example, to screen the available camera counts, use

```sh
python -B benchmarks/report/capacity.py browser --package ../managed --revision HEAD --browser chromium --via-icon --limit-inspector --periods 6 4 --attempts 6 --output ../screen-rates
python -B benchmarks/report/capacity.py browser --package ../managed --revision HEAD --timing signal --via-icon --limit-inspector --periods 6 4 --attempts 102 --samples 102 --output ../signal-rates
python -B benchmarks/report/capacity.py browser --package ../managed --revision HEAD --timing camera --via-icon --limit-inspector --periods 12 10 --attempts 102 --samples 102 --output ../camera-rates
python -B benchmarks/report/capacity.py tk-run --package ../standalone --revision HEAD --heights 720 --views 0 1 2 3 4 --periods 2 1 --attempts 102 --output ../stills-rates
```

These use the build folders from `benchmarks/build.py`. Each combination runs sequentially. Use `--heights` and `--views` to select fewer. Include a slower rate when the first rate fails. Try a faster one when every rate passes. The output keeps every trial with its timing and count, including failures. The shortest verified period stops at the first miss or unknown, including an inconclusive repeat. A short screen cannot establish throughput. The analysis allows 1% timer overhead for the last sample and shows the observed rate. Camera resets count as events and are excluded from the job rate. Rates include the simulated generator and local service. Only the separate eight-hour runs test a full shift.

## Running the standalone tests locally

For a faster local check on a machine with two spare cores, run this from the repository root.

```sh
python -B benchmarks/report/root_tests.py --workers 2 --output ../standalone-tests
```

Both processes discover the full root suite. Each runs a different group of whole modules in a separate temporary home. The command verifies that every discovered test ran once. A failed case, a worker that stops early or mismatched discovery fails the command. Choose a new output folder outside the checkout. It contains the test logs and case identifiers, including skips. Delete the folder when you no longer need those results.

Use `--workers 1` with a different output folder to compare time and resource use under the same conditions. On a memory-constrained machine the serial run may be faster. Keep the regular CI run and the separate managed, desktop and browser suites. This command covers root discovery only.

## Reading results

```sh
python -B benchmarks/report/progress.py ../managed/3-shift.json ../standalone/3-tk-shift.json
python -B benchmarks/report/verify.py --output ../checks.json ../managed/1-launch.json ../managed/2-idle.json ../managed/3-shift.json ../managed/4-outage.json ../standalone/2-tk-idle.json ../standalone/3-tk-shift.json
python -B -m unittest discover -s benchmarks/report
```

If a browser trial must be stopped early, interrupt the Python driver. It checks for a stop between browser calls so the driver can close the test page, server and receiver. Let cleanup finish. An interrupted result counts as a failed trial. Start a new run with a fresh output path.

For long runs, `verify.py` includes `measurements.half_hours` with private memory, handle, thread and process counts. Read the full 30-minute windows in order, ending at the last steady-memory window. Each counter has its own sample count. Compare that count with `surveys` or, for memory, `private_surveys`. Missing browser or process data cannot establish a flat trend. Inspect sustained increases even when first and last medians meet the memory limit. The receiver is excluded.

Keep JSON files next to their compressed sample streams and logs. The progress tool reads partial checkpoints without counting a response as a reconciled attempt. The browser records successful finish replies in `save_at_ms` and rejected replies in `failed_finish_at_ms`. Both contribute to response latency. In older results without `failed_finishes_in_window`, the save response count includes HTTP errors. When jobs are missing or extra, receipt numbers can shift. Check starts and photo identities before interpreting those per-job latencies. Inspect the final failures even when a stage exited normally. Leave missing counters, short samples and interrupted runs unverified. Check receiver and source timestamps, unknown work, delayed observations, memory trend, and descriptor and thread counts as well as the latency table.

The comparison includes sample counts, first, median, median absolute deviation, nearest-rank p95 and p99, worst, per-pair changes and comparison issues. The direction label requires three or more paired changes all beyond 5% in the same direction and a median change larger than twice their median absolute deviation. Treat this as a noise screen. An interrupted or mismatched trial makes all direction labels inconclusive. Complete samples preceding a damaged gzip tail remain available to investigate the failure. Require at least 100 observations for each frequent latency on each side and ten independent launches for a startup claim. Keep the first observation and the warm distribution separate.

For an additional Chromium endurance measurement use `--limit-inspector` on `browser`, `shift` or `outage` without a CPU profile. This optional driver uses Playwright’s browser pipe and a separate target with a 1 MiB Network inspector buffer, 64 KiB per resource and no POST preview. This only limits diagnostic copies. Capture, POST bodies, receiver comparisons, trial logs and the actual browser remain in the measurements. It retains the same fixture, real navigation clicks, HTTP error reporting and loopback request filter. A blank tab services callbacks and is included in all costs. The original Playwright driver remains the default. Run each comparison with one driver throughout and disclose the choice, including any overhead. Never subtract an estimate of the inspector’s cost.

For a short stress test, add `--limit-inspector --renderer-slowdown 4` to `browser` with a Chromium engine. The slowdown applies to the isolated tab, including the camera generator. The server, storage, display and other processes still use the host computer. Record these results separately from physical hardware results. A full shift cannot use this switch.

Run the following diagnostic twice with a new output path, once with `--signal-tail ready` and once with `--signal-tail cut`. The fixture keeps the previous tray and job tag on the side camera for 245 ms after each tray change, without moving the program's transitions. `side_buffer` records the observed delay and frame count. Both modes observe another 14 seconds after the capacity window. The first continues to report an idle program. The second disconnects at the end of the last cycle. Check the saved and displayed totals, every view and tag, and any uncounted recording. A deliberate interruption can fail strict reconciliation. Preserve that failure and inspect the hold separately. Neither mode changes a shift or outage test.

```sh
python -B benchmarks/run.py browser --timing signal --views 2 --height 720 --attempts 10 --period 4 --side-lag-ms 245 --signal-tail ready --output ../stagger-ready.json
```

Add `--with-housekeeping` to the paired `edges` command to include background file notifications when available. The original direct wait remains the default. The CPU measurement there is the waiting thread alone. Use the packaged browser run for total resource cost.

For Mac WebKit resource measurements, the driver creates one private copy of the Playwright engine in the disposable profile. Keep another 512 MiB free. macOS runs the renderer, GPU and network services outside the launcher's process tree. Only helpers with executables under this run's private folder count. The driver checks for all three services. Older Mac WebKit CPU and memory figures are incomplete. The launch and setup trials do not need a copy.

The browser meter includes the browser driver's descendants. The drawing control measures an independent synthetic stream workload. Do not subtract two unmatched samples to certify a CPU limit. The receiver is a separate process. On macOS the region sampler estimates private resident and swapped pages. RSS and physical footprint are separate metrics. Platform energy counters are raw units. GPU use, battery draw and physical device costs need separate instrumentation where unavailable.

The manual `Offline packaged performance` workflow contains hosted smoke checks and isolated desktop jobs for longer tests. Dedicated runner labels are `station-performance-` followed by the chosen OS and architecture. They require a preconfigured test account, a display and the optional environment above. A label alone does not prove the hardware configuration. Verify it in the results. Keep release packaging and test builds separate.
