# Fullshift Station

A small folder that your own AI agent uses, on the computer next to your robot, to get your station ready for a job and to give an honest answer on each attempt: delivered, not delivered, or cannot tell. It checks the work. It does not teach or drive your robot.

**Never used an AI agent?** Follow [START-HERE.md](START-HERE.md) first. It takes you from nothing to a working station in plain steps.

**Already have an agent on the computer next to your robot?** Say this to it, and it leads from there:

> Get the Fullshift Station folder from https://github.com/ognjhunt/fullshift-station, read its AGENTS.md, and walk me through setting up my station.

## What you need

- **A robot that can already attempt the job** with its own software. Your robot's software does the work; Fullshift checks the result.
- **Cameras that see the work area.** Most jobs need two views, such as one from above and one from the side.
- **A computer next to the robot** (Mac, Windows or Linux) with Python 3. If your robot's software saves its runs as video, your agent also needs a tool that cuts pictures out of video, such as ffmpeg.
- **An AI agent on that computer** that can run commands and look at pictures, such as [Claude Code](https://claude.com/claude-code) or [Codex](https://openai.com/codex). The agent does the looking and the judging, so you do need one, and it runs on your own plan with its maker.

No agent yet? Install one of those and sign in. That is the only thing to install.

## The first day

The agent can lead you through these, or you can say each one yourself, in order. It tells you what it found and what it needs from you.

1. **"Get the Fullshift Station folder from https://github.com/ognjhunt/fullshift-station and read its AGENTS.md."**
2. **"Set up my station for the stack-all-cubes job."** It finds your cameras and your robot, takes a picture from each camera, and tells you what is missing. Expect to plug things in, to allow camera access once if your computer asks, and to say where your work area ends.
3. **"Check that my arm goes where it's told."** With you watching, it asks your robot's own software for a few small moves and compares them with the pictures. It asks before anything moves.
4. **"Rehearse the job once."** Your robot's software makes one real attempt. The agent checks it, then checks one deliberately bad case to show that a miss gets caught.

When all of that has passed, the page says **Ready**.

## Every day

- **Once, at the end of the first day:** "Set this up to run by itself every shift." Your agent asks when you work, then schedules itself with whatever your computer offers, and tells you how to stop it. After that the next two happen without you.
- **Start of the shift:** "Set up my station." This is the short version: what is attached, one fresh picture per camera, and whether anything has moved.
- **As work gets done:** "Check every finished attempt that has no answer yet."
- **Any time:** "How many did it do today?"
- **For your shift report on the Fullshift website:** "Give me the shift line for today." or, for one shift of several, "for last night's shift, 10 pm to 6 am". You paste its two lines into the report box. It shows how many units the pictures themselves showed, apart from any you decided yourself.
- **Once, for your station page on the Fullshift website:** "Give me the station file for the Fullshift website." You import it there. It holds the makes and models of your robot, cameras and computer, and nothing else.
- **For the site:** "Pack up the results for the site." That makes one file with the page, the count and every answer with its pictures.
- **You have the final word:** "I looked myself: that one is delivered." or "Not delivered, there were six cubes."

## Seeing the results

Open `index.html` in this folder. Every answer sits beside the pictures it rests on. Rehearsals and tests are shown and labelled, and only real work is counted. The page shows the newest day's answers and the count of every day; an earlier day opens from its row in the count, so the page stays quick after months of work.

## A different job, robot or computer

- **Another job:** copy a file in `jobs/` and rewrite it in plain words. No code changes.
- **Another robot or computer:** during setup your agent works out what is attached and writes it into `station.md`. Everything else stays the same.

## If something gets in the way

- **The agent cannot use the cameras.** Your computer gives camera access app by app. Allow it for the app your agent runs in, or run your agent from an app that already has it.
- **The agent says the cameras are missing, but they are plugged in.** Some agents run in a sandbox that hides devices. Let it run that one step outside the sandbox.
- **The page says "not ready".** It also says the one next step, and who does it.
- **A camera got knocked.** The next setup notices and asks whether to accept the new view or put the camera back.
- **It is meant to run by itself and nothing happens.** The computer has to be awake and signed in when a shift starts. On a Mac, keep this folder out of Desktop, Documents and Downloads: the Mac asks for permission to read those, and with nobody there to answer, a scheduled start stops.
- **Getting a newer version of this folder.** Ask your agent to update the folder where it is (`git pull`). Your station's notes, answers and pictures stay. Do not replace the folder with a fresh copy: the answers live in it.

## What it does not do yet

- Teach or drive your robot.
- Send the results to the site for you.

## Status

Early. Tried on one real bench (a small desktop arm, two USB cameras and a Mac), on public recordings of other real robots, and on simulated cells with other arms, cameras, jobs and things gone wrong, with agents from two makers. `TRIED.md` says what has been tried, what came of it, and what has not been tried yet.

`SKILL.md` is what the agent reads. `python3 -m unittest test_fullshift` checks the one command.
