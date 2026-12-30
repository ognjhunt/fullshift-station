"""Replay recorded two-arm runs through Station's own checks. Nothing moves and no model is asked.

    pip install i2rt==1.4.11 pyarrow
    python -m examples.replay_two_arms [--limits demonstrations.parquet] run.parquet...

The files are LeRobot v3 data with 14 joint values for `observation.state` and `action`, such as
`fine-tune/bimanual-yam-tray-pi05-evals/<run>/dataset/data/chunk-000/file-000.parquet` in RoboColosseum-25K
(Apache 2.0) on Hugging Face. The arms read what the real arms read at that moment, so this shows whether the
limits would have stopped good work. It cannot show whether a job would succeed. Limits come from the people's
demonstrations when you give them, else from the runs themselves, which proves less.

Each run is played as it was, with each kind of trouble put in at its middle, and with each arm caught on
something at five moments. An arm that is caught where the model wants it anyway does not count as missed.
"""

import sys
from collections import Counter
from types import SimpleNamespace

from station import intelligence
from station.arms import YAM
from station.pair import Pair
from station.yam import Gap, Yam

HZ, ROWS, THINKING = 30, 50, 0.2
STEP = ([0.08] * 6 + [0.15]) * 2
TROUBLE = ("none", "wild joint", "guard opened", "connection lost", "arms sent together")
MOMENTS = (0.2, 0.35, 0.5, 0.65, 0.8)


def play(states, actions, gap, limits, trouble="none", caught=None):
    """How it ended, when, and since when a caught arm was wanted elsewhere (`caught` is an arm and a moment)."""
    now, place, middle = [0.0], [0.0], len(actions) // 2
    blocked, wanted = caught or (None, 0), []
    hold = int(blocked[1] * len(states))
    if trouble == "arms sent together":  # leave this one to the distance between the arms
        limits = [(0.0, 1.0001) if k in YAM.row.grippers else (-2.5, 3.0) for k in range(14)]

    def arm(side):
        def read():
            k = min(int(place[0]), len(states) - 1)
            if side == blocked[0] and k > hold:
                k = hold
                pose = states[k][7 * side : 7 * side + 7]
                far = max(abs(a - b) for a, b in zip(pose[:6], pair.target[7 * side : 7 * side + 6]))
                if far > 0.2 and not wanted:
                    wanted.append(now[0])
            return states[k][7 * side : 7 * side + 7]

        return SimpleNamespace(read=read, send=lambda pose: None, state=lambda: "simulation",
                               lag=Yam.lag, stuck=Yam.stuck)

    closed = lambda: not (trouble == "guard opened" and place[0] > middle)
    step = [most + 1e-6 for most in STEP]
    pair = Pair(arm(0), arm(1), cameras=lambda: (now[0], {}), interlock=closed, apart=gap, home=[0, 0, 0, 0, 0, 0, 1] * 2,
                limits=limits, step=step, max_age=0.8, clock=lambda: now[0])

    def wait(seconds, moving=0):
        for _ in range(round(seconds * 100)):
            now[0] += 0.01
            if not (trouble == "connection lost" and place[0] > middle):
                pair.renew("run", 1.8)
            pair.beat()
            place[0] += moving * HZ / 100
            if pair.fault or pair.finished:
                return

    if not pair.start("run", "run", 1.8):
        return "could not start", 0, wanted
    for number, first in enumerate(range(0, len(actions), ROWS)):
        place[0] = first
        rows = [list(row) for row in actions[first : first + ROWS]]
        if first <= middle < first + ROWS:
            if trouble == "wild joint":
                rows[-1][8] += 0.5
            if trouble == "arms sent together":
                meet = [-1.0, 1.5, 1.2, -0.3, 0, 0, 1, 1.0, 1.5, 1.2, -0.3, 0, 0, 1]
                rows = [[a + (b - a) * n / 50 for a, b in zip(rows[0], meet)] for n in range(50)]
        taken = now[0]
        wait(THINKING)
        try:
            if pair.fault or pair.finished:
                break
            if not all(lo <= x <= hi for x, (lo, hi) in zip(states[first], limits)):
                return "reading outside the limits", now[0], wanted
            rows = intelligence.paced(rows, pair.commanded("run"), limits, step, len(rows))
        except ValueError:
            return "refused: the prediction", now[0], wanted
        if not pair.submit("run", number, taken, HZ, rows):
            return "refused: " + pair.fault, now[0], wanted
        wait(len(rows) / HZ, moving=1)
    return pair.fault or ("finished by itself" if pair.finished else "still working when the person stopped it"), now[0], wanted


def read(file):
    import pyarrow.parquet as parquet

    names = parquet.read_schema(file).names
    columns = ["observation.state", "action"] if "action" in names else ["observation.state_joint_angles", "action_joint_angles"]
    table = parquet.read_table(file, columns=columns + ["episode_index"]).to_pydict()
    runs = {}
    for state, action, run in zip(*table.values()):
        states, actions = runs.setdefault(run if isinstance(run, int) else run[0], ([], []))
        states.append(state)
        actions.append(action)
    return runs


def measured(runs, room=0.1):
    """The range that these runs used, with a little room. A gripper has its own."""
    every = [row for states, actions in runs.values() for row in states + actions]
    return [(0.0, 1.0001) if k in YAM.row.grippers else (min(r[k] for r in every) - room, max(r[k] for r in every) + room)
            for k in range(14)]


def main(files):
    given = None
    if files[:1] == ["--limits"]:
        given, files = measured(read(files[1])), files[2:]
    gap = Gap(gap=0.05)
    for file in files:
        runs = read(file)
        limits = given or measured(runs)
        print("\n" + file, "·", len(runs), "runs")
        for trouble in TROUBLE:
            ends, early = Counter(), []
            for run in runs.values():
                why, at, _ = play(*run, gap, limits, trouble)
                ends[why] += 1
                if why == "finished by itself":
                    # The recording goes on until a person stopped it. How much of it was left?
                    whole = len(run[1]) / HZ + THINKING * -(-len(run[1]) // ROWS)
                    early.append(round(whole - at, 1))
            print("  %-20s" % trouble, ", ".join("%d × %s" % (n, why) for why, n in ends.most_common()),
                  "· seconds before the person did: %s" % sorted(early) if early else "")
        late, missed, never = [], 0, 0
        for run in runs.values():
            for caught in ((arm, moment) for arm in (0, 1) for moment in MOMENTS):
                why, at, wanted = play(*run, gap, limits, caught=caught)
                if "arm does not follow" in why:
                    late.append(at - (wanted[0] if wanted else at))
                elif wanted:
                    missed += 1
                else:
                    never += 1
        late.sort()
        print("  an arm caught        %d of %d noticed, half within %.1f s and all within %.1f s of being wanted elsewhere"
              % (len(late), len(late) + missed, late[len(late) // 2], late[-1]), "· %d were not wanted elsewhere" % never)


if __name__ == "__main__":
    main(sys.argv[1:])
