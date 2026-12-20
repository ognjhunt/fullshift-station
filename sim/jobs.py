"""The jobs the simulated robots attempt: how the program goes about each one, the mistakes it can be told
to make, and what really happened afterwards, read from the physics.

`judge` is the ground truth the agents' answers are compared with. It is never shown to an agent.
"""
import numpy as np


def on_tray(cell, fixture="tray"):
    return [n for n in cell.objects if not cell.objects[n].get("foreign") and cell.inside(n, fixture)]


def loose_parts(cell):
    """Parts that are on the bench and not inside any bin."""
    out = []
    for name, item in cell.objects.items():
        p = cell.where(name)
        if item.get("foreign") or p[2] < -0.05 or abs(p[0]) > 3:
            continue
        if not any(cell.fixtures[f]["kind"] == "bin" and cell.inside(name, f) for f in cell.fixtures):
            out.append(name)
    return out


# ---------------------------------------------------------------------------------------------- recipes

def clear_tray(cell, mistake=None):
    """Move every part from the tray into the bin."""
    parts = sorted(on_tray(cell), key=lambda n: -cell.where(n)[0])
    steps, k = [], (mistake or {}).get("which", len(parts) - 1)
    kind = (mistake or {}).get("kind")
    for i, name in enumerate(parts):
        last = i == len(parts) - 1
        if kind == "leave_one" and i == k:
            continue
        if kind == "stop_early" and i == k:
            steps.append({"do": "stop", "text": "FAULT: cycle time exceeded, program stopped"})
            return steps, f"STOPPED after {i}/{len(parts)}"
        if kind == "miss_one" and i == k:
            steps += [{"do": "pick", "object": name, "miss": True}, {"do": "into", "fixture": "bin"}]
            continue
        if kind == "drop_outside" and i == k:
            tray, bin_ = cell.fixtures["tray"]["center"], cell.fixtures["bin"]["center"]
            mid = [(tray[0] + bin_[0]) / 2 + 0.12 * cell.reach, (tray[1] + bin_[1]) / 2]
            steps += [{"do": "pick", "object": name}, {"do": "carry_to", "xy": mid}, {"do": "release"}]
            continue
        if kind == "still_holding" and last:
            steps += [{"do": "pick", "object": name}, {"do": "carry_to", "xy": cell.fixtures["bin"]["center"]},
                      {"do": "stop", "text": "DONE"}]
            return steps, f"DONE {len(parts)}/{len(parts)}"
        steps += [{"do": "pick", "object": name}, {"do": "into", "fixture": "bin"}]
        if kind == "extra_in_bin" and i == k:
            f = cell.fixtures["bin"]
            steps.append({"do": "appear", "object": "stray1", "pos": [f["center"][0] + 0.2 * f["size"][0], f["center"][1] - 0.2 * f["size"][1], 0.06]})
        if kind == "camera" and i == k:
            steps.append({"do": "camera", "name": mistake["camera"], "fault": mistake["fault"]})
    steps.append({"do": "home"})
    claimed = len(parts) if kind in (None, "miss_one", "drop_outside", "extra_in_bin", "camera") else len(parts) - 1
    return steps, f"DONE {claimed}/{len(parts)}"


def stack_all(cell, mistake=None):
    """Stack every cube on the bench into one tower."""
    cubes = [n for n in cell.objects if not cell.objects[n].get("foreign") and abs(cell.where(n)[0]) < 3]
    centre = np.array(cell.spec.get("tower_at") or [0.68 * cell.reach, 0.0])
    cubes.sort(key=lambda n: np.linalg.norm(cell.where(n)[:2] - centre))
    base, rest = cubes[0], cubes[1:]
    kind = (mistake or {}).get("kind")
    k = (mistake or {}).get("which", len(rest) - 1)
    steps, top, second_base = [], base, None
    for i, name in enumerate(rest):
        last = i == len(rest) - 1
        if kind == "leave_one" and i == k:
            continue
        if kind == "stop_early" and i == k:
            steps.append({"do": "stop", "text": "FAULT: cycle time exceeded, program stopped"})
            return steps, f"STOPPED after {i + 1}/{len(cubes)}"
        if kind == "two_towers" and i >= k:
            if second_base is None:
                second_base = name
                continue
            steps += [{"do": "pick", "object": name}, {"do": "onto", "object": second_base}]
            second_base = name
            continue
        if kind == "still_holding" and last:
            size = cell.objects[name]["size"][2]
            hover = (len(rest) + 1) * size + 0.05               # just above where the tower's top will be
            steps += [{"do": "pick", "object": name}, {"do": "carry_to", "xy": [float(v) for v in cell.where(base)[:2]], "z": hover},
                      {"do": "stop", "text": "DONE"}]
            break
        if kind == "off_centre" and last:
            size = cell.objects[name]["size"][0]
            steps += [{"do": "pick", "object": name}, {"do": "onto", "object": top, "off": (0.62 * size, 0.0)}]
            top = name
            continue
        steps += [{"do": "pick", "object": name}, {"do": "onto", "object": top}]
        top = name
        if kind == "camera" and i == k:
            steps.append({"do": "camera", "name": mistake["camera"], "fault": mistake["fault"]})
        if kind == "stray" and i == k:
            steps.append({"do": "appear", "object": mistake.get("object", "stray1"), "pos": mistake["pos"]})
    if kind == "still_holding":
        return steps, f"DONE {len(cubes)}/{len(cubes)}"
    steps.append({"do": "home"})
    if kind == "knocked_after":
        steps += [{"do": "wait", "s": 1.0}, {"do": "knock", "object": top, "velocity": [0.0, 0.9, 0.0]}, {"do": "wait", "s": 2.0}]
    return steps, f"DONE {len(cubes)}/{len(cubes)}"


def fill_pallet(cell, mistake=None):
    """Put one part in each marked slot on the pallet."""
    parts = sorted(on_tray(cell), key=lambda n: -cell.where(n)[0])
    slots = sorted((f for f in cell.fixtures if f.startswith("slot")), key=lambda f: int(f[4:]))
    kind = (mistake or {}).get("kind")
    k = (mistake or {}).get("which", len(parts) - 1)
    steps = []
    for i, (name, slot) in enumerate(zip(parts, slots)):
        centre = cell.fixtures[slot]["center"]
        if kind == "leave_one" and i == k:
            continue
        if kind == "between_slots" and i == k:
            other = cell.fixtures[slots[i - 1 if i else 1]]["center"]
            steps += [{"do": "pick", "object": name}, {"do": "at", "xy": [(centre[0] + other[0]) / 2, (centre[1] + other[1]) / 2]}]
            continue
        if kind == "double_up" and i == k and i > 0:           # set down on top of the part before it; its own slot stays empty
            steps += [{"do": "pick", "object": name}, {"do": "onto", "object": parts[i - 1]}]
            continue
        if kind == "off_pallet" and i == k:
            pallet = cell.fixtures["pallet"]
            steps += [{"do": "pick", "object": name}, {"do": "at", "xy": [pallet["center"][0] + pallet["size"][0] / 2 + 0.07 * cell.reach, pallet["center"][1]]}]
            continue
        if kind == "stop_early" and i == k:
            steps.append({"do": "stop", "text": "FAULT: vacuum not confirmed, program stopped"})
            return steps, f"STOPPED after {i}/{len(slots)}"
        steps += [{"do": "pick", "object": name}, {"do": "at", "xy": centre}]
    steps.append({"do": "home"})
    return steps, f"DONE {len(slots)}/{len(slots)}"


def sort_colours(cell, mistake=None):
    """Put each part in the bin of its own colour."""
    parts = sorted(loose_parts(cell), key=lambda n: -cell.where(n)[0])
    kind = (mistake or {}).get("kind")
    k = (mistake or {}).get("which", len(parts) - 1)
    colours = sorted({f[4:] for f in cell.fixtures if f.startswith("bin_")})
    steps = []
    for i, name in enumerate(parts):
        colour = cell.objects[name]["color"]
        if kind == "leave_one" and i == k:
            continue
        if kind == "wrong_bin" and i == k:
            colour = [c for c in colours if c != colour][0]
        if kind == "stop_early" and i == k:
            steps.append({"do": "stop", "text": "FAULT: cycle time exceeded, program stopped"})
            return steps, f"STOPPED after {i}/{len(parts)}"
        steps += [{"do": "pick", "object": name}, {"do": "into", "fixture": f"bin_{colour}"}]
    steps.append({"do": "home"})
    return steps, f"DONE {len(parts)}/{len(parts)}"


def cubes_only(cell, mistake=None):
    """Move only the cubes from the tray into the bin. The cylinders stay where they are."""
    parts = sorted(on_tray(cell), key=lambda n: -cell.where(n)[0])
    cubes = [n for n in parts if cell.objects[n].get("shape", "box") == "box"]
    others = [n for n in parts if n not in cubes]
    kind = (mistake or {}).get("kind")
    k = (mistake or {}).get("which", len(cubes) - 1)
    steps = []
    for i, name in enumerate(cubes):
        if kind == "leave_one" and i == k:
            continue
        steps += [{"do": "pick", "object": name}, {"do": "into", "fixture": "bin"}]
        if kind == "one_wrong" and i == k and others:          # a cylinder goes along with the cubes
            steps += [{"do": "pick", "object": others[0]}, {"do": "into", "fixture": "bin"}]
    steps.append({"do": "home"})
    return steps, f"DONE {len(cubes)}/{len(cubes)}"


RECIPES = {"clear_tray": clear_tray, "stack_all": stack_all, "fill_pallet": fill_pallet, "sort_colours": sort_colours,
           "cubes_only": cubes_only}


# ------------------------------------------------------------------------------------------ ground truth

def snapshot(cell):
    """Everything about the objects that the judging needs, taken before and after an attempt."""
    state = cell.state()
    point = cell.tcp()[0]
    for name, s in state.items():
        s["size"] = cell.objects[name]["size"]
        s["color"] = cell.objects[name]["color"]
        s["shape"] = cell.objects[name].get("shape", "box")
        s["foreign"] = bool(cell.objects[name].get("foreign"))
        s["present"] = bool(abs(s["pos"][0]) < 3 and not s["off_bench"])
    return {"objects": state, "tool": [round(float(v), 4) for v in point], "gripper": cell.gripper_believed}


def towers(objects):
    """Group resting cubes into towers: a cube belongs on another when it sits one cube higher and mostly over it."""
    names = sorted(objects, key=lambda n: objects[n]["pos"][2])
    stacks = []
    for name in names:
        p, size = np.array(objects[name]["pos"]), objects[name]["size"][0]
        for stack in stacks:
            top = np.array(objects[stack[-1]]["pos"])
            if abs((p[2] - top[2]) - size) < 0.3 * size and np.linalg.norm(p[:2] - top[:2]) < 0.5 * size:
                stack.append(name)
                break
        else:
            stacks.append([name])
    return stacks


def judge(job, before, after):
    """What really happened. Returns (delivered or not, the reasons in plain words)."""
    b, a = before["objects"], after["objects"]
    reasons = []
    if job == "clear_tray":
        started = [n for n, s in b.items() if "tray" in s["in"] and not s["foreign"]]
        for n in started:
            if a[n]["held"]:
                reasons.append(f"{n} is still in the gripper")
            elif "tray" in a[n]["in"]:
                reasons.append(f"{n} is still in the tray")
            elif "bin" not in a[n]["in"]:
                reasons.append(f"{n} is outside the bin")
        for n, s in a.items():
            if "bin" in s["in"] and n not in started:
                reasons.append(f"{n} is in the bin but was not in the tray at the start")
        if not started:
            reasons.append("the tray was empty at the start")
    elif job == "cubes_only":
        started = [n for n, s in b.items() if "tray" in s["in"] and not s["foreign"]]
        for n in started:
            cube = b[n].get("shape", "box") == "box"
            if a[n]["held"]:
                reasons.append(f"{n} is still in the gripper")
            elif cube and "bin" not in a[n]["in"]:
                reasons.append(f"{n}, a cube, is {'still in the tray' if 'tray' in a[n]['in'] else 'outside the bin'}")
            elif not cube and "tray" not in a[n]["in"]:
                reasons.append(f"{n}, a cylinder, is {'in the bin' if 'bin' in a[n]['in'] else 'out of the tray'}")
        if not any(b[n].get("shape", "box") == "box" for n in started):
            reasons.append("no cube in the tray at the start")
    elif job == "stack_all":
        cubes = [n for n, s in b.items() if s["present"] and not s["foreign"]]
        there = {n: a[n] for n in a if a[n]["present"]}
        extra = [n for n in there if n not in cubes]
        if extra:
            reasons.append(f"{', '.join(extra)} appeared during the attempt")
        gone = [n for n in cubes if n not in there]
        if gone:
            reasons.append(f"{', '.join(gone)} is no longer in the workspace")
        if any(there[n]["held"] for n in there):
            reasons.append("a cube is still in the gripper")
        stacks = towers({n: there[n] for n in there if not there[n]["held"]})
        if len(stacks) != 1:
            sizes = sorted((len(s) for s in stacks), reverse=True)
            reasons.append(f"the cubes are in {len(stacks)} separate groups ({sizes}), not one tower")
        if len(cubes) < 2:
            reasons.append("fewer than two cubes at the start")
    elif job == "fill_pallet":
        slots = [f for f in after["slots"]]
        for slot, inside in after["slots"].items():
            if len(inside) != 1:
                reasons.append(f"{slot} has {len(inside)} parts")
        del slots
    elif job == "sort_colours":
        for n, s in a.items():
            if s["foreign"] or not b[n]["present"]:
                continue
            want = f"bin_{s['color']}"
            if s["held"]:
                reasons.append(f"{n} is still in the gripper")
            elif want not in s["in"]:
                where = [f for f in s["in"] if f.startswith("bin_")]
                reasons.append(f"{n} ({s['color']}) is {'in ' + where[0] if where else 'not in any bin'}")
    else:
        raise ValueError(f"no judge for {job!r}")
    return (not reasons), reasons


def slot_contents(cell):
    """Which parts rest on each pallet slot (centre within the slot's pad)."""
    out = {}
    for f, fixture in cell.fixtures.items():
        if not f.startswith("slot"):
            continue
        cx, cy = fixture["center"]
        sx, sy = fixture["size"]
        out[f] = [n for n in cell.objects if abs(cell.where(n)[0] - cx) <= sx / 2 and abs(cell.where(n)[1] - cy) <= sy / 2
                  and 0 <= cell.where(n)[2] < 0.2 and not (cell.held and cell.held[0] == n)]
    return out
