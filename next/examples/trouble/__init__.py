"""What happens when something goes wrong? Puts one trouble after another into the real program on a simulated robot.

    python -B -m examples.trouble --list                     what there is
    python -B -m examples.trouble                            all of them
    python -B -m examples.trouble guard-holding part-moved   only these
    python -B -m examples.trouble --group cameras            one group
    options: --quick (without the ordinary try afterwards)   --json FILE   --seed 3   --window (what the program printed)

It needs i2rt==1.4.11, mujoco, pillow and pyserial, and no graphics card. Each situation runs in a process of its own
and takes 25 to 45 seconds, or 10 to 20 with --quick: the arms move at their real speed, and an ordinary try takes 10.
It is a test tool and no part of the product. `rig.py` says what is real in it, what stands in and what is only guessed.

HOW TO ADD A SITUATION. Make one new file in this folder, such as `cameras.py`. Nothing else has to change: the file's name
is the group, and every function in it with `@trouble` is found by itself. Write down what should happen BEFORE you run it.

    from .bench import HOLD, trouble

    @trouble("camera-unplugged", "The plug of the camera above is pulled out while the arm moves.",
             when="moving", should=HOLD, within=2, person=["camera", "above"], office=["held"], after="back")
    def _(rig):
        rig.cameras["above"].there = False                        # this makes the trouble
        return lambda: setattr(rig.cameras["above"], "there", True)     # and this mends it

    when      before (Start is pressed), moving (towards the block), holding (the block is in the air), thinking (it holds the
              block and the AI takes 1.5 seconds more), back (after the job, on the way home), between (two tries)
    should    HOLD, REFUSE (does not start), HOME (ends the try and goes home), SAY (goes on and says so), ON (goes on, nothing
              is wrong) or NOT (no software could know). Give several if more than one is fine, the best one first
    within    seconds until something has stopped or somebody was told
    person    what the page has to say, ai what the AI has to hear, office what the Office has to receive: patterns, and each
              one has to be found. Only words that were not there before count
    after     the heaviest way on that is still fine: "nothing", "back" (the button), "by hand" or "restart"
    things    {"red block": dict(kind="block", colour="red", at=(0.33, -0.08), grams=900)} for another block or more things
    tenth     True: the program's own long waits (how long an AI may think, a whole try) and yours are a tenth
    hand      "right": the scripted AI works with the other hand. Lay the block where that one reaches it
    limit     seconds after which a try that still runs counts as hung (30)

What a function can do is in `rig.py`: the plain values of `rig.motor("left", 3)` and of `rig.cameras["above"]`, `rig.door`,
`rig.pulled`, `rig.power`, `rig.unplugged`, `rig.finger`, `rig.jam`, `rig.shift`, `rig.put("person", (0.3, -0.1, 0.1))`, `rig.far` (the
network, the AI's answers, the Office), `rig.folder` (the files), `rig.clock` and `rig.later(seconds, act)`. Make trouble where it
really comes from, and never by a call to Station's own `stop` or `hold`.

HOW TO READ A ROW. The verdict is a first guess by a rule (`bench.verdict`). Read what it did and what it said all the same.
`measured` holds the rest: when the arms stopped, how far the hands went, the hardest push in newtons, what the AI was told.
Two runs differ by some hundredths of a second: the program runs in real time, and only places and pictures have a seed. A run
on a computer that was too busy to keep time is repeated, up to twice, and says so if that did not help.
"""
