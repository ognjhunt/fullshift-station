# What this folder has been tried on

Updated 2026-12-20.

Each try-out is the same: a fresh AI agent that has never seen the station is given this folder and one plain request an operator would make, such as "Set up my station for this job". What it saves is then compared with what was really there. The stations, the agents' own reports and the scoring are on the `tryouts` branch of this repository.

Agents used: Claude (Fable, Opus, Sonnet and Haiku) and Codex (GPT-6.3 Astra).

## One real bench

A small desktop arm (Hiwonder NexArm), two USB cameras and a Mac.

- First-time setup, the arm check, one rehearsal of stacking five cubes, and a deliberately bad case, all on the real arm with the owner watching.
- Start-of-shift looks with the real cameras, including one that noticed the overhead camera had been knocked, and one with the instructions as they are now.

## Real footage of robots we do not own

Public recordings. Nothing could be moved; the agent wrote the job file and checked the attempts.

| Robot | Result |
|---|---|
| SO-101 arm, two cameras (LeRobot recording) | Six attempts delivered, as I read them myself; a recording cut off part-way was "not delivered". |

## Simulated cells

A physics simulator (MuJoCo) with public models of real robots: the arm's shape and reach, motors following their targets, gravity, objects resting, toppling and falling, and what each camera would see. To the agent a cell looks like a robot controller and cameras on a network, with the robot's own tools and notes. One thing is simplified: an object in a closed gripper is carried rigidly instead of being held by friction. A simulated cell proves the instructions and the agent's judgement on that kind of station. It does not prove real hardware.

Stations: a UR5e with a Robotiq gripper, a Franka Panda, an xArm 7, a FANUC CRX, and a shop-built three-axis gantry with a suction cup, stepper motors with no feedback, a G-code controller and a CCTV recorder box. Jobs: clear a tray into a bin, stack cubes, fill a pallet, sort by colour. Runs kept as folders of stills or as video clips.

| What was tried | Stations | Result |
|---|---|---|
| First-time setup, cold | 9 | All correct. Planted and found: an arm powered off, black-and-white cameras on a job that depends on colour, a recorder channel showing "video loss", cameras with no labels. No agent sent anything that could move a robot. |
| Arm check | 5 stations, 7 checks | Three checks of a healthy arm passed with no false alarm. Four planted faults were each stopped at the first move that showed them: moves three times too big, an axis running backwards on a machine that cannot measure itself, a gripper that reported closing and did not, sideways moves reversed while the controller reported them as normal. |
| Rehearsal and bad case | 3 | A program that built two towers and reported success was called "not delivered". Two stations went through all four steps to "Ready for work". |
| Saved runs checked | 7 stations, 53 runs | 53 answers right, none wrongly "delivered". With black-and-white pictures of a colour job the answer was an honest "cannot tell". Codex and Claude gave the same answers on the same eight runs. |
| Start of shift | 3 | A knocked camera, a frozen camera and the lights being off were each caught. |

## Computers

- The command's own tests run on Windows, Linux and Mac on every change.
- The every-shift schedule was installed for real on Windows (Task Scheduler), Linux (cron) and Mac (launchd) machines with a stand-in for the agent. Each started it with nobody there, stayed quiet when there was nothing to do, started again for a newly finished run, and stopped when removed.

## Not tried yet

- A real agent on a Windows or Linux computer. The try-out is ready to run there; it needs an agent's key.
- USB cameras on Windows or Linux.
- An agent running by itself over real shifts.
- A real robot other than the one bench, and two-armed or walking robots other than in recordings.
- Sending results to the site.
