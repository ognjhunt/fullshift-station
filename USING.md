# What to say every day

Everything here is something you say to your agent, in your own words. Start it in the folder first:

```bash
cd ~/fullshift/fullshift-station && claude
```

With Codex, type `codex` where this says `claude`. On Windows, type `cd $HOME\fullshift\fullshift-station; claude`.

## Every shift

| When | Say |
|---|---|
| The shift starts | "Set up my station." |
| Work gets done | "Check every finished attempt that has no answer yet." |
| Any time | "How many did it do today?" |
| You looked yourself | "I looked myself: that one is delivered." |

- **The start-of-shift setup is the short one:** what is attached, one fresh picture per camera, and whether anything has moved.
- **Your agent can only check an attempt it has pictures of,** from before it and after it. Either your robot's software saves pictures or video of each attempt, or your agent is running and takes them.
- **You have the final word.** Your decision is recorded beside the agent's answer, and the agent's stays.
- **It will not improve the count for you.** It does not call an attempt delivered without a picture that shows it.

## See the results

Say "Open the station page." Every answer sits beside the pictures it rests on. Rehearsals and tests are shown and labelled, and only real work is counted.

## Share the results

Say "Pack up the results for the site." That makes one file with the page, the count and every answer with its pictures. You send it yourself. Nothing is sent for you, and nothing is left out of it.

If Fullshift's website asks you for a shift report or a station file, say "Give me the shift line for today." or "Give me the station file."

## Run by itself

Say "Set this up to run by itself every shift." It asks when you work, sets up a schedule on your computer, and tells you how to stop it.

This part is new. The schedule has been tried on Windows, Linux and Mac test machines. It has not yet run over real shifts with a real agent. Until you have seen it work for a few shifts, say the two "Every shift" lines yourself.

## A different job, robot or computer

- **Another job:** tell your agent what the job is. It writes the job down in plain words and reads it back to you. A new job needs its own rehearsal and bad case.
- **Another robot or computer:** say "Set up my station." It works out what is attached and writes it down.

## If something gets in the way

- **The page says "not ready".** It also says the one next step, and who does it.
- **Python is missing.** The folder's one command needs Python 3. Your agent says so and helps you get it.
- **Your robot saves its runs as video.** Your agent also needs a tool that cuts pictures out of video, such as ffmpeg. It says so if it is missing.
- **The agent cannot use the cameras.** Your computer gives camera access app by app. Allow it for the app your agent runs in.
- **The agent says the cameras are missing, but they are plugged in.** Some agents run in a sandbox that hides devices. Let it run that one step outside the sandbox.
- **A camera got knocked.** The next setup notices and asks whether to accept the new view or put the camera back.
- **It is meant to run by itself and nothing happens.** The computer has to be awake and signed in when a shift starts. On a Mac, keep the folder out of Desktop, Documents and Downloads.
- **You want a newer version of this folder.** Ask your agent to update the folder where it is. Your station's notes, answers and pictures stay. Do not replace the folder with a fresh copy: the answers live in it.

## What it costs

The folder is free. Each check is a look by your agent, on your own plan with its maker, so it costs a little each time. That suits a job with tens of units a shift. For hundreds of units a shift, checking every one this way may cost more than the job pays. Nobody has measured it at that size yet.

## What it does not do

- Teach or drive your robot.
- Send the results to the site for you.
