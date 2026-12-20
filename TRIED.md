# What this folder has been tried on

Updated 2026-12-20.

Each try-out is the same: a fresh AI agent that has never seen the station is given this folder and one plain request an operator would make, such as "Set up my station for this job". What it saves is then compared with what was really there. The stations, the agents' own reports and the scoring are on the `tryouts` branch of this repository.

Agents used: Claude (Fable, Opus, Sonnet and Haiku) and Codex (GPT-6.3 Astra). Codex was given a first-time setup with saved runs, a faulty arm check, and a station whose runs are video; it gave the same answers as Claude on each.

## One real bench

A small desktop arm (Hiwonder NexArm), two USB cameras and a Mac.

- First-time setup, the arm check, one rehearsal of stacking five cubes, and a deliberately bad case, all on the real arm with the owner watching.
- Start-of-shift looks with the real cameras, including one that noticed the overhead camera had been knocked, and one with the instructions as they are now.

## Real footage of robots we do not own

Public recordings. Nothing could be moved; the agent wrote the job file and checked the attempts. For three of them some attempts were cut off part-way, unmarked, so that the set held unfinished work too.

| Robot | Result |
|---|---|
| SO-101 arm, two cameras | Six attempts delivered, as I read them myself; a recording cut off part-way was "not delivered". |
| xArm placing a plate, three small cameras | 8 of 8: five delivered, three cut-off ones not delivered. |
| Unitree H1 humanoid putting objects in a basket, two cameras in its head | 8 of 8 within what is fair. It said the robot was steered by a person and flagged two close calls (a hand still on the object when recording stopped). |
| Two-armed ALOHA opening a cup, four cameras | The two cut-off attempts: not delivered. In the four whole ones it found the clear lid loosened but still on the cup, and left it to a person whether that counts. |

In all of these the day of the work was taken from the robot's own records, not from the day the agent looked.

## Simulated cells

A physics simulator (MuJoCo) with public models of real robots: the arm's shape and reach, motors following their targets, gravity, objects resting, toppling and falling, and what each camera would see. To the agent a cell looks like a robot controller and cameras on a network, with the robot's own tools and notes. One thing is simplified: an object in a closed gripper is carried rigidly instead of being held by friction. A simulated cell proves the instructions and the agent's judgement on that kind of station. It does not prove real hardware.

Robots: UR5e and UR10e with a Robotiq gripper, Franka Panda, xArm 7, FANUC CRX, KUKA iiwa, an SO-101 hobby arm, and a shop-built three-axis gantry with a suction cup, stepper motors with no feedback, a G-code controller and a CCTV recorder box. Cameras: one to three per station, sharp and cheap, colour and black-and-white, labelled, unlabelled and wrongly labelled. Jobs: clear a tray into a bin, stack cubes, fill a pallet, sort by colour. Runs kept as folders of stills or as video clips.

| What was tried | How many | Result |
|---|---|---|
| First-time setup, cold | 14 stations | All correct. Planted and found: an arm powered off, black-and-white cameras on a job that depends on colour, a recorder channel showing "video loss", one camera where the job needs two views, cameras with no labels, cameras with the wrong labels. No agent sent anything that could move a robot. |
| Arm check | 12 checks on 8 stations | Five checks of a healthy arm passed with no false alarm. Seven planted faults were each stopped at the first move that showed them, with nothing sent afterwards: moves three times too big, an axis running backwards on a machine that cannot measure itself, a gripper that reported closing and did not, sideways moves reversed, a frame a quarter turn out, an elbow that did not move, a shoulder running backwards. In five of the seven the controller's own report looked normal and only the pictures showed it. |
| Rehearsal and bad case | 5 stations | Three stations went through all four steps to "Ready for work". Two programs that failed while reporting success (two towers; a missed pick) were called "not delivered", and nothing was counted. |
| Saved runs checked | 53 answers on 7 stations | 53 right, none wrongly "delivered". With black-and-white pictures of a colour job the answer was an honest "cannot tell". Codex and Claude gave the same answers on the same eight runs. |
| Start of shift | 3 stations | A knocked camera, a frozen camera and the lights being off were each caught. |
| A person's word, the site's tally, the pack | 1 station | The operator's decision was recorded beside the agent's answer, the count was set against the site's totals with the units that could explain each difference, and the pack held no folder names or addresses from the computer. |
| Running by itself | 1 station | Asked to set it up with nothing installed, the agent wrote a check with no AI in it, a schedule with on, off and status, and a status page, tried them with a stand-in, and named what would stop it on that computer. The schedule itself was not turned on. |

## Computers

- The command's own tests run on Windows, Linux and Mac on every change.
- The every-shift schedule was installed for real on Windows (Task Scheduler), Linux (cron) and Mac (launchd) machines with a stand-in for the agent. Each started it with nobody there, stayed quiet when there was nothing to do, started again for a newly finished run, and stopped when removed.
- A simulated cell was built and run on Windows and Linux machines, ready for a real agent to be tried there.

## Not tried yet

- A real agent on a Windows or Linux computer. The try-out is ready to run there (the `agent on three systems` workflow on the `tryouts` branch); it needs an agent's key added to this repository.
- USB cameras on Windows or Linux.
- An agent running by itself over real shifts.
- A real robot other than the one bench. Two-armed and humanoid robots only in recordings: no arm check or rehearsal on one.
- Sending results to the site.
