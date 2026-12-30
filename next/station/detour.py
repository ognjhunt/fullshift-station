"""A way round what stands there, where a hand's straight way is blocked: found by OMPL (BSD, `pip install ompl`, Linux with
Python 3.10 or newer). Without it the AI has to find its way in steps, as before."""

import math
import time

STEP = 0.05  # radians between two places on a way that are checked
MOST, MORE = 1500, 300  # places to check before it gives up, and then to make the way shorter
LONGEST = 15  # seconds, on a busy computer


def detour(reach, clear, pose, goal, arm):
    """Poses from one to another that differ only in the joints of one arm, with nothing in the way as far as `clear`
    knows, or None."""
    try:
        from ompl import base, geometric, util
    except ImportError:
        return None
    if not clear(pose) or not clear(goal):  # OMPL would wait for another goal without end
        return None
    util.setLogLevel(util.LOG_NONE)
    util.RNG.setSeed(1)
    part, still = reach.row.turns[arm], reach.arm.still
    moving = [k for k in range(part.stop - part.start) if k != still]
    space, bounds = base.RealVectorStateSpace(len(moving)), base.RealVectorBounds(len(moving))
    for n, k in enumerate(moving):
        low, high = reach.range[arm][k]
        bounds.setLow(n, max(float(low), -math.pi) + 0.002)  # a little inside, as `station.pair` refuses what is just outside
        bounds.setHigh(n, min(float(high), math.pi) - 0.002)
    space.setBounds(bounds)

    def whole(state):
        row = list(pose)
        for n, k in enumerate(moving):
            row[part.start + k] = float(state[n])
        return row

    checked, late = [0], time.monotonic() + LONGEST

    def free(state):
        checked[0] += 1
        return bool(clear(whole(state)))

    plan = geometric.SimpleSetup(space)
    plan.setStateValidityChecker(free)
    plan.getSpaceInformation().setStateValidityCheckingResolution(STEP / space.getMaximumExtent())
    first, last = space.allocState(), space.allocState()
    for state, row in ((first, pose), (last, goal)):
        for n, k in enumerate(moving):
            state[n] = min(max(row[part.start + k], bounds.low[n]), bounds.high[n])
    plan.setStartAndGoalStates(first, last)
    plan.setPlanner(geometric.RRTConnect(plan.getSpaceInformation()))
    plan.solve(base.PlannerTerminationCondition(lambda: checked[0] > MOST or time.monotonic() > late))
    if not plan.haveExactSolutionPath():
        return None
    enough = checked[0] + MORE
    plan.simplifySolution(base.PlannerTerminationCondition(lambda: checked[0] > enough or time.monotonic() > late))
    return [*(whole(state) for state in plan.getSolutionPath().getStates()[1:-1]), list(goal)]
