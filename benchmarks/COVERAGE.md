# Station fixture map

Use a disposable account, temporary Station and application homes, and the [offline benchmark](README.md). The fixtures supply simulated inputs only. Never point one at an installation. Real camera discovery, controller connections, job starts, approvals, production accounts and billing are outside the suite.

## Platforms

Check the [standalone release workflow](../.github/workflows/tests.yml), [standalone requirements](../MONITOR.md), [managed requirements](../next/README.md) and [managed workflow](../.github/workflows/next.yml) at the SHA under test. The managed distribution targets Apple silicon macOS, Windows x64 and Linux x64. The standalone Linux desktop targets glibc 2.39 or newer on x86-64. A Python source run, an archive listing, an emulator and a native release launch give different evidence. Record each separately.

Use one native test desktop per OS and machine class. Include a four-core, 8 GiB SSD computer with integrated graphics and a typical 16 GiB computer. Record exact models, OS releases, memory, disk, graphics, available space, AC or battery, power mode, browser, SDK, Python, packaging and display state with the results. Repeat on Intel Macs, Windows ARM or Linux ARM only as separate compatibility rows with the actual distribution or interpreter named. A Python import does not establish desktop or camera support.

### File changes and upload numbers

Windows can report a creation time where POSIX gives a last metadata change time. Filesystem timestamp resolution also varies. See [Python's stat fields](https://docs.python.org/3/library/os.html#os.stat_result.st_ctime_ns) and [filesystem resolution](https://docs.python.org/3.12/library/os.html#os.stat_result.st_mtime_ns). Preserve the local run files as the source of truth. On ambiguous volumes the managed server rechecks bytes during rolling reconciliation, setup checks and number assignment. The standalone report rechecks affected records. Extra disk reads can matter on a slow drive.

Use `python -B benchmarks/run.py sequence --revision HEAD --coarse --sizes 480 2000 10000 --samples 102 --profile --output ../coarse.json` on a revision with the run index. This simulates identical run timestamps and still performs real disk reads. Repeat without the flag on native Windows and with the intended storage. Run `tests.test_history` from next and `test_fullshift` from the repository root for same-length edits, expiry, corrected counts and rebuild checks. The simulation does not exercise a Windows driver or a FAT disk.

Use `python -B benchmarks/run.py sequence --revision HEAD --after-import --images --sizes 480 2000 10000 --samples 102 --profile --output ../import-check.json` to repeat the first number reservation after a bulk import. This simulates a first read while every timestamp was still ambiguous. Before timing, the fixture waits 1.1 seconds and resets only the cached age flags for each sample. On a precise volume, `settled_after` counts the records eligible for cheaper checks once their actual bytes have been verified. Zero can be correct on Windows or a coarse volume. Compare with a normal reservation and with `--coarse` separately.

### Keyboard

For keyboard-only setup, run `tests.browser.test_page.FirstDay.test_without_a_mouse`. On macOS WebKit the test tries a plain button first and follows the browser’s Tab or Option-Tab behavior through the entire setup. It does not change preferences. The shortcut can vary with [Safari and macOS keyboard settings](https://support.apple.com/guide/safari/keyboard-shortcuts-and-gestures-cpsh003/mac).

## Standalone

Run `python -B -m unittest discover -v` at the repository root. Run `python -B benchmarks/run.py interfaces --revision HEAD --samples 34 --profile --output ../readers.json` for one timed pass and use the paired command for comparisons.

| Input | Fixture | What to inspect |
|---|---|---|
| Universal Robots binary and PolyScope X, UFACTORY xArm, Dobot v3/v4, Yaskawa HSES | `test_robots.Robots`, `interfaces` | Protocol-specific responses, versions, state and fault decoding, allowed reads, timeout and malformed data. The timed Dobot case uses v4. |
| PLC Modbus, HTTP JSON, MTConnect, MQTT | Same nine-reader suite | State mappings, offsets, topics, stale responses, credentials, connection closure. Peers use socket pairs or local UDP. |
| Robot software and file integrations | `test_sources`, `test_outbox`, `test_robots`, `imports` | Outbox, LeRobot, ROS 2 bags, folders, behaviour trees, mapped tables and runs. Reconcile original rows with independent receipts, corrections and repeated input. |
| Other brands and serial arms | `robots.OTHERS`, `test_robots`, `test_sources` | FANUC, KUKA, ABB, Franka, Kinova, Doosan, Stäubli, Unitree, servo arms and ROS 2 use existing programs or supported exports. These names are guidance, not extra direct control drivers. |
| Named file, newest file under a pattern | `test_cameras.TakeTest`, `interfaces` | Incomplete writes, ties, subdirectories, hidden files, stale and growing inputs. The timing fixture uses old metadata plus a real synthetic JPEG. |
| HTTP snapshots and MJPEG | `test_cameras.WebTest`, `MultipartTest`, `interfaces` | Local HTTP, authentication, refused redirects, split markers and malformed streams. Compare 1,460-byte and 64 KiB chunks. |
| RTSP H.264 over TCP | `rtsp` | Real FFmpeg decoder, loopback simulated source with independently decoded reference JPEG, no login or physical network. |
| RTSP and USB video | `test_cameras.TakeTest`, `interfaces` | FFmpeg calls intercepted and checked for RTSP, Apple AVFoundation, Windows DirectShow and Linux V4L2. No device, decoder, bus or driver latency is implied. |
| Fixed, arm, moving or unknown mount | `test_cameras.LookTest`, `CarriedTest`, `LayoutTest`, `test_camera` | Fixed references, markers, pose checks, changed views, loss, stale frames and holds. |
| Independent readings and captured stills | `record`, `tk-run`, `test_fullshift`, `test_monitor`, `test_watch_panel` | Zero views use a supplied machine reading. One to four views use separate before/after images. The verdict is supplied. Verify hashes, count, report readiness and review. |
| Offline operation and sharing | `test_watch`, `test_fleet`, `test_share`, `test_channels`, `test_startup` | Recovery and notification fakes, account boundaries, restart, reporting and exports. |

## Managed

From `next/` use `python -B -m unittest discover -v -s tests -t . -k tests.test_` for non-browser tests. Run `python -B -m unittest tests.browser.test_page tests.browser.test_control` with `STATION_BROWSER` set in turn to chromium, firefox and webkit. Leave the standard Station port free for tests of reopening and simultaneous launch. Review skips in every log.

| Input | Test modules under `next/tests/` | Boundary |
|---|---|---|
| UR5e, UR10e | `test_workcell`, `test_unattended`, `test_qualification` | Fake programs and library loopback using the documented RTDE Python client 2.8.4. No connection to a controller. |
| UFACTORY xArm 6 | `test_workcell`, `test_robot_check` | Fake reports and SDK decoder. Check the SDK-specific test actually ran. |
| I2RT YAM | `test_robot_check`, `test_workcell`, `test_unattended` | One or two simulated SDK objects. Validate reply age, faults, joint and identity checks. The documented 1.1.2 path requires separate device qualification. |
| Anvil OpenYAM | `test_robot_check`, `test_hardware`, `test_unattended` | Simulated Anvil Web 2.2.0 responses, zeroing plan and service identity. |
| NexArm and Hiwonder | `test_hiwonder`, `test_hardware`, `test_position`, `test_robot_check`, `test_movement` | Synthetic bench and manufacturer evidence, qualification, disconnect, reference views, simulated positioning. No physical movement. |
| Vendor status file | `test_hardware`, `test_robot_check` | Mismatched installation, stale, faulted and simulated reports. |
| Optical and stereo checks | `test_stereo`, `test_unattended`, `test_automatic`, `test_qualification` | Real optional OpenCV worker on synthetic inputs, fresh frames, ambiguous tags, unsuitable geometry, process loss and holds. Check with and without the optional libraries. |
| Camera identity and previews | `browser/test_page`, `test_station`, `test_setup_test` | Drawn streams, device IDs, permission denied, duplicates, hot-plug, reload and background tabs. `setup` covers assignment and first work. |
| Job timing and commands | `test_timing`, `test_execution`, `test_dream_control`, `browser/test_control` | Local stubs for starts, expiry, revocation, stale or missed signals and cloud failure. Only pictures support the visual outcome. |
| Queue and storage | `test_history`, `test_maintenance`, `test_safe`, `test_managed`, `test_enrollment` | Delayed corrections, storage faults, retention, reopens, pairing and isolated receiver behavior. Use `outage` for the separately timed ten-minute network interruption. |

## Pending field validation

Only a separately authorized site test can establish physical compatibility. Use an approved installation, its normal manufacturer and site procedures and an authorized technician. Record versions, identifiers with private details removed, bus and power topology, connected view count, negotiated sizes and actual frame rate. Confirm mapping, calibration and fault reporting with approved reference material. Compare a pre-authorized known-good cycle and a known hold to independent evidence. Reconcile the local and received counts and the time, view and ownership of each photo. Stop on any equipment or site fault. Do not enable an installation based on a simulation.

For a new low-cost host, run the complete isolated software workflow first. Then measure the cost of the site's actual camera path separately. Keep package startup, first fresh frame, monitored intervals, input latency, private memory, CPU, energy where available and queue recovery in the evidence. Leave every missing measurement explicitly unknown.
