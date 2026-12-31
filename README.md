# Fullshift Station

You own the robot. Fullshift helps keep it productive. Station runs beside the robot and records what happened on each shift. Start with [your assigned job](next/README.md) if Fullshift manages this installation. Contributors should read the [Fullshift pillars](AGENTS.md).

## Standalone Station

It runs on the computer next to your robot, with **any robot, any robot software, any AI agent and any set of cameras**, also with none. It never moves, stops or starts the robot.

- **Set up in a day.** It names the one next thing to do, from preparation to the first verified result.
- **[Keeps watch](WATCH.md).** Every shift it checks that everything is still in place, notices when something goes wrong, and calls the person who can do something about it.
- **Says when it is over.** "It is fixed" counts only once new pictures, the controller or a good unit show it. Work made in doubt is held, not lost.
- **Checks the work.** Each unit is delivered, not delivered, or cannot tell, with the pictures beside it.
- **Reports by itself.** Counts, times and trouble go to your [Fleet](FLEET.md) page when you say so. Pictures, names and order numbers never do.

## Already have an assigned job?

Open **Station** from your job or use the install button on your technician visit page. The [managed trial](next/README.md) gets the job and equipment from the assignment. It has its own photo sharing and review rules. See [Production records](next/RECORDS.md) for scheduled hours, independent results, costs and version comparisons in the managed trial. The instructions below are for a standalone station.

## Get started with your agent

Paste this into your AI agent, on the computer next to your robot:

```text
Get the Fullshift Station folder from https://github.com/ognjhunt/fullshift-station, read its AGENTS.md, and walk me through setting up my station.
```

Requires a robot that can already attempt the job with its own software, and Python 3 on that computer. Cameras make most jobs easier to prove, and your agent tells you which ones this job wants. It leads from there. Your robot's own software makes every move, and only after you say yes.

Know the job already? Add it after the sentence, in your own words or pasted from the site. Your agent checks the station against that job.

Any agent that can run commands on that computer and look at pictures should work. It has been tried with Claude Code and Codex.

**No agent yet?** [Start here](START-HERE.md): open a terminal, paste one line, paste one sentence.

## What happens next

Your agent takes you through three steps and says what it needs from you at each one.

1. **Set up.** It finds your cameras and your robot's software, takes a picture from each camera, and asks who to call when something goes wrong.
2. **Arm check.** With you at the robot, it asks for a few small moves and compares them with the pictures.
3. **Rehearsal.** Your robot makes one full attempt at the job. The agent checks it from the pictures.

You are done when the station page says **Ready for work**.

## Then

- [What to say every day](USING.md): start a shift, check the work, get the count, share the results.
- [The watch](WATCH.md): what it notices, who it calls, any robot, any cameras.
- [Station without a terminal](MONITOR.md): the desktop app, for a site or a deployment company that already has robot logs or order lists.
- [Automatic fleet reports](FLEET.md), and [what the robot's AI costs](MONITOR.md#robot-ai).
- [Camera review](CAMERAS.md), a stricter way for integrators who export measured camera poses.
- [What your agent reads](SKILL.md).
- [What has been tried, and what has not](TRIED.md). This is early: one real bench, recordings of other real robots and simulated stations, with agents from two makers.
- [Managed Station](next/README.md) pairs with V2 for an assigned job.

## Unpaid setup test for managed Fullshift V2 jobs

For a new site installation, the technician completes the installation report and the office opens setup. Pair the installed Station, finish the assigned calibration checks and supply the setup photos. The office must have permission and a working scoring service for those views.

Station shows the target from the order. Select **Start unpaid test** once, from Station or the job page. This starts an observation window. On a qualified installation the operator can select **Start robot run** in the watching window. [Station control](next/README.md#station-control) selects an approved controller routine. Other installations use their existing machine controls. Leave Station open through the final upload. Fullshift checks the complete window, setup identity, monitoring coverage and scored attempts. An incomplete or failed test leaves billing on hold. Fix the issue and start a new test.

Only the paired office can confirm the pass. It starts the paid term at that point and leaves normal shifts off until requested. This process does not change private bench jobs or previously active contracts.
