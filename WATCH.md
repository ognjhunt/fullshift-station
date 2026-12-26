# The watch

Station keeps watch over a robot cell while nobody stands beside it. It notices trouble, tells the right person in plain words, holds the work that cannot be trusted, and says that it is over only when that has been shown.

It works with any robot, any robot software, any AI agent and any set of cameras, also with none. It runs on the computer next to the robot with Python 3 and nothing else. **It never moves, stops, starts or resets a robot,** and it is not a safety system. The red button, the guards and the site's own rules stay in charge.

## Start

Say this to your agent: **"What is the one next thing to do at this station?"** It leads you from there, from the first day to every shift. Without an agent, type it yourself:

```bash
./fullshift next
```

On Windows it is `python fullshift next`. Then keep the watch going:

```bash
./fullshift watch
```

The [desktop app](MONITOR.md) keeps the same watch while it is open, with buttons instead of commands. To have the computer keep the watch by itself, also after a restart:

```bash
./fullshift keep-watch
```

Want to see it work first? This plays a made-up night with a camera that gets knocked. Nothing real is touched and nobody is called:

```bash
./fullshift practice camera-moved
```

## What it looks at, and when

| When | What |
|---|---|
| All the time | A picture from every camera each minute. What the robot's controller says. Which attempts begin and end. This computer: disk, clock, internet, sleep. |
| Every hour of the shift | One round: is everything in place, answering and unchanged? Is anything slowly drifting? |
| 45 minutes before the shift | Is the station ready? There is still time to put something right. |
| Five minutes after the shift | The shift sheet: good units, time, trouble, what changed, what is still open. |
| After anything changed or was repaired | Fresh proof before work counts again. |
| Each shift, week and month | The few checks only a person can make, such as the gripper and camera mounts. A reported stop failure blocks work until it is resolved. |

It never recalibrates on a timer, and it never recalibrates by itself. Doing that every day would hide a loose mount. It checks, and says when somebody has to.

## What it notices

Some sixty kinds of trouble. It finds these by itself, as far as this station's cameras and records can show them:

- **Cameras:** moved, slowly drifting, covered, dark, soft, stuck on an old picture, gone, or two swapped.
- **The robot:** stopped and why, gone quiet, in manual, stuck on one attempt, busy without finishing anything, slower than usual, failing more than usual, the same stop again and again.
- **Around it:** lights off, power cut, internet out, disk full, clocks that disagree, this computer asleep, records that stopped.

People, or your agent when it looks at a picture, report the rest: a jam, a spill, a smell, wrong goods, nothing left to work on, somebody hurt. Say it in your own words, without names: people on site and the agent on call read them. **If anybody may be hurt, press the red button and call the emergency number first.**

A camera that moved and a bench that moved look the same to one camera. Two cameras tell them apart. When it cannot tell, it says so.

## Who is called

You give it a short list of people: what each one does (runs the robot, stands in, is on the floor, has the keys, looks after orders, fixes the robot from afar), when they can be reached, and what the site lets them do.

| How bad | What happens |
|---|---|
| **Danger** | Everybody who could be near, on everything they have, at once, whatever the hour. |
| **Now** | The person who can act. Louder after 5 minutes. The next person after 10, and somebody on the floor to look from outside. |
| **Today** | One quiet message in working hours. |
| **For the record** | Nobody. It is written down. |

- **Nobody is woken for something they cannot change before morning.**
- Each message says what is wrong, since when, what to do and what not to do. Buttons answer it: I have it, I cannot, it is fixed.
- When a fix has not held, whoever said it was fixed hears so first. When only a person's word is missing, whoever has it gets one quiet message.
- It reaches people through Pushover, ntfy, Telegram, email, Slack, Teams, Discord, a web address of your own, or text messages. ntfy is free and needs no account. English and Spanish.
- Nobody's phone rings all night. After two loud calls to somebody in twelve hours the next one comes quietly, and rings after five minutes without an answer. Danger always rings.
- **A person counts as reachable only after they have answered a test alert,** with their phone locked and on silent. Station says so before the night, not during it.
- A computer that is off cannot call anybody. Connect it to [Fleet](FLEET.md) and the website notices the silence and emails you.

## When something is wrong

1. **Noticed.** Work made since the last good evidence is held when it can no longer be trusted. It is not lost and not counted.
2. **Somebody has it.** Station shows the ways to help that this site allows, soonest first. Often that is a person on the floor with a phone, not a drive to the site.
3. **"It is fixed" is a claim.** Station then looks for fresh proof by itself: new pictures that match the approved view, a controller that answers, a good unit.
4. **Work may count again.** For serious trouble a named person says so. This does not start the robot. Starting it stays with whoever runs it.

What was held stays held until a person decides it, the site's own record does, or it is checked again from pictures taken after the trouble was over.

Trouble that comes back is a new time of the same trouble. It starts again from the beginning, and what was made in between stays good.

## Any set of cameras

Ask **"Which cameras does this job want?"** before anybody travels:

```bash
./fullshift layout "pack orders into mailers"
```

It answers with the views that job is best watched with, what is missing here, what that costs you, and what can stand in for it. It is advice and not a condition.

- **Leave the cameras your robot's own model uses where they are.** A model that sees from a new place often stops working. Add others beside them.
- **Only wrist cameras:** a wrist camera moves with the arm, so it is compared by the parts of the gripper it always sees, or at one named pose if the robot's software says when it is there.
- **No cameras:** each unit is settled by the site's own scan, a scale, the machine, or a named person. The answer then carries what that record said.
- A camera can be a file or a folder the robot's software writes to, a web or video address, or a USB camera that nothing else uses.
- A camera that wants a login gets it with `./fullshift secret NAME WHERE`, where WHERE is that camera's own address. It is sent nowhere else.
- Keep network cameras on a network of their own where the site can do that. A camera somebody has tampered with could otherwise lead this computer's video program on to another machine.

Show Station the view once it is right, four to eight looks with the arm in different places, and have a person approve it. From then on it notices a shift of less than one percent of the picture's width.

## Any robot

Ask your agent to connect it, or look at what each one needs with `./fullshift settings source`.

- **Read directly over the network, looking only:** Universal Robots, UFACTORY xArm, Dobot, Yaskawa, and anything that speaks Modbus, MTConnect, MQTT or plain web pages.
- **Read from what your software already saves:** LeRobot datasets, ROS 2 bags, success and failure folders, behaviour tree logs, spreadsheets.
- **Everything else:** one line in the robot's own program. `./fullshift robot-line python` prints it, and also for C++, the shell, PowerShell, a PLC and ROS 2.

A counter that begins at 1 again every day gives many units the same name, and only one of them can count. Station says so. For a table with a line for each finished unit, add `"each_day": true` to its settings, and the date goes in front of each name.

Without any of these Station still watches the cameras. It then says "not known" for time and stops, and never guesses.

## Any AI agent

The rules above need no AI. An agent adds judgement: it reads the pictures when something happens and says what probably caused it, and it can check every finished unit.

- **The agent you talk to** can use all of this as tools. `./fullshift connect-agent` shows how for Claude, Codex, Gemini, Cursor, VS Code and others. Any agent that can run commands can type them instead.
- **The agent on call** is started by the watch itself. Choose one with `./fullshift settings agent`. It can read what it is given and answer, and nothing else. It cannot close trouble, approve a view or say that work counts: only a person can.
- **Checking every unit:** with `checks_units` on, the watch takes a picture when each unit begins and ends and asks that agent. It starts once a rehearsal was delivered and a bad case was caught. Pictures go to the agent's maker, and each answer uses your plan with them.

## The first day

`./fullshift next` leads a cell from the van to paid work in one day. Nobody drives before the list of things to do at home is done. At the site it always names one next step, for how long, and what your agent does meanwhile. It says when you are late and what to drop first, and what may never be dropped.

If the robot already stands where it will work, say so, and it leaves out what is only for a robot that has to be brought. What was shown at the robot in the 24 hours before still counts, but nothing from between the handover at the last place and this start. A day that was not finished can go on another day, if a person says that nobody has touched the robot since. After another tool is fitted, the safety review and the walk round the cell are open again.

A day ends with somebody beside the robot. Leaving it alone is a separate decision, on later evidence.

## What the website gets

Only when you say yes. For each trouble: what kind, how bad, since when and how far along. For each shift: units good, not good, held and open, where the time went, and how the checks went. Fixed words, counts and times. **Never pictures, names, phone numbers, order numbers or anything somebody wrote.** Your site and the people you add in Fleet see it, and can be emailed.

Held units are left out of the count until they are settled, so nobody is asked to pay for work that is in doubt. Station moves no money.

## If something gets in the way

```bash
./fullshift doctor
```

It checks everything at once, from the disk to every phone, and says for each thing that is not right what to do about it. Your agent can run it too.

- **A shift sheet can still change for two days.** An answer, a decision or the site's own list that comes later is taken in, and the sheet is written again.
- **A file that a power cut damaged** costs only what was in the damaged part. The rest is still read, and Station names the file.
- **The pages in `days/`** can be deleted. They are made again from the answers in `records/`, which must stay.

## What it cannot do

- Make a cell safe, or replace a safety review.
- See what no camera shows, or know what nothing records. It says "not known".
- Call anybody while its computer is off. Only the website can notice that.
- Tell a slow drift under about one percent of the picture from no drift.
