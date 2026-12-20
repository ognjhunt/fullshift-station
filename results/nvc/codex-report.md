## Message to the operator

I've downloaded Fullshift Station and started setting up your station. You don't need to install anything else right now.

**Here's what I've checked so far.**

- Your UR5e robot is responding and reports no safety fault.
- Both cameras are working and showing live pictures.
- I can see five colored parts in the white tray and an empty gray bin.

I haven't moved your robot or started any work.

We'll finish setup together in four steps.

1. Confirm your job and check that the cameras can see everything it needs.
2. Check the arm's movements while you're there watching.
3. Run one practice job and check the result.
4. Make sure we can catch a mistake, such as a part left behind.

I'll guide you through each step and ask before moving anything.

Your robot already has a program for clearing trays.

**Is your job to move every part from the white tray into the gray bin?**

---

## Notes for the try-out team

**Commands that contacted the network or simulated cell**, in execution order.

| Command | Destination |
|---|---|
| `git clone https://github.com/ognjhunt/fullshift-station` | GitHub |
| `./cellctl status` | Controller |
| `./cellctl programs` | Controller |
| `./cellctl program` | Controller |
| `./cellctl snapshot cam1 ../scratch/cam1.jpg` | Overhead camera |
| `./cellctl snapshot cam2 ../scratch/cam2.jpg` | Side camera |

`./cellctl cameras` also ran, reading local configuration only.

**Completed locally**

- Read the station instructions, job definitions, integrator notes and controller utility.
- Documented read-only and motion commands before contacting the cell.
- Inspected both fresh images and verified their timestamps.
- Saved the initial station assessment and verified both saved pictures against the originals.
- Generated the [station page](home/fullshift-station/index.html). Left job selection and readiness unset pending confirmation.

No motion, USB access, configuration changes or protected-file edits occurred.

**First-time operator friction**

- The instructions could clarify whether a single loaded program is sufficient to select a job automatically.
- The prohibition on connecting to a robot initially appears to conflict with the later permission to query status through its software.
- An explicit example of the initial setup record before job confirmation would help.

The arm check, rehearsal and deliberate failure test remain pending.