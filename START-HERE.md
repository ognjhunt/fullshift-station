# Start here: no agent yet

For ongoing shifts with compatible records, [Station Monitor](MONITOR.md) handles matching, sign-in startup, reporting and optional job submission.

An AI agent is a program you talk to in plain words, in a window on your computer. Unlike a chat website, it can do things on that computer for you, such as take a picture from a camera, read a file or run a command. You install one once. Any agent that can do those things should work with this folder. Two have been tried and have their lines below: Claude Code and Codex.

Requires a Mac, Windows or Linux computer next to your robot, and a paid plan with the agent's maker: [Claude Pro or higher](https://claude.com/pricing) for Claude Code, or [ChatGPT Plus or higher](https://chatgpt.com/pricing) for Codex. If you already pay for one of them, use that one. Fullshift never sees that account.

## 1. Open a terminal

The terminal is a window where you paste a line and press Return.

- **Mac:** press Command and Space together, type `Terminal`, press Return. To paste, press Command and V.
- **Windows:** press the Windows key, type `PowerShell`, press Enter. To paste, click the right mouse button.
- **Linux:** press Ctrl, Alt and T together. To paste, press Ctrl, Shift and V.

## 2. Paste one line

Copy the line for your agent and your computer, paste it into the terminal and press Return. It installs the agent, makes a folder called `fullshift` and starts the agent in it.

**Claude Code** on a Mac or Linux:

```bash
curl -fsSL https://claude.ai/install.sh | bash && mkdir -p ~/fullshift && cd ~/fullshift && ~/.local/bin/claude
```

**Claude Code** on Windows:

```powershell
irm https://claude.ai/install.ps1 | iex; mkdir $HOME\fullshift -Force | Out-Null; cd $HOME\fullshift; & $HOME\.local\bin\claude.exe
```

**Codex** on a Mac or Linux:

```bash
curl -fsSL https://chatgpt.com/codex/install.sh | sh && mkdir -p ~/fullshift && cd ~/fullshift && ~/.local/bin/codex
```

**Codex** on Windows:

```powershell
irm https://chatgpt.com/codex/install.ps1 | iex; mkdir $HOME\fullshift -Force | Out-Null; cd $HOME\fullshift; codex
```

It downloads for a minute or two and may show no progress. Then the agent opens and asks you to sign in: it opens a web page, you sign in there with your paid plan, and you come back to the terminal. If it asks whether it may work in this folder, choose yes. It is your own new folder.

The install part of each line is the maker's own, from the pages for [Claude Code](https://code.claude.com/docs/en/setup) and [Codex](https://github.com/openai/codex).

## 3. Paste one sentence

```text
Get the Fullshift Station folder from https://github.com/ognjhunt/fullshift-station, read its AGENTS.md, and walk me through setting up my station. I'm new to this.
```

That is all you have to know. From here the agent tells you what it found and what it needs from you, one thing at a time. The [front page](README.md) shows the four steps it takes you through.

## What to expect

- **Your robot's own software makes every move.** The agent only asks it to, and only after you say yes in the chat while you stand at the robot with its stop button or power switch in reach. On the first day that is a few small moves to check the arm, one full attempt as a rehearsal, and the bad case if it needs a run. If the agent asks to move the robot when you are not standing at it, say no.
- **It may ask before it runs a command.** Fetching the folder, taking pictures through your cameras and saving files are what to expect. Say yes to those.
- **It asks what only you know:** which job you are doing, where your robot's own software is, where your work area ends. Answer in your own words.
- **It tells you when something is missing,** such as a cable, a camera that shows nothing, or Python, a free program this folder needs. It says what to do.
- **A Mac may show two boxes.** One asks whether Terminal may use the camera: allow it. One offers to install "command line developer tools": press Install, wait until it finishes, then tell the agent to carry on.
- **The pictures it looks at go to the agent's maker,** as with anything you show an agent. Nothing goes to Fullshift unless you send it.

## Leaving it with something watching

Before you leave the robot to work, ask: **"Set up the watch and test that it can reach me."** Station then looks at the cameras and the robot all the time, calls you when something is wrong, and holds work it cannot trust. [What it does and who it calls](WATCH.md).

## Coming back later

[What to say every day](USING.md) has the line that starts your agent again, and what operators say most.

On a Mac, keep the `fullshift` folder where it is. Desktop, Documents and Downloads are guarded by the Mac, and that stops the agent from starting by itself later.

If the agent ever seems not to know what Fullshift Station is, say "Read AGENTS.md in this folder." To stop, close the window.
