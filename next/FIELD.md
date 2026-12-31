# Measuring a workcell before a job

Use the existing manufacturer's reader for the actual hardware. The installation catalogue in `station/installation-v1.json` describes recognition, simulation and feedback separately. The table in `profiles` is also available through `station.equipment.capabilities(driver, armCount)`. For example, the three two-arm I2RT installations share a driver but need separate surveys. A paired UR5e simulation has no paired UR controller reader. Anvil OpenYAM has its own driver. The built-in physical YAM driver stays disabled.

Run these commands from this directory using Station's Python environment. Drafting a profile does not open any device.

```sh
python -m station.field draft ur10e > worksheet.json
python -m station.field draft two-openyam > pair.json
python -m station.field draft --help
python -m station.field binding worksheet.json
python -m station.field inspect installation.json --sample field-sample.json
```

The last two commands require completed measurements. A blank worksheet must fail. Profiles include `one-yam`, `abc-box`, `yam-box`, `tray` (the exact two-YAM kit), `desk` (NexArm), `openyam`, `two-openyam`, `ur5e`, `ur10e`, `xarm6`, `piper`, `so101`, `lite6`, `droid` and their supported variants. Monitoring and simulation can run without qualifying motion. A worksheet cannot install a controller.

## Existing external controller programs

Set the observed hardware ID to the Station assignment, owner to the exact controller asset, job to the Station job, controller to the measured program revision, and rules to `field.fingerprint(runner.plan)`. Policy descriptions expose the calculated revision on `production.MeasurementRequired` before an executor exists. Give every arm its own ID, ordered side, bus, firmware, tool and payload. Enter each assigned view using its Station role, stable ID, source, model, bus, external designation and actual width, height, color and fps in stream. For the tray and desk reference kits, Station uses the role `robot` for the first `wrist` camera. All three assigned views and the exact tool must match, even when the policy only consumes the overhead image. Record the safeguards, versions, host, limits and zones. Keep tools and streams consistent with the controller and the qualified installation. Bind each physical test to the exact digest and evidence expiry. Never transfer test results to another machine or program.

Keep the completed `installation.json` in the controller's job directory. Supply the independent inspector as newline-delimited JSON through `python -m station.field_run JOB_DIRECTORY`. The site owns its sensor source, safety system and shutdown procedure. No generic voltage range applies across controllers. A message needs local Unix times in seconds, current installation digest, ordered arms, camera IDs, positive connected, responsive, powered and protected readings, a false fault flag, temperature, drift and wear. Each drive must name its ID and side and independently confirm health, following and power with a sample under 250 ms old. Use the fields in `tests/field_fixtures.py` as an executable format reference. Never use its synthetic observations at a station.

Frames must include a unique exposure ID and capture time on the Station clock, clear visibility and depth where required. For inference, supply a nonempty scene revision from the independent inspector. Change it when the target or relevant surroundings change. The policy waits for later robot and camera observations within the original deadline. Changed evidence withdraws permission. Control still depends on the local guard and expiring controller lease.

For a process without a grasp, explicitly specify survey.operation as `process`, give each applicable zone a measured uncertainty and tolerance and report error by zone. For a pick, supply the held-out cold and warm measurements in both directions, part and jaw dimensions, wear, table reference and drift allowance. By default each hand has to complete a pick. Sites with a non-picking support arm can bind an explicit nonempty subset of IDs in survey.pickingArms. All drives remain mandatory.

## Optional independent stereo measurements

A trusted local camera owner can supply synchronized base64 JPEG images keyed by two fixed camera roles per picking hand. Set survey.instruments to a map keyed by the actual picking arm IDs. Each instrument uses `stereo-aruco-v1` as in `tests/test_field_sensor.py`. Survey the base, table, both inner pads and upright part in mm and set mount to `fixed` on the corresponding cameras. Shared views must use distinct hand and part marks. Moving wrist cameras cannot serve as fixed datums. The collector checks exposure quality, identity, timing, drift and geometry. It consumes the images locally and never stores them in the measurement file.

Identify the active attempt and send one step at each observed transition under steps[arm ID], with action and actual contact. Use approach while open at the surveyed engagement point, close, travel through lift and retention, release, then travel through retreat. The inspector derives tool and part positions from the images. See `tests/test_field_fleet.py` for the complete input sequence. Alternative qualified instruments can report the same timed contact, visibility, tip, object and separation measurements directly in proof.grips. An instrument configured for raw stereo rejects supplied hand poses and precomputed grip events.

## Fixed RGB-D measurements on the tray

For the D435 overhead view use `aligned-depth-aruco-v1` on each hand. The measurement is independent of the requested trajectory. A trusted local camera owner supplies aligned color and depth. It must use the manufacturer's calibrated alignment and optical-axis depth units. The two moving D405 wrist cameras remain required for observation. Never use a wrist as the fixed reference.

Use `roles: ["above"]`, the aligned color lens calibration, surveyed plate coordinates, the actual `mmPerUnit` and the largest qualified plane fit residual in `maxResidualMm`. The residual must be within the survey uncertainty. Each hand and object needs distinct tags. Send the overhead JPEG in `images.above` and a corresponding `depths.above` object with sensor ID in `sensor`, matching exposure `id`, Station clock timestamp `at` and `z16` containing base64 little-endian uint16 values in image row order. Zero and saturated depths on sampled plate interiors, repeated buffers and over 10 ms of color to depth skew invalidate the observation. Surveyed origin, plate shape and drift checks still apply.

See `tests/test_field_depth.py` for projected fixture inputs. They do not establish physical sensor range, depth accuracy, exposure synchronization, pad visibility or safe operation. Run the camera owner locally and qualify the actual stream, under load, before making any physical decision.

## Stops and completion

The executor creates an exclusive `cycle.pending` file before dispatch. It keeps that file on interruption, uncertain delivery or rejected proof. Preserve it for qualified on-site recovery. Restart, network recovery and a repeated request cannot clear it. A local cutoff and independently validated controller stop remain essential.

Completion requires fresh independent proof with the same attempt ID, observation time, independent, agrees and stable flags. For picks, each required hand must demonstrate lift, retention, release and stable retreat. A failed comparison holds the program. The local `cycle-evidence.jsonl` contains the accepted measurement sequence. Physical approval and separate shift review remain necessary. A controller result cannot grant them.
