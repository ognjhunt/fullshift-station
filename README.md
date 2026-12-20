# Fullshift Station

A folder you hand to your own agent (Codex, Claude Code or another one) on the computer next to your robot. The agent reads the job in plain words, looks at what the cameras show, and gives an honest answer: delivered, not delivered, or cannot tell.

**Use it.** Open your agent in this folder, or tell it "use the Fullshift Station folder at" followed by this folder's path. Then ask in plain words:

- "Set up my station for the stack-all-cubes job."
- "Check that my arm goes where it's told." (It asks before anything moves.)
- "Rehearse the job once."
- "Check my latest run against the stack-all-cubes job."
- "I looked myself: that one is delivered." or "Not delivered, there were six cubes."
- "How many did it do today?"
- "Pack up the results for the site."

**See results.** Open `index.html`. Every answer sits beside the pictures it rests on.

**Add a job.** Copy a file in `jobs/` and rewrite it in plain words. No code changes.

**Another computer or robot.** Ask your agent to rewrite `station.md` for it. Everything else stays the same; it needs only Python 3.

**What it cannot do.** Nothing in this folder can move, power or connect to a robot. Your agent asks your own robot software for a few small moves only during the arm check, and only after you say it may. Answers and their pictures are saved in `records/`, and `./fullshift pack` puts them in one file to hand to the site.

`SKILL.md` is what the agent reads. `python3 -m unittest test_fullshift` checks the one command.

**Status.** Early. Tried on one Mac with one robot arm and two USB cameras. Not yet run on Windows or Linux.
