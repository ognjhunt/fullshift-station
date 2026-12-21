# Start here: no agent yet

An AI agent is a program you talk to in plain words, in a window on your computer. Unlike a chat website, it can do things on that computer for you, such as take a picture from a camera, read a file or run a command. You install one once. It should take about fifteen minutes.

Requires a Mac, Windows or Linux computer next to your robot, and a paid plan with the agent's maker: Claude Pro or higher for Claude Code, ChatGPT Plus or higher for Codex. The agent runs on your own plan, and Fullshift never sees that account.

## 1. Open a terminal

The terminal is the window where you type commands.

- **Mac:** press Command and Space together, type `Terminal`, press Return.
- **Windows:** press the Windows key, type `PowerShell`, press Enter.
- **Linux:** press Ctrl, Alt and T together.

## 2. Install one agent

Pick one. This folder has been tried with both. Paste its line and press Return. It shows no progress while it downloads, so leave the window open and wait.

**Claude Code**, on a Mac or Linux:

```bash
curl -fsSL https://claude.ai/install.sh | bash
```

Claude Code, on Windows:

```powershell
irm https://claude.ai/install.ps1 | iex
```

**Codex**, on a Mac or Linux:

```bash
curl -fsSL https://chatgpt.com/codex/install.sh | sh
```

Codex, on Windows:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://chatgpt.com/codex/install.ps1 | iex"
```

These lines come from the makers' own pages for [Claude Code](https://code.claude.com/docs/en/setup) and [Codex](https://github.com/openai/codex). If a page shows a different line, use the page's.

When it finishes, close the terminal and open it again.

## 3. Start it in a folder of its own

On a Mac or Linux:

```bash
mkdir -p ~/fullshift && cd ~/fullshift && claude
```

On Windows:

```powershell
mkdir $HOME\fullshift -Force; cd $HOME\fullshift; claude
```

With Codex, type `codex` where these say `claude`.

The first time, it asks you to sign in: it opens a web page, you sign in there, and you come back to the terminal. If it asks whether it may work in this folder, say yes. It is your own new folder.

## 4. Paste one sentence

```text
Get the Fullshift Station folder from https://github.com/ognjhunt/fullshift-station, read its AGENTS.md, and walk me through setting up my station. I'm new to this.
```

That is all you have to know. From here the agent tells you what it found and what it needs from you, one thing at a time. The [front page](README.md) shows the four steps it takes you through.

## What to expect

- **Your robot stays still unless you say so.** On the first day the agent asks to move it twice: a few small moves to check the arm, and one real attempt as a rehearsal. Both happen only after you say yes in the chat, while you stand at the robot with your stop in reach. If it asks to move the robot at any other time, say no.
- **It shows you what it does.** Depending on the agent and how you set it, it asks before each command or only before some. Fetching the folder, looking through your cameras and saving files are what you should see.
- **It asks what only you know:** which job you are doing, where your robot's own software is, where your work area ends. Answer in your own words.
- **It tells you when something is missing,** such as a cable, a camera that sees nothing, or Python, the one program this folder needs. It says what to do and who can fix it.
- **A Mac asks about the camera.** The first time the agent takes a picture, a box asks whether Terminal may use the camera. Allow it.
- **The pictures it looks at go to the agent's maker,** as with anything you show an agent. Fullshift gets nothing until you send it.

## Coming back later

Open a terminal and type:

```bash
cd ~/fullshift/fullshift-station && claude
```

On Windows:

```powershell
cd $HOME\fullshift\fullshift-station; claude
```

If your agent put the folder somewhere else, it told you where. Go there instead. Then say what you want. [What to say every day](USING.md) lists what operators say most.

On a Mac, keep the folder out of Desktop, Documents and Downloads. The Mac guards those three, and that stops the agent from starting by itself later.

If the agent ever seems not to know what Fullshift Station is, say "Read AGENTS.md in this folder." To stop, close the window.
