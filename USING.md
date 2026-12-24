# What to say every day

Everything here is something you say to your agent, in your own words.

## Start your agent again

Open a terminal and paste the line for your agent and your computer.

**Claude Code** on a Mac or Linux:

```bash
cd ~/fullshift/fullshift-station && ~/.local/bin/claude
```

**Claude Code** on Windows:

```powershell
cd $HOME\fullshift\fullshift-station; & $HOME\.local\bin\claude.exe
```

**Codex** on a Mac or Linux:

```bash
cd ~/fullshift/fullshift-station && ~/.local/bin/codex
```

**Codex** on Windows:

```powershell
cd $HOME\fullshift\fullshift-station; codex
```

If your agent put the folder somewhere else, it told you where. Go there instead.

## Every shift

| When | Say |
|---|---|
| The shift starts | "What is next at my station?" |
| Any time | "How is it going?" or "How many did it do today?" |
| Something is wrong | "The feeder is jammed." Say it the way you see it. |
| You are on it | "I have it." Then, when it is done: "I fixed it, I put the camera back." |
| You looked yourself | "I looked myself: that one is delivered." |
| You helped the robot | "I stepped in." |
| Something was changed | "We put on a new gripper." |
| The shift ends | "Read me the shift sheet." |

**Somebody hurt, smoke or fire?** Press the red button and call the emergency number first. Then tell your agent.

- **The start-of-shift setup is the short one:** what is attached, one fresh picture per camera, and whether anything has moved.
- **Your agent can only check an attempt it has pictures of,** from before it and after it. Either your robot's software saves pictures or video of each attempt, or your agent is running and takes them.
- **It will not call an attempt delivered without a picture that shows it.** That is what makes the count worth something to the site, the business whose job it is.
- **You have the final word on an answer you looked at yourself.** Your decision is recorded beside the agent's, and the agent's stays.

## See the results

Say "Open the station page." Every answer sits beside the pictures it rests on. Rehearsals and tests are shown and labelled. Only paid work is counted.

## Share the results

Say "Pack up the results for the site." That makes one file with the page, the count and every answer with its pictures. You send the complete file yourself. Automatic fleet reporting never sends this file.

If Fullshift's website asks you for a shift report or a station file, say "Give me the shift line for today." or "Give me the station file." The shift line is two lines of counts. The station file lists the makes and models of your robot, cameras and computer.

## Run by itself

Say "Keep the watch by yourself, also after a restart." It says what it will change on your computer, does it when you say yes, and tells you how to stop it. The computer has to stay awake and signed in.

Say "Who gets called when something goes wrong?" to set up the people, and "Send everybody a test alert" once a month. [The watch](WATCH.md) has the rest.

## A different job, robot or computer

- **Another job:** tell your agent what the job is. It writes the job down in plain words and reads it back to you. A new job needs its own rehearsal and bad case.
- **Another robot or computer:** say "Set up my station." It works out what is attached and writes it down.

## If something gets in the way

- **The page says "not ready".** It also says the one next step, and who does it.
- **Python is missing.** Python is a free program this folder needs. Your agent says so and helps you get it.
- **Your robot saves its runs as video.** Your agent also needs a free program that cuts pictures out of video. It says so if that is missing.
- **The agent cannot use the cameras.** Your computer gives camera access app by app. Allow it for the app your agent runs in.
- **The agent says the cameras are missing, but they are plugged in.** Some agents keep themselves away from devices unless you allow it. If yours says so, allow it for the pictures only.
- **A camera got knocked.** The watch notices within minutes, holds the work made since, and tells somebody. Put the camera back, or show it the new view and approve it.
- **You do not know what is wrong.** Say "Check everything." It looks at the disk, the cameras, the robot, the people and itself, and says what to do.
- **It is meant to run by itself and nothing happens.** The computer has to be awake and signed in when a shift starts.
- **You want a newer version of this folder.** Ask your agent to update the folder where it is. Your station's notes, answers and pictures stay. Do not replace the folder with a fresh copy: the answers live in it.

## What it costs

The folder is free. Each check is a look by your agent and uses your own plan with its maker. That suits a job with tens of units a shift. For hundreds of units a shift, checking every one this way may use more than the job pays. Nobody has measured it at that size yet.

## What it does not do

- Teach or drive your robot.
- Send results by default.

## Automatic fleet reporting

For a site running its own robots, ask “Show me a preview of last night's shift for our fleet.” Follow [Connect to Fullshift](FLEET.md) to pair once and report current and completed shifts automatically. This is separate from sending a pack or sharing a job report on the website.
