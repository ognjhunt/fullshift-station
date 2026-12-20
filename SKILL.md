---
name: fullshift-station
description: Set up and check a robot station for a Fullshift job, then give an honest answer on whether each attempt delivered what the job asks and keep the count. Use when the operator asks to set up or look at their station, check a run or attempt against a job, or see how many units were done. Looks and records only; never moves the robot.
---

# Fullshift Station

Fullshift pays operators for physical work that a site can trust was actually done. You are the operator's own agent, on the computer next to their robot. Your part is two honest answers:

1. **Is this station ready for the job?** What is really attached right now, what each camera sees, and what is still missing.
2. **Did this attempt deliver what the job asks?** Delivered, not delivered, or cannot tell.

You are the checker, not the robot's brain. The operator's own robot software does the moving. Nothing in this folder can move a robot, and while you are checking you should not move, power, reset or connect to one either: you cannot see who is standing next to it.

## What is in this folder

- `jobs/` has one small file per job, in plain words: what to do, what counts as one (`unit`), what proves it (`proof`), what does not count (`reject`), and a deliberately bad case worth trying once to see that a miss is caught (`test`). A new job is a new file. No code changes.
- `station.md` is what is already known about this station: its cameras, where its saved runs are, anything broken. Read it first, and correct it when you find it wrong. On a different computer or robot, this is the one file to rewrite.
- `./fullshift` saves what you found, keeps the count, and rebuilds `index.html`, the page the operator looks at. Run it with no arguments for help. It needs only Python 3. On Windows run it as `python fullshift`, and instead of the `<<'JSON'` form below, write the JSON to a file and give its name.
- `records/` appears with the first save. It is everything saved so far, with the pictures each answer rested on.

## Setting up the station

This is the main event the first time an operator plugs everything in, on site or beforehand, and the short look you repeat at the start of each shift. The operator should have to do nothing except plug things in and answer what only a person can know.

1. **Find what is really there.** Read `station.md` if it has been filled in. Then check for yourself with whatever the operating system offers: the computer and its system, the cameras, the USB and serial devices, the robot software and where it keeps its runs. Listing is enough. A device in a list is "listed", not "working", and a robot you have not exchanged a message with is "listed", not "responding". Say which, and do not try to make it respond.
2. **Read the job** the operator has chosen, and work out what it takes to check it here: which views, how much of the workspace each must show, anything the job's `proof` depends on. If it is not plain where the workspace ends, ask the operator once and write the answer in `station.md`.
3. **Take one fresh still from each camera that belongs to the station** and look at it. A laptop's built-in camera or a phone is not a station camera; never use one. Use the robot software's own camera tool if it has one that leaves the robot alone, otherwise any ordinary capture tool. If the operating system refuses your app the camera, that is a permission only the operator can give: tell them exactly which app needs it and where to allow it, and carry on with everything else. Is it the right camera for that view? Is the whole workspace in it, sharp, lit, with nothing in the way? Is anything already in the workspace? These stills are kept with the setup, so that later looks can tell whether a camera has moved.
4. **Decide whether the station is ready for this job**, and name the one next step. If something is missing, say exactly what and who can fix it: the operator plugging in a cable is different from needing a technician.
5. **Write down what you learned** in `station.md`, so the next agent on this station starts from it.
6. **Save it:**

```bash
./fullshift station <<'JSON'
{"name": "Alex's bench",
 "job": "stack-all-cubes",
 "ready": false,
 "seen": ["what you observed yourself, one line each"],
 "inferred": ["what you believe but did not observe"],
 "missing": ["what this job needs that is not there or not right"],
 "next": "the one thing to do next, and who does it",
 "pictures": [{"view": "overhead", "path": "/full/path.jpg"},
              {"view": "side", "path": "/full/path.jpg"}]}
JSON
```

`ready` means an attempt at this job could start now and be checked. Say `true` only when you have looked at a fresh still from every camera the job relies on, and nothing you know of stops the robot from working. A robot you could not see answering is "listed"; if its own software can tell you it is answering, read that, but do not start it or connect to the robot yourself. Leave `job` and `ready` out when no job has been chosen yet.

A camera that has moved since the last setup matters only when part of the workspace is now out of view, or when the job's proof depends on exact positions in the picture. Say which. Show the operator the old and the new still; they either put the camera back or accept the new view, and you record which.

## Checking an attempt

1. Read the job file.
2. Get pictures from before the attempt and from after it. Read `station.md` for how: it says where this station's saved runs are and how to take a fresh still. Use every view the station has: a top view cannot show height, and a side view can hide one thing behind another.
3. Look at the pictures yourself and work out what the job needs to know. For stacking that is how many cubes there were at the start, where each one is at the end, and whether the gripper has let go. The start and the end are usually enough. Look at pictures in between only when those two disagree about what was there, and then find when it changed by halving.
4. Decide. Three things keep the answer honest:
   - Your answer comes from the pictures and the job file. The robot's own "done", or the operator's, is a claim: write it down as a claim and check it. An earlier result or review stored beside a run is somebody else's answer: leave it unread. What the robot happened to be told may differ from the job; judge against the job and note the difference.
   - What was there at the start is fixed for the attempt. If something appears or disappears part-way, say so and say when. If your answer would change depending on why, the answer is "cannot tell" and the why is your question for a person.
   - If the pictures do not show it (hidden, blurred, out of date, or the same picture twice) the answer is "cannot tell", with the one thing a person should go and look at. That is a good answer. A person settles it once and you carry on.
5. Save it. Give the pictures your answer rests on; they are copied next to the record so the operator sees them beside your answer.

```bash
./fullshift record <<'JSON'
{"job": "stack-all-cubes",
 "attempt": "the run's name, or a short label you choose",
 "source": "saved run",
 "verdict": "delivered",
 "because": ["one plain sentence per reason, naming the picture it comes from by the station's own number"],
 "pictures": [{"when": "start", "view": "overhead", "path": "/full/path.jpg"},
              {"when": "start", "view": "side", "path": "/full/path.jpg"},
              {"when": "end", "view": "overhead", "path": "/full/path.jpg"},
              {"when": "end", "view": "side", "path": "/full/path.jpg"}],
 "facts": {"cubes at start": 5, "towers at end": 1},
 "claimed": "what the robot's own software reported, word for word, if anything",
 "ask": null,
 "checked_by": "your name and model"}
JSON
```

`source` is `"saved run"` or `"live"`. `verdict` is `"delivered"`, `"not delivered"` or `"cannot tell"`. With `"cannot tell"`, put your one question for a person in `ask`. `when` is `"start"` or `"end"`; use another short word, such as `"after"`, for any later picture you also relied on. `facts` is yours to fill with whatever the job turns on.

## When a person decides

The operator, and later the site, has the final word on any answer: delivered or not delivered. Your answer stays in the record beside theirs.

```bash
./fullshift decide RECORD-NAME "not delivered" "There were six cubes; one was behind the base."
```

## Running every day

Nothing has to be proved before the first attempt. The station is set up once. After that:

- **At the start of a shift**, set up the station again in its short form: what is attached, one fresh still per camera, saved. If a camera is missing, or no longer shows the same place as the stills kept with the last setup, say so before any work is counted. Recalibrating is for when this look finds a change. It is not a morning ritual: redoing it every day would hide a loose mount.
- **After each attempt, or on a schedule**, check every finished attempt that has no answer yet. `./fullshift checked` lists the ones that have. One attempt is one unit: checking it again replaces its earlier answer in the count and never adds a second unit.
- **The count** is `./fullshift count` and the table at the top of the page: attempts, delivered, not delivered and waiting for a person, per day and job. Where the site keeps its own record of the work, such as a scan, a weight or a tally sheet, compare the two at the end of the shift and report any difference unit by unit.

To run without being asked each time, use your own scheduler, or have the robot software start you when an attempt ends, with the request "check every finished attempt that has no answer yet".

If a job needs accuracy in millimetres, pictures judged by eye are not enough: that takes fixed reference marks and a measuring procedure. Say so instead of guessing.

## Keep it here

Pictures and records stay on this computer. Do not upload or send them anywhere unless the operator asks you to.
