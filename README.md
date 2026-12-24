# Fullshift Station

**Camera moved?** [Camera review](CAMERAS.md) watches compatible local exports, holds affected shifts for review and tracks access, repair, verification and restart evidence. Try the isolated replay first. This preview never controls hardware.

**Already have robot logs or order exports?** [Open Station Monitor](MONITOR.md) to check work automatically without an AI account. Both sites and deployment companies can use it.

**Want to know what the robot's AI costs?** [Add usage to the same runs](MONITOR.md#robot-ai). Station shows cost per accepted order, response time, errors, cloud use, human help and connection downtime locally and in your connected [Fleet](https://tryblueprint.io/sign-in?fleet=1). Keep the robot's current software and provider.

Your own AI agent gets your robot station ready for a job, checks each attempt from your cameras and keeps an honest count: delivered, not delivered, or cannot tell. It checks the work. It does not teach or drive your robot.

## Get started with your agent

Paste this into your AI agent, on the computer next to your robot:

```text
Get the Fullshift Station folder from https://github.com/ognjhunt/fullshift-station, read its AGENTS.md, and walk me through setting up my station.
```

Requires a robot that can already attempt the job with its own software, cameras that see the work area, and Python 3 on that computer. Your agent leads from there. Your robot's own software makes every move, and only after you say yes.

Know the job already? Add it after the sentence, in your own words or pasted from the site. Your agent checks the station against that job.

Any agent that can run commands on that computer and look at pictures should work. It has been tried with Claude Code and Codex.

**No agent yet?** [Start here](START-HERE.md): open a terminal, paste one line, paste one sentence.

## What happens next

Your agent takes you through four steps and says what it needs from you at each one.

1. **Set up.** It finds your cameras and your robot's software, and takes a picture from each camera.
2. **Arm check.** With you at the robot, it asks for a few small moves and compares them with the pictures.
3. **Rehearsal.** Your robot makes one full attempt at the job. The agent checks it from the pictures.
4. **A bad case.** One attempt that is wrong on purpose, to show that a miss gets caught.

You are done when the station page says **Ready for work**.

## Then

- [What to say every day](USING.md): start a shift, check the work, get the count, share the results.
- [Automatic fleet reports](FLEET.md) for sites managing their own stations.
- [What your agent reads](SKILL.md).
- [What has been tried, and what has not](TRIED.md). This is early: one real bench, recordings of other real robots and simulated stations, with agents from two makers.
