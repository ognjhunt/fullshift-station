# Start here

For an operator who has never used an AI agent. It takes about fifteen minutes before the agent is doing the work, and after that the agent is your guide: you ask it things in your own words.

## What you are setting up

You already have a robot that can attempt the job with its own software. The site needs to trust that each unit was really done. So a helper on your own computer looks at the work through your cameras after every attempt and keeps an honest count: delivered, not delivered, or cannot tell.

That helper is an **AI agent**: a program you talk to in plain words, in a window on your computer. Unlike a chat website, it can do things on that computer for you, such as take a picture from a camera, read a file or run a command, and it shows you each one before it does it.

This folder is the agent's instructions. You never have to read them. The agent does.

## What you need

- Your robot, able to attempt the job with its own software.
- Cameras that see the work area, plugged into the computer or on its network.
- A computer next to the robot: Mac, Windows or Linux.
- An account with the agent's maker. The agent runs on your own plan, and Fullshift never sees that account.

## 1. Install an agent (once)

These steps use Claude Code. [Codex](https://openai.com/codex) works the same way, and the folder has been tried with both.

**Open a terminal**, the window where you type commands:

- **Mac:** press Command and Space together, type `Terminal`, press Return.
- **Windows:** press the Windows key, type `PowerShell`, press Enter.
- **Linux:** press Ctrl, Alt and T together.

**Paste this one line and press Return.**

On a Mac or Linux:

```bash
curl -fsSL https://claude.ai/install.sh | bash
```

On Windows:

```powershell
irm https://claude.ai/install.ps1 | iex
```

These come from the maker's own [setup page](https://code.claude.com/docs/en/setup). If that page shows a different line, use the page's.

When it finishes, close the terminal and open it again.

## 2. Start it in a folder of its own

On a Mac or Linux:

```bash
mkdir -p ~/fullshift && cd ~/fullshift && claude
```

On Windows:

```powershell
mkdir $HOME\fullshift -Force; cd $HOME\fullshift; claude
```

The first time, it asks you to sign in. Follow what it says: it opens a web page, you sign in there, and you come back to the terminal.

On a Mac, keep to this folder and do not move it to Desktop, Documents or Downloads. The Mac guards those three, and that stops the agent from starting by itself later.

## 3. Say one sentence

Paste this and press Return:

```text
Get the Fullshift Station folder from https://github.com/ognjhunt/fullshift-station, read its AGENTS.md, and walk me through setting up my station. I'm new to this.
```

That is all you have to know. From here the agent tells you what it found and what it needs from you.

## What to expect next

- **It asks before it acts.** It shows each command and waits for your yes. Fetching the folder, looking through your cameras and saving files are what you should see.
- **It asks what only you know:** which job you are doing, where your robot's own software is, where your work area ends. Answer in your own words. If you have the job's description from the Fullshift website, paste it.
- **A Mac asks about the camera.** The first time the agent takes a picture, a box asks whether Terminal may use the camera. Allow it.
- **It tells you when something is missing**, such as a cable, a camera that sees nothing, or a program it needs, and who can fix it.

## Your robot stays still unless you say so

The agent looks and records. On the first day it asks to move the robot twice: a few small moves to check that the arm goes where it is told, and one real attempt at the job as a rehearsal. Both happen only after you have said yes in the chat, while you stand at the robot with your stop in reach.

If it ever asks to move the robot at any other time, say no.

## The first day

The agent leads you through four steps and says what it needs at each one.

1. **Set up.** It finds your cameras and your robot's software and takes a picture from each camera. You plug things in and answer its questions.
2. **Arm check.** You stand at the robot. It asks for a few small moves and compares them with the pictures.
3. **Rehearsal.** Your robot's software makes one real attempt. The agent checks it from the pictures.
4. **A bad case.** One attempt that is wrong on purpose, such as a part left behind, to show that a miss gets caught.

When all four have passed, the page says **Ready for work**. To see the page, say "Open the station page."

## After the first day

Say "Set this up to run by itself every shift." It asks when you work and schedules itself. From then on it looks at the station when each shift starts and checks every attempt without being asked.

When you want to talk to it again, open a terminal and type:

```bash
cd ~/fullshift/fullshift-station && claude
```

On Windows:

```powershell
cd $HOME\fullshift\fullshift-station; claude
```

If your agent put the folder somewhere else, it told you where; go there instead. Then say what you want, such as "Set up my station." The [README](README.md) lists the things operators say most: how many it did today, the shift line for your report on the Fullshift website, the station file for your station page, a pack of the results.

## Good to know

- **You can always ask.** "What do you need from me?" "What went wrong?" "Say that more simply." It answers in the language you write in.
- **You have the final word.** If you looked yourself and disagree with an answer, say so. Your decision is recorded beside the agent's, and the agent's stays.
- **It will not improve the count for you.** It does not call an attempt delivered without a picture that shows it, and it leaves nothing out of what goes to the site. That is what makes the count worth something to the site.
- **Fullshift gets nothing until you send it.** Pictures and answers stay in the folder on your computer. The agent's maker does process the pictures the agent looks at, as with anything you show an agent. That is between you and them, under your plan.
- **If it seems not to know what Fullshift Station is,** say "Read AGENTS.md in this folder."
- **To stop,** close the window. Nothing keeps running unless you asked it to run by itself, and it tells you how to turn that off.
