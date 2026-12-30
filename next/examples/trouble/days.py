"""Whole days of ordinary work, to see what `station.health` notices, how early, and how often it cries wolf.

    python -B -m examples.trouble.days FOLDER ordinary            40 ordinary tries on 8 days, each day with its check
    python -B -m examples.trouble.days FOLDER shaky               30 more in a hall that trembles, from the same first days
    python -B -m examples.trouble.days FOLDER joint-stiffens ...  what goes wrong slowly, or at once, after those days
    python -B -m examples.trouble.days FOLDER --list | --table    what there is, and what came out

It is the simulated robot of `rig` with the whole real program, by the clock of `clock`: a busy computer makes it slower and
changes nothing. Each day the program is started anew and the guard is opened once. From try to try the part lies elsewhere, has
another size and weight, the light and its colour change, the joints are stiff in the morning, the motors get warm and the AI
takes longer or shorter. All of these changes are our guess of what is normal.

A trouble begins after the ordinary days and grows from try to try up to what the situation of the same name in `field` has.
"""

import json
import logging
import math
import os
import random
import shutil
import sys
import threading
from pathlib import Path

DAYS, TRIES, STEPS = 8, 5, 10  # ordinary days, tries on each, and tries until a trouble is as bad as it gets


def world(folder):
    """The simulated robot, by its own clock."""
    from . import clock

    clock.start()
    logging.disable(logging.CRITICAL)
    threading.excepthook = lambda _: None  # the maker's threads end with an error each time the guard cuts the power
    from . import rig

    from station import pair

    rig.FRAME, rig.BEAT, pair.BEAT = 0.4, 0.02, 0.03  # coarser than real, to save sums. What is measured are whole movements
    one = rig.Rig(folder)
    wait = one.over.wait
    one.over.wait = lambda _: wait(0.01)
    return one


def ordinary(rig, chance, hour, quiet=False):
    """What is another way every time, though nothing is wrong. `hour` is how many tries the day has seen."""
    from . import field

    cell, model = rig.cell, rig.cell.model
    size, grams = chance.uniform(0.034, 0.046), chance.choice((20, 40, 80, 150, 250))
    field.longer(rig, "red block", [size / 2] * 3, grams=grams)
    rig.things["red block"] = dict(rig.things["red block"], at=(0.33 + chance.uniform(-0.03, 0.03), -0.08 + chance.uniform(-0.03, 0.03)), size=size)
    cell.things = rig.things
    if not quiet:
        cold = 1 + chance.uniform(0.5, 1.5) * 0.4**hour  # stiff grease in the morning
        for side in ("left", "right"):
            field.stiff(rig, cold, side=side)
        light, warm = chance.uniform(0.5, 1.1), chance.uniform(-0.12, 0.12)
        lamp = [light * (1 + warm), light, light * (1 - 1.5 * warm)]
        rig.lamp = lambda colour: colour * lamp
    room = 18 + 6 * math.sin(hour) + chance.uniform(-1, 1)
    for side in ("left", "right"):  # the shoulder works hardest
        for n, share in enumerate((0.5, 1, 0.8, 0.4, 0.4, 0.3, 0.6), 1):
            rig.motor(side, n).heat = round(room + (22 if side == "left" else 6) * share * (1 - 0.6 ** (hour + 1)) + chance.uniform(-1, 1))
    rig.think = chance.uniform(0.1, 1.5)
    return model


# ---------------------------------------------------------------- what goes wrong: (what it does at a level from 0 to 1, what the level means)

def _stiffer(rig, x):
    from . import field

    field.stiff(rig, 1 + 32 * x, numbers=[2])


def _play(rig, x):
    rig.play = math.radians(4) * x


def _weak(rig, x):
    rig.motor("left", 2).share = 1 - 0.5 * x


def _grip(rig, x):
    from . import rig as world_

    for n in (7, 8):
        rig.cell.model.dof_frictionloss[rig._dof("left", n)] = 0.1 * world_.GEAR + (38 - 0.1 * world_.GEAR) * x


def _tips(rig, x):
    from . import field

    field.rub(rig, 1 - 0.97 * x)


def _dust(rig, x):
    rig.dust = 0.68 * x


def _drift(rig, x):
    rig.cameras["above"].moved = (0.0, 0.024 * x, 0.0), -1.5 * x


def _table(rig, x):
    """Both arms 4 cm to the side, and the camera above stays: in the maker's model it hangs on the left arm, so it is put back."""
    rig.cell.model.body("left_base").pos[1] = 0.04 * x
    rig.cameras["above"].moved = (0.0, -0.04 * x, 0.0), 0.0


def _lower(rig, x):
    cell, by = rig.cell, 0.02 * x - getattr(rig, "lower", 0.0)
    rig.lower = 0.02 * x
    with cell.lock:
        cell.model.geom_pos[cell.model.geom("table").id][2] -= by
        cell.model.body_pos[cell.model.body("tray").id][2] -= by
        cell.table -= by


def _cleaner(rig, x):
    rig.cell.model.body("left_base").pos[1] = 0.012 * x
    rig.cameras["above"].moved = (0.0, -0.02 * x, 0.0), 0.8 * x


def _slip(rig, x):
    rig.motor("left", 1).off = -math.radians(20) * x


def _colours(rig, x):
    rig.odd = lambda colour: colour * [1 - 0.4 * x, 1 - 0.28 * x, 1 - 0.1 * x] + [0, 0.02 * x, 0.05 * x]


def _slow_plug(rig, x):
    rig.slow = 0.5 * x


def _stuck_heat(rig, x):
    rig.stuck = 24 if x else None


def _hot(rig, x):
    rig.hot = 30 * x


def _mind(rig, x):
    rig.late = 6 * x


def _dusk(rig, x):
    rig.dust = 0.5 * x


def _nothing(rig, x):
    pass


SLOW = {
    "joint-stiffens": (_stiffer, "the left shoulder's friction, up to 33 times"), "loose-bolts": (_play, "play of base and shoulder, up to 4 degrees"),
    "arm-sags": (_weak, "strength of the left shoulder, down to a half"), "gripper-stiffer": (_grip, "friction of the left hand, up to where it no longer closes"),
    "worn-tips": (_tips, "grip of the fingertips, down to 3%"), "dusty-lens": (_dust, "dust on the camera above, up to 68%"),
    "slow-drift-passes": (_drift, "the camera above moves, up to 24 mm and 1.5 degrees"), "motor-hotter": (_hot, "the left elbow runs up to 30 degrees hotter"),
    "ai-slower": (_mind, "the AI's answers come up to 6 seconds later")}
AT_ONCE = {
    "table-moved": (_table, "both arms stand 4 cm beside"), "table-height": (_lower, "the table is 2 cm lower"), "two-cleaner": (_cleaner, "arms 1.2 cm beside, camera 8 mm and 0.8 degrees"),
    "arm-lies-after-push": (_slip, "the left base joint has slipped by 20 degrees"), "camera-looks-different": (_colours, "the camera above has other colours"),
    "half-plugged": (_slow_plug, "the camera above sends 1 to 2 pictures a second"), "heat-number-stuck": (_stuck_heat, "one temperature stands still"),
    "two-dust-at-dusk": (_dusk, "50% dust")}
NOTHING = {name: (_nothing, "nothing is wrong") for name in ("shaky", "cold-morning", "clouds", "headlights", "lamp-off", "lamp-colour", "decorations", "spider", "dawn-dusk")}


# ---------------------------------------------------------------- days

def days(folder, name):
    """Runs one series and writes one row for each try and each check."""
    base, out, chance = Path(folder), Path(folder) / f"{name}.jsonl", random.Random(name)
    out.unlink(missing_ok=True)
    home = base / "run" / name
    shutil.rmtree(home, ignore_errors=True)
    begins = None
    if name != "ordinary":
        shutil.copytree(base / "run" / "ordinary", home, ignore=shutil.ignore_patterns("tries", ".*"))
        begins = max(json.loads(line).get("clock", 0) for line in (base / "ordinary.jsonl").read_text().splitlines())
    rig = world(home)
    from . import clock, field, rig as parts

    if begins:
        clock.BEGAN = begins - clock.now
    _next_day(rig, clock)
    rig.play, rig.dust, rig.slow, rig.stuck, rig.hot, rig.late, rig.think = 0.0, 0.0, 0.0, None, 0.0, 0.0, 0.3
    rig.lamp = rig.odd = lambda colour: colour
    _around(rig, field, parts)
    if name == "shaky":
        _shake(rig, field, chance)
    act, _ = {**SLOW, **AT_ONCE, **NOTHING}.get(name, NOTHING["clouds"])
    slow, tries = name in SLOW, DAYS * TRIES if name == "ordinary" else 30 if name == "shaky" else STEPS + 2 if name in SLOW else TRIES
    clear = None

    def write(**row):
        with out.open("a") as file:
            file.write(json.dumps(dict(row, clock=clock.BEGAN + clock.now)) + "\n")
    for k in range(tries):
        level = 0.0 if name == "ordinary" else min((k + 1) / STEPS, 1.0) if slow else 1.0
        ordinary(rig, chance, k % TRIES)
        act(rig, level)
        if clear:
            clear()
        clear = _light(rig, field, name)
        rig.lay()
        if rig.robot.phase != "ready":  # as somebody would do it
            rig.page("free", confirmed=True)
            rig.fold()
            clock.sleep(0.5)
            rig.page("ready")
        if k % TRIES == 0:
            said = rig.page("check", seconds=600) or {}
            field.waits(lambda: rig.robot.phase != "back", 120)
            state = rig.page()
            row = next((one for one in reversed(rig.robot.health.rows) if one["kind"] == "check"), {})
            write(kind="check", k=k, level=level, lines=[one["what"] for one in state["health"]["lines"]], said=said.get("trouble"), phase=state["phase"], why=state["why"], n=row.get("n"))
            clock.sleep(3)
            if state["phase"] != "ready":
                rig.page("free", confirmed=True)
                rig.fold()
                clock.sleep(0.5)
                rig.page("ready")
        rig.lay()
        rig.far.act = field.clever
        said = rig.page("start", seconds=600) or {}
        if not said.get("trouble"):
            field.waits(lambda: rig.robot.phase != "running", 200)
            clock.sleep(2.6)
        state, row = rig.page(), rig.robot.health.rows[-1]
        last = (state["tries"] or [{}])[-1]
        if not said.get("trouble"):
            rig.page("judge", id=last["id"], right=rig.in_tray())
        write(kind="try", k=k, level=level, good=rig.in_tray() and bool(last.get("done")), refused=said.get("trouble"), phase=state["phase"], why=state["why"], lines=state["health"]["different"],
              note=last.get("note"), n=row.get("n"))
        clock.BEGAN += 1200
        if k % TRIES == TRIES - 1 and k < tries - 1:
            _next_day(rig, clock)
    os._exit(0)


def _next_day(rig, clock):
    """The guard is opened once at the end of the day. In the morning somebody folds the arms and starts the program."""
    rig.door(shut=False)
    clock.sleep(1.5)
    rig.door(shut=True)
    rig.end()
    clock.sleep(0.6)
    rig.fold()
    clock.BEGAN += 15 * 3600
    rig.begin()


def _once(camera, cell):
    """Paint anew only when something in the picture has moved."""
    paint, kept = camera._paint, [None, None]

    def again():
        with cell.lock:
            key = b"".join([*(part.round(4).tobytes() for part in camera.stands()), cell.data.geom_xpos[camera.rig.shown].round(4).tobytes()])
        if key != kept[0]:
            kept[:] = key, paint()
        return tuple(part.copy() for part in kept[1])
    return again


def _around(rig, field, parts):
    """Everything that changes what a camera shows, how fast it is, how a joint gives way, and how long the AI takes."""
    for view, camera in rig.cameras.items():
        def change(colour, far, view=view, frame=camera.frame, camera=camera):
            colour = rig.lamp(colour)
            if view == "above":
                colour = field.veil(rig.odd(colour), rig.dust)
            return camera.more(colour, far)
        camera.more, camera.change = lambda colour, far: (colour, far), change
        camera._paint = _once(camera, rig.cell)

        def frame(seconds, right=camera.frame, view=view):
            if view == "above" and rig.slow:
                parts.time.sleep(rig.slow)
            return right(seconds)
        camera.frame = frame
    right = rig.far.ai

    def ai(body):
        parts.time.sleep(rig.think + rig.late)
        return right(body)
    rig.far.ai = ai

    def play(_):
        for n in (1, 2):
            motor = rig.motor("left", n)
            if rig.play:
                motor.off += 0.2 * (rig.play / 2 * math.tanh(motor.torque / 0.5) - motor.off)
        if rig.stuck:
            rig.motor("left", 2).heat = rig.stuck
        if rig.hot:
            rig.motor("left", 3).heat = max(rig.motor("left", 3).heat, 25 + rig.hot)
    field.every(0.02, play)


def _shake(rig, field, chance):
    """A hall where machines run: everything trembles by a millimetre and a tenth of a degree, and the pictures are twice as grainy."""
    for camera in rig.cameras.values():
        camera.grain = camera.grain * 2

    def tremble(_):
        for camera in rig.cameras.values():
            camera.moved = tuple(chance.gauss(0, 0.0005) for _ in range(3)), chance.gauss(0, 0.05)
    field.every(0.1, tremble)


def _light(rig, field, name):
    """The light of a situation that is none, laid over the ordinary one."""
    if name not in NOTHING or name in ("cold-morning", "shaky"):
        if name == "cold-morning":
            for side in ("left", "right"):
                field.stiff(rig, 6, 4, side=side)
        return None
    from . import bench
    from . import rig as parts

    kept = {view: camera.change for view, camera in rig.cameras.items()}
    bench.ALL[name].act(rig)
    new = {view: camera.change for view, camera in rig.cameras.items()}
    for view, camera in rig.cameras.items():
        if new[view] is not kept[view]:
            camera.more, camera.change = new[view], kept[view]
    rig.far.act = field.clever
    assert parts

    def clear():
        for camera in rig.cameras.values():
            camera.more = lambda colour, far: (colour, far)
    return clear


# ---------------------------------------------------------------- what came out

def table(folder):
    for file in sorted(Path(folder).glob("*.jsonl"), key=lambda f: f.name != "ordinary.jsonl"):
        rows, name = [json.loads(line) for line in file.read_text().splitlines()], file.stem
        tries, checks = ([row for row in rows if row["kind"] == kind] for kind in ("try", "check"))
        bad = next((row for row in tries if not row["good"]), None)
        print(f"\n{name}: {len(tries)} tries, {sum(row['good'] for row in tries)} right, {len(checks)} checks. {({**SLOW, **AT_ONCE, **NOTHING}.get(name) or ('', ''))[1]}")
        print("   first bad try:", f"{bad['k'] + 1} at {bad['level']:.0%}: {bad['why'] or bad['note']}" if bad else "none")
        for kind, some in (("check", checks), ("tries", tries)):
            seen = {}
            for row in some:
                for line in row["lines"]:
                    seen.setdefault("".join(c for c in line if not c.isdigit() and c not in ".-+"), []).append((row["k"] + 1, row["level"], line))
            for hits in seen.values():
                print(f"   {kind}: from try {hits[0][0]} at {hits[0][1]:.0%}, {len(hits)} times: {hits[0][2]}")


def main():
    folder, names = sys.argv[1], sys.argv[2:]
    if "--list" in names:
        for name, (_, words) in {**SLOW, **AT_ONCE, **NOTHING}.items():
            print(f"{name:24} {words}")
    elif "--table" in names:
        table(folder)
    elif len(names) == 1:
        days(folder, names[0])
    else:
        import subprocess

        for name in names:
            subprocess.run([sys.executable, "-B", "-m", __spec__.name, folder, name])


if __name__ == "__main__":
    main()
