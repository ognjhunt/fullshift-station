"""What nobody thought of: a short check in the morning, and what is different from the tries before.

The rest of Station knows certain troubles. This file knows hardly any. It measures the same plain numbers again and again and
says when one of them is no longer what it was at this robot.

    the check    less than a minute, when somebody at the robot starts the day. The arms rest in their start pose behind the shut
                 guard, and each joint makes one small slow movement, by the same checks of distance as every other one
    every try    a few numbers of each ordinary try, against this robot's own tries before. It warns, it never stops anything, and
                 it says what has changed. Why it has changed it cannot know, so it does not say so

THE RULE (`strange`). A number is different when it lies further from the usual one than any of the times before did, by half as
much again, and by enough to matter (`KINDS`). In tries this has to be so three times in a row. "The times before" are the last
20 with the same job, and also the first 10: what changes by a hair every day is never far from yesterday. Nothing is compared
before there are 8 tries, or 3 checks. "Take it as usual" on the page begins anew, for example after new fingertips.

Light, warmth, parts and loads change all the time, and a warning for nothing soon is one that nobody reads. So how bright a
picture is never counts by itself, only what one camera shows differently from the others, and when all joints change alike
that is one line.

None of this protects anybody: that is what the guard and its stop button are for. Tried with simulated arms and drawn pictures
only (`examples/trouble/days.py` measures it). What change matters is a guess until real arms have worked for some weeks.
"""

import contextlib
import hashlib
import io
import json
import math
import shutil
import socket
import statistics
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from . import agent, brains, placed, setups
from .files import Trouble, add_line, read_json, read_lines, write_bytes, write_json
from .pair import LEASE, Held

LAST, FIRST, LEAST, ROW, CHECKS = 20, 10, 8, 3, 3  # tries that are compared, how many are needed, how many in a row, and checks that are needed
BEAT = 0.05  # seconds between two readings of the motors
SIDES, JOINTS = ("left", "right"), ("base", "shoulder", "elbow", "forearm", "wrist", "last wrist joint", "gripper", "hand joint")  # the last one only where an arm has seven
FULL, WARM, REST = 2e9, 45, 7200  # bytes that have to be free, degrees Celsius that no motor should have before work, seconds until they are cool
MANY = 4000  # rows in the file. Older ones are left out, but for the first ones
NUDGES = (0.25, -0.25, 0.15, -0.15, 0.08, -0.08)  # radians: the first of them that is free
SHUT = "Open the guard: the arms have to lose their power. Shut it, fold the arms and start the program again"
LIVE = "The guard was open and the arms still had power. Stay away from them, press the red button and call Fullshift."

STANDS = "Look whether the camera, the table or an arm was pushed, and put it back. If not, it has to be measured again: call Fullshift"

# What is measured: (what is said when it is different, the least change that matters, what to do about it in the morning).
# {what} is the joint, hand or camera, {now} and {usual} are the numbers. A change that counts one way only has "up" or "down".
KINDS = {
    "drag": ("{what} needs {more} pull than usual for the same way", 0.4, None,  # newton metres. In tries this may be less than nothing, so no numbers
             "Look for something that rubs there, such as a cable. If there is nothing, call Fullshift"),
    "behind": ("{what} stays {now:.1f} degrees behind what it is told, usually {usual:.1f}", 1.0, "up",
               "Look for something that holds it. If there is nothing, call Fullshift"),
    "play": ("{what} stops {now:.0f} pixels beside its place when it comes from the other side, usually {usual:.0f}", 8, "up",
             "Its screws or its gear may be loose. Call Fullshift before you go on"),
    "heat": ("{what} is {now:+.0f} degrees against the motors beside it, usually {usual:+.0f}", 8, None, "Call Fullshift"),
    "volts": ("the power supply of {what} gives {now:.1f} volts, usually {usual:.1f}", 1.0, None, "Look at its plug and call Fullshift"),
    "wide": ("{what} closes on something {now:.0f} mm wide, usually {usual:.0f}", 5, None, "Look between its fingers"),
    "open": ("{what} opens {now:.0f} mm, usually {usual:.0f}", 5, "down", "Look between its fingers and at their screws"),
    "force": ("{what} holds with a pull of {now:.1f}, usually {usual:.1f}", 0.3, None, "Look at its fingers and their tips"),
    "empty": ("{what} closes on nothing {now:.0f} times in a try, usually {usual:.0f}", 1, "up", "Look at its fingertips, and whether the things lie as they always do"),
    "slips": ("{what} loses hold or moves by itself {now:.0f} times in a try, usually {usual:.0f}", 1, "up", "Wipe its fingertips. If that does not help, call Fullshift for new ones"),
    "veil": ("{what} shows black as grey, {now:.0f}% of white, usually {usual:.0f}%", 12, "up", "Wipe its lens with a soft dry cloth"),
    "sharp": ("{what} shows {now:.0f}% of the fine detail of its first day, usually {usual:.0f}%", 20, "down", "Wipe its lens with a soft dry cloth"),
    "alone": ("{what} is {now:.0f}% as bright as the other cameras let expect, usually {usual:.0f}%", 40, None, "Look whether something hangs before it"),
    "tint": ("{what} shows other colours than the other cameras, by {now:.0f}%, usually {usual:.0f}%", 10, "up", "Pull its plug and push it in again"),
    "moved": ("{what} sees the table {now:.0f} mm beside where it was on the first day, usually {usual:.0f}", 8, "up", STANDS),
    "arms": ("{what} sees the {side} arm {now:.0f} mm beside where it was on the first day, usually {usual:.0f}", 8, "up", STANDS),
    "shift": ("{what} sees everything {now:.1f}% of its picture beside where it was on the first day, usually {usual:.1f}%", 1.0, "up", STANDS),
    "lost": ("{what} does not recognise {now:.0f} of the things that stand still, usually {usual:.0f}", 1.5, "up", STANDS),
    "rate": ("{what} sends {now:.0f} pictures a second, usually {usual:.0f}", 3, "down", "Push its plug in firmly, at both ends"),
    "blind": ("{what} cannot tell the distance in {now:.0f}% of its picture, usually {usual:.0f}%", 15, "up", "Wipe its lens. Look for sun or shiny things in its picture"),
    "seconds": ("a try takes {now:.0f} seconds, usually {usual:.0f}", 10, "up", "Watch one try and see where it loses time"),
    "answers": ("the AI takes {now:.1f} seconds for an answer, usually {usual:.1f}", 2, "up", "Look at the internet connection. If it is good, call Fullshift"),
    "refused": ("{now:.0f} moves are refused in a try, usually {usual:.0f}", 2, "up", "Look whether something lies too far away or in the way. If not, call Fullshift"),
    "late": ("this computer pauses for {now:.1f} seconds, usually {usual:.1f}", 0.3, "up", "Start this computer again"),
}


def called(what):
    """"left.2" as a person calls it."""
    side, _, n = what.partition(".")
    if side in SIDES:
        return f"the {side} hand" if n == "7" else f"the {JOINTS[int(n) - 1]} of the {side} arm"
    return "" if not what else "the camera " + {"above": "above", "wrist": "on the left hand", "wrist2": "on the right hand"}.get(side, f'"{side}"')


# ---------------------------------------------------------------- the rule

def strange(now, before, least, way=None):
    """The usual number if `now` is different, else None. `now` is one number or several in a row, all of them different."""
    usual = statistics.median(before)
    far = max(1.5 * max(abs(x - usual) for x in before), least)
    off = [x - usual for x in (now if isinstance(now, list) else [now])]
    up, down = all(x > far for x in off), all(-x > far for x in off)
    return usual if up and way != "down" or down and way != "up" else None


def different(rows, least=LEAST, row=ROW):
    """What is no longer as it was, from rows of numbers, the oldest first: {key: (now, usual)}."""
    if not rows:
        return {}
    found, alike = {}, [one for one in rows if one.get("job") == rows[-1].get("job")]
    for key in rows[-1]["n"]:
        kind = KINDS[key.rpartition(".")[2]]
        got = [one["n"][key] for one in alike if one["n"].get(key) is not None and (key[0] != "." or one.get("ai") == rows[-1].get("ai"))]
        now, before = got[-row:], got[:-row]
        if len(before) < least:
            continue
        for old in (before[-LAST:], before[:FIRST]):
            usual = strange(now, old, kind[1], kind[2])
            if usual is not None and key not in found:
                found[key] = (statistics.median(now), usual)
    return found


def tell(found, moving=()):
    """[(what is different, what to do)]. When most of the big joints that are `moving` change alike, that is one line, and so is what comes of it."""
    lines, found = [], dict(found)
    big = [key for key in moving if key.endswith(".drag") and key.split(".")[1] in "123"]
    stiff = [key for key in big if key in found]
    if len(stiff) >= max(3, 0.6 * len(big)) and len({found[key][0] > found[key][1] for key in stiff}) == 1:
        harder = found[stiff[0]][0] > found[stiff[0]][1]
        lines.append((f"All joints run {'harder' if harder else 'easier'} than usual",
                      "On a cold morning let the arms do slow, light work for ten minutes, then check again. If it stays, call Fullshift" if harder else
                      "On a hot day that is all right. If it stays, call Fullshift"))
        found = {key: value for key, value in found.items() if key.rpartition(".")[2] not in ("drag", "behind", "play") or key.split(".")[1] == "7"}
    for kind in dict.fromkeys(key.rpartition(".")[2] for key in found):
        words, _, _, do = KINDS[kind]
        keys = [key for key in found if key.rpartition(".")[2] == kind]
        if kind in ("tint", "alone"):  # each camera is compared with the others, so one odd one makes all of them odd
            keys = [max(keys, key=lambda key: abs(found[key][0] - found[key][1]))]
        for key in keys:
            what = key.rpartition(".")[0]
            if kind == "tint" and what + ".veil" in found:
                continue  # dust is pale, and that is said already
            text = words.format(what=called(what), side=what.partition(".")[2], more="more" if found[key][0] > found[key][1] else "less", now=found[key][0], usual=found[key][1])
            lines.append((text[0].upper() + text[1:], do))
    return lines


# ---------------------------------------------------------------- what the arms tell

def _name(k, each):
    """What one value of a pose is called: 7 is always the gripper, and the seventh joint of an arm that has one is 8."""
    at = k % each + 1
    return f"{SIDES[k // each]}.{7 if at == each else 8 if at == 7 else at}"


def felt(samples, wide):
    """Plain numbers from what the arms did. `samples` are (time, pose, order, motors): the values that `station.pair` knows,
    twice, and for each motor (angle, newton metres, degrees Celsius), or None. `wide` is how far a hand opens, in mm."""
    n = {}
    each = len(samples[0][1]) // 2 if samples else 0
    for k in range(2 * each):
        name, hand = _name(k, each), k % each == each - 1
        mine = [(s[0], s[3][k]) for s in samples if s[3] and s[3][k]]
        way = work = 0.0
        for (t, (a, pull, _)), (u, (b, pull2, _)) in zip(mine, mine[1:]):
            if abs(b - a) > 0.02 * (u - t):  # what is less is only the grain of the reading
                way, work = way + abs(b - a), work + (b - a) * (pull + pull2) / 2
        if way > (3 if hand else 0.25):
            n[name + ".drag"] = work / way  # there and back again, so that lifting and lowering cancel out
        if mine and mine[-1][1][2]:
            others = [s[-1] for j in range(k - k % each, k - k % each + each) if j != k for s in [samples[-1][3][j]] if s]
            n[name + ".heat"] = mine[-1][1][2] - statistics.median(others) if others else 0.0
        rests = _rests(samples, k)
        if not hand:
            if len(rests) > 1:
                n[name + ".behind"] = max(math.degrees(abs(samples[j][1][k] - samples[j][2][k])) for _, j in rests)
            continue
        n.update({f"{name}.{kind}": value for kind, value in _grips(samples, k, rests, wide).items()})
    return n


def degrees(samples):
    """How warm each motor is at the end, by its name."""
    last = samples[-1][3] if samples else None
    return {_name(k, len(last) // 2): one[2] for k, one in enumerate(last or ()) if one and one[2]}


def stands_still(rows, tries=5):
    """A motor whose temperature has not changed at all, while every other one of its arm climbed or fell."""
    rows, found = [one["degrees"] for one in rows[-tries:] if one.get("degrees")], []
    if len(rows) < tries:
        return found
    ways = {name: max(one.get(name, 0) for one in rows) - min(one.get(name, 0) for one in rows) for name in rows[-1]}
    for name, way in ways.items():
        others = [other for key, other in ways.items() if key != name and key[:4] == name[:4]]
        if not way and others and min(others) >= 4:
            found.append(f"The temperature of {called(name)} has stood at {rows[-1][name]:.0f} degrees for {tries} tries, while its neighbours changed by {min(others):.0f} and more. Station cannot see "
                         "whether it gets too hot: call Fullshift")
    return found


def _rests(samples, k, least=0.35):
    """The stretches, as (first, last) sample, in which this joint was told to stay where it is."""
    found, first = [], 0
    for j in range(1, len(samples) + 1):
        if j == len(samples) or abs(samples[j][2][k] - samples[first][2][k]) > 1e-3:
            if samples[j - 1][0] - samples[first][0] >= least:
                found.append((first, j - 1))
            first = j
    return found


def _grips(samples, k, rests, wide):
    """What a hand closed on: how wide it was, with what force, how often on nothing, and how often its width changed by itself."""
    held, force, empty, slips = [], [], 0, 0
    stretched = [samples[last][1][k] * wide for _, last in rests[1:] if samples[last][2][k] > 0.95]
    for (_, before), (first, last) in zip(rests, rests[1:]):
        order = samples[last][2][k]
        settled = next((j for j in range(first, last + 1) if samples[j][0] - samples[first][0] >= 0.5), last)
        slips += abs(samples[last][1][k] - samples[settled][1][k]) * wide > 4
        if order < samples[before][2][k] - 0.05:  # it was told to close
            if (samples[settled][1][k] - order) * wide > 2:  # as `station.agent` decides whether it holds something
                held.append(samples[settled][1][k] * wide)
                if samples[settled][3] and samples[settled][3][k]:
                    force.append(abs(samples[settled][3][k][1]))
            else:
                empty += 1
    found = dict(open=min(stretched, default=None), wide=statistics.median(held) if held else None, force=statistics.median(force) if force else None)
    return {**({"empty": empty, "slips": slips} if len(rests) > 1 else {}), **{kind: value for kind, value in found.items() if value is not None}}


# ---------------------------------------------------------------- what the cameras show

def compare(now, first, moved=None, skip=None):
    """One picture against that camera's picture of the first day, all as JPEG bytes. In percent of then:

    light    how bright it is, and `red`, `blue` how its colours lean
    veil     how bright its darkest places are, in percent of its brightest ones: dust, fog and grease make black grey, less light does not
    sharp    how much of what can be seen is fine detail
    shifts   {what: (pixels right, down)}, by which what stands still ("") has moved. `moved` = {side: a picture of the first day with
             only this arm moved a little} tells which part of the picture is that arm, and adds {side: ...} for each of them.
             None is what was not recognised. `skip` tells which points of the picture ((right, down), ...) are no part of what stands still
    spread   over which part of the picture the places are spread that say how far it has moved
    """
    import cv2
    import numpy as np

    a, b = (cv2.imdecode(np.frombuffer(one, np.uint8), cv2.IMREAD_COLOR) for one in (first, now))
    if a is None or b is None or a.shape != b.shape:
        return {}
    grey, grey2 = (cv2.cvtColor(one, cv2.COLOR_BGR2GRAY) for one in (a, b))
    shifts, warp, spread = _shifts(cv2, np, grey, grey2, {side: cv2.imdecode(np.frombuffer(one, np.uint8), cv2.IMREAD_GRAYSCALE) for side, one in (moved or {}).items()}, skip)
    if warp is not None:  # the same places are compared from here on
        b = cv2.warpAffine(b, warp, (a.shape[1], a.shape[0]), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
        grey2 = cv2.cvtColor(b, cv2.COLOR_BGR2GRAY)
    then, today = _cells(np, a).mean(axis=2) + 1, _cells(np, b).mean(axis=2) + 1  # rows, columns, colours
    light = float(np.median(today.mean(axis=2) / then.mean(axis=2)))
    red, blue = (float(np.median(today[:, :, c] / then[:, :, c])) / light for c in (2, 0))
    dark = np.sort((today / np.percentile(today, 95, axis=(0, 1))).min(axis=2), axis=None)  # each colour against its own brightest, or a lamp counts
    veil = 100 * float(dark[: len(dark) // 33 + 1].mean())
    (fine, rough), (fine2, rough2) = (_grain(cv2, np, one) for one in (grey, grey2))
    edges = rough >= max(np.percentile(rough, 60), 3)  # only where there was something to see
    sharp = float(np.median(fine2[edges] / np.maximum(rough2[edges], 0.5) / (fine[edges] / rough[edges]))) if edges.any() else 1.0
    return dict(wide=a.shape[1], light=100 * light, red=100 * red, blue=100 * blue, veil=veil, sharp=100 * sharp, shifts=shifts, spread=spread)


def _cells(np, picture, size=16):
    picture = picture.reshape(*picture.shape[:2], -1).astype(np.float32)
    tall, wide = (v // size for v in picture.shape[:2])
    return picture[: tall * size, : wide * size].reshape(tall, size, wide, size, -1).swapaxes(1, 2).reshape(tall, wide, size * size, -1)


def _grain(cv2, np, grey):
    """Of each small square: how much fine detail it has, and how much contrast in all."""
    raw, soft = (_cells(np, one)[:, :, :, 0] for one in (grey, cv2.GaussianBlur(grey, (0, 0), 1.5)))
    return np.sqrt(((raw - soft) ** 2).mean(axis=2)), raw.std(axis=2)


def _shifts(cv2, np, first, now, moved, skip=None):
    """How far each thing has moved from one grey picture to another. Other light, shadows and what else was moved are outvoted."""
    a, b, *others = (_even(cv2, np, one) for one in (first, now, *moved.values()))
    points = cv2.goodFeaturesToTrack(a, 600, 0.008, 5, mask=(_spread(cv2, np, first)[1] > 3).astype(np.uint8))  # not the grain of an empty table
    if points is None or len(points) < 12:
        return dict.fromkeys(("", *moved)), None, 0.0
    there = _track(cv2, np, a, b, points)
    still, found = np.ones(len(points), bool) if skip is None else ~skip(points[:, 0]), {}
    for side, other in zip(moved, others):
        mine = _changed(cv2, np, a, other, points)
        found[side], still = _agree(cv2, np, points, there, mine)[0], still & ~mine
    found[""], warp, *at = _agree(cv2, np, points, there, still, aslant=True)
    spread = max(np.ptp(np.percentile(at[0], [5, 95], axis=0), axis=0) / first.shape[::-1]) if at else 0.0
    return found, warp, float(spread)


def _track(cv2, np, a, b, points):
    """Where each point of `a` is in `b`, or not a number. Going back from there has to end where it began."""
    look = dict(winSize=(21, 21), maxLevel=4, criteria=(3, 30, 0.01))
    there, good, _ = cv2.calcOpticalFlowPyrLK(a, b, points, None, **look)
    back, good2, _ = cv2.calcOpticalFlowPyrLK(b, a, there, None, **look)
    there[(good.ravel() == 0) | (good2.ravel() == 0) | (np.abs(back - points).max(axis=(1, 2)) > 0.7)] = np.nan
    return there


def _changed(cv2, np, a, other, points):
    """Which points look different in the other picture at the same place."""
    off = cv2.GaussianBlur(np.abs(a.astype(np.float32) - other.astype(np.float32)), (0, 0), 2.5)
    x, y = points[:, 0].round().astype(int).T
    return off[y.clip(0, a.shape[0] - 1), x.clip(0, a.shape[1] - 1)] > 14


def _agree(cv2, np, points, there, chosen, aslant=False):
    """By how much these points have moved, if enough of them agree: ((right, down) of the one that moved furthest, the whole change).
    `aslant`: a table that is seen from another angle moves less far away than near by."""
    sure = chosen & ~np.isnan(there).any(axis=(1, 2))
    if sure.sum() < 10:
        return None, None
    warp, votes = cv2.estimateAffinePartial2D(points[sure], there[sure], method=cv2.RANSAC, ransacReprojThreshold=1.2, maxIters=4000, confidence=0.999)
    for near_by in (1.0, 2.0) if aslant else ():  # pixels. The wider one only where a camera was moved so far that nothing fits the other
        plane, near = cv2.findHomography(points[sure], there[sure], cv2.RANSAC, near_by, maxIters=4000, confidence=0.999)
        if plane is None or near.sum() < max(10, 0.35 * sure.sum()):
            continue
        seen = np.c_[points[sure][:, 0], np.ones(sure.sum())][near.ravel() == 1]
        to = seen @ plane.T
        at, way = seen[:, :2], to[:, :2] / to[:, 2:] - seen[:, :2]
        warp = cv2.estimateAffinePartial2D(at.astype(np.float32).copy(), (at + way).astype(np.float32), method=cv2.LMEDS)[0]
        return tuple(map(float, way[np.argsort(np.linalg.norm(way, axis=1))[len(at) // 2]])), warp, at
    if warp is None or votes.sum() < max(8, 0.35 * sure.sum()) or abs(math.hypot(warp[0, 0], warp[1, 0]) - 1) > 0.1:
        return None, None
    at = points[sure][votes.ravel() == 1][:, 0]
    way = at @ (warp[:, :2] - np.eye(2)).T + warp[:, 2]
    far = np.linalg.norm(way, axis=1)
    return tuple(map(float, way[np.argsort(far)[int(0.9 * (len(far) - 1))]])), warp, at


def _even(cv2, np, grey):
    """The picture without its light: what is brighter or darker than its surroundings."""
    lean, spread = _spread(cv2, np, grey)
    return np.clip(128 + 45 * lean / (spread + 4), 0, 255).astype(np.uint8)


def _spread(cv2, np, grey):
    """How much brighter each place is than its surroundings, and how different those are in themselves."""
    grey = cv2.GaussianBlur(grey, (0, 0), 1.0).astype(np.float32)
    lean = grey - cv2.GaussianBlur(grey, (0, 0), 12)
    return lean, np.sqrt(cv2.GaussianBlur(lean**2, (0, 0), 12))


# ---------------------------------------------------------------- one robot

class Health:
    """Watches one robot (`station.robot.Robot`). What fails in here is left out and never stops the robot from working."""

    def __init__(self, robot):
        self.robot, self.pictures, self.file = robot, robot.home / "health", robot.home / "health.jsonl"
        self.kept = read_json(robot.home / "health.json") or {}  # the day on which the guard was seen to work, and of the last check
        rows = read_lines(self.file)
        self.rows = rows[max((k + 1 for k, row in enumerate(rows) if row.get("kind") == "usual"), default=0) :]
        if len(rows) > MANY:
            self._shorten()
        self.lines = [tuple(one) for one in self.kept.get("lines") or ()] if self.kept.get("checked") == today() else []  # of the check
        self.different, self.notes, self.moved = [], [], []  # of the tries, of what was before this start, of the cameras
        self.shifted = False
        self.busy, self.on, self.shut, self.since, self.cut, self.power = False, None, True, 0.0, None, -1e9
        with contextlib.suppress(Exception):
            self.notes = self._before(rows)
        self.sums = None
        self._row(kind="up")
        threading.Thread(target=self._listen, name="health", daemon=True).start()

    def state(self, tries):
        """For the page. `tries` are the last ones, with what people said of them."""
        guard, lines = self.before_start(), self.lines
        if guard and guard != LIVE:  # this counts until the guard was seen to work, whatever becomes of the other lines
            lines = [(guard.removesuffix(f". {SHUT}."), SHUT), *lines]
        checked = self.kept.get("checked") == today() and self.kept.get("lines") is not None and not self.busy
        return dict(busy=self.busy, checked=checked, guard=self.live(), lines=[dict(what=what, do=do) for what, do in lines],
                    different=[one.rstrip(".") for one in self.moved] + self.notes + self.different + worse(tries))

    def before_start(self):
        """Why no try may start, or None. Only one thing stops the work here: a check found that nobody has seen the guard work."""
        return self.kept.get("guardless")

    def live(self):
        """The worse kind of it: the guard was seen not to cut the power."""
        return LIVE if self.before_start() == LIVE else None

    def look(self):
        """Somebody pressed Start. What is wrong with the cameras by now: raises Trouble when no try may start, else returns what is worth
        a word. It takes a third of a second."""
        found, tables = [], None
        try:
            found, tables = placed.look(self.robot, self.kept.get("tables", {}), self.pictures)
        except Exception as problem:  # an error in here is no news of the cameras
            print(f"The look at the cameras failed ({type(problem).__name__}: {problem}).", flush=True)
        if tables is not None and tables != self.kept.get("tables"):
            self._keep(tables=tables)
        self.moved = [f"{what}. {do}" for what, do, _ in found]
        stop = [f"{what}. {do}" for what, do, stop in found if stop]
        self.shifted = bool(stop) and all(do.startswith(placed.STANDS) for _, do, stop in found if stop)  # nothing but a camera or the table in another place
        if stop:
            raise Trouble(" ".join(stop[:2]))
        return self.moved

    def measured(self, view, picture):
        """Somebody has just shown where this camera stands. From now on this picture tells whether it still stands there."""
        with contextlib.suppress(OSError):
            for side in SIDES:
                (self.pictures / f"{view}-{side}.jpg").unlink(missing_ok=True)
            write_bytes(self.pictures / f"{view}.jpg", picture)
            self._keep(stood={**self.kept.get("stood", {}), view: _stood(self.robot.eyes, view)}, lay={**self.kept.get("lay", {}), view: list(self.robot.pair.measured())})

    def usual(self):
        """A person says that it is right as it is now. From here on it is compared with what comes."""
        self._row(kind="usual")
        self.rows, self.lines, self.different, self.notes, self.moved = [], [], [], [], []
        self._keep(tables={}, **({"lines": None} if self.kept.get("lines") else {}))  # "All fine" is for the next check to say
        with contextlib.suppress(Exception):
            self._keep(tables=placed.look(self.robot, {}, self.pictures, accept=True)[1])
        shutil.rmtree(self.pictures, ignore_errors=True)

    # ------------------------------------------------------------ listening

    def _listen(self):
        """Hears the motors, the cameras and the guard's wire. It never sends anything."""
        last = time.monotonic()
        while not self.robot.over.wait(BEAT):
            now = time.monotonic()
            late, last = now - last - BEAT, now
            with contextlib.suppress(Exception):  # an arm that does not answer is the business of `station.pair`
                self._guard(now)
            with contextlib.suppress(Exception):
                if self.on:
                    self._hear(self.on, now, late)

    def _hear(self, on, now, late):
        pair, robot = self.robot.pair, self.robot
        on["late"] = max(on["late"], late)
        for view, shot in dict(getattr(robot.eyes, "newest", {})).items():
            if shot[0] != on["last"].get(view):
                on["last"][view], on["new"][view] = shot[0], on["new"].get(view, 0) + 1
        pose, order = pair.measured(), pair.target
        old = on["samples"][-1] if on["samples"] else None
        if old and now - old[0] < 0.3 and old[2] == order and max(abs(a - b) for a, b in zip(old[1], pose)) < 1e-3:
            return  # nothing moves
        motors = [one for arm in robot.arms for one in (_feel(arm) or [None] * (pair.row.joints + 1))]
        on["samples"].append((now, pose, order, motors if any(motors) else None))

    def _guard(self, now):
        """The guard's wire has worked on a day on which it opened and the arms lost their power by that."""
        shut = self.robot.interlock() is True
        if shut != self.shut:
            self.shut, self.since, self.cut = shut, now, None
        if shut:
            self.power = now if any(arm.state() == "responding" for arm in self.robot.arms) else self.power  # when they had some last
            return
        if getattr(self.robot.interlock, "code", str)() == "stop-button":
            self.power = -1e9  # the button takes it away too, and that says nothing of the guard
        if self.cut is not None or now - self.since < 1:
            return
        arms = [arm for arm in self.robot.arms if _feel(arm)]
        if not arms:
            return
        self.cut = not any(arm.state() == "responding" for arm in arms)
        if not self.cut:
            self._keep(guardless=LIVE)
        elif self.since - self.power <= 1:  # arms that were dead before prove nothing
            self._keep(guard=today(), guardless=None)

    # ------------------------------------------------------------ every try

    def begin(self):
        """A try or a check begins. The arms still rest."""
        with contextlib.suppress(Exception):
            self.on = dict(samples=[], late=0.0, last={}, new={}, at=time.monotonic(), pictures=self._peek(), blind=self._blind(), pose=self.robot.pair.measured())

    def end(self, row, events):
        """It is over. The sums are done aside, while the robot goes on."""
        on, self.on, self.notes = self.on, None, []
        if on:
            with contextlib.suppress(Exception):  # the program has laid the arms down itself now, so they lie as they always will. That is the picture to keep
                on["rest"] = None if row.get("fault") else (self._peek(), self.robot.pair.measured())
            sums = threading.Thread(target=self._after, args=(on, dict(row), list(events)), name="health-try", daemon=True)
            sums.start()
            self.sums = sums  # `quit` waits for it, so only once it runs

    def _after(self, on, row, events):
        with contextlib.suppress(Exception):
            n = {**self._numbers(on), ".seconds": row["seconds"], ".refused": sum(e["kind"] == "answer" and bool(e.get("wrong")) for e in events)}
            waits = [b["at"] - a["at"] for a, b in zip(events, events[1:]) if a["kind"] == "answer" and b["kind"] != "answer"]
            if waits:
                n[".answers"] = statistics.median(waits)
            job, ai = (hashlib.sha256(str(words).encode()).hexdigest()[:8] for words in (self.robot.job.read()["do"], row.get("ai")))
            whole = row.get("ended") == "finished" and not row.get("fault")  # one that was cut short is not like the others
            self._row(kind="try" if whole else "cut", id=row["id"], at=row["at"], job=job, ai=ai, n=n, degrees=degrees(on["samples"]), fault=row.get("fault"))
            tries = [one for one in self.rows if one["kind"] == "try"]
            self.different = [f"{what}. {do}" for what, do in tell(different(tries), n)] + stands_still(tries) + again(self.rows)

    def _numbers(self, on):
        """Everything that was heard and seen from `begin` on: {"left.2.drag": 0.4, "above.veil": 14.0, ...}."""
        seconds = max(time.monotonic() - on["at"], 1)
        n = {**felt(on["samples"], self.robot.reach.opening * 1000), ".late": on["late"], **on["blind"]}
        n.update({f"{view}.rate": min(count / seconds, 15) for view, count in on["new"].items()})  # what is faster than that is never needed
        for side, arm in zip(SIDES, self.robot.arms):
            volts = getattr(arm, "volts", lambda: None)()  # YAMs do not tell
            if volts:
                n[f"{side}.volts"] = volts
        with contextlib.suppress(ImportError):  # without OpenCV no picture is compared
            n.update(self._seen(on["pictures"], pose=on["pose"], rest=on.get("rest")))
        return {key: round(value, 3) for key, value in n.items() if value is not None}

    # ------------------------------------------------------------ pictures

    def _peek(self):
        found = {}
        for view in self.robot.eyes.views:
            with contextlib.suppress(Exception):
                found[view] = self.robot.eyes.peek(view)
        return found

    def _blind(self):
        shots = dict(getattr(self.robot.eyes, "newest", {}))
        return {f"{view}.blind": 100 * float((shot[2] <= 0).mean()) for view, shot in shots.items() if shot[2] is not None}

    def _seen(self, pictures, moved=None, pose=(), rest=None):
        """These pictures of the resting arms against those of the first day. `moved` are those with one arm lifted, by its side. `pose` is how
        the arms lay in them, and `rest` better pictures for a first day, with their pose."""
        seen, n = {}, {}
        for view, picture in pictures.items():
            path = self.pictures / f"{view}.jpg"
            stood = _stood(self.robot.eyes, view)
            if not path.is_file() or moved and not (self.pictures / f"{view}-left.jpg").is_file() or self.kept.get("stood", {}).get(view) != stood:
                new, lay = (rest[0].get(view, picture), rest[1]) if rest and not moved else (picture, pose)
                write_bytes(path, new)  # the first day, or the camera was measured anew
                for side in SIDES:
                    (self.pictures / f"{view}-{side}.jpg").unlink(missing_ok=True)
                    if moved and view in moved.get(side, {}):
                        write_bytes(self.pictures / f"{view}-{side}.jpg", moved[side][view])
                self._keep(stood={**self.kept.get("stood", {}), view: stood}, lay={**self.kept.get("lay", {}), view: list(lay)})
            lifted = {side: file.read_bytes() for side in SIDES for file in [self.pictures / f"{view}-{side}.jpg"] if file.is_file() and not _on(self.robot.eyes, view)}
            found = compare(picture, path.read_bytes(), lifted, None if _on(self.robot.eyes, view) else placed.arms(self.robot, view, pose))
            if found:
                seen[view] = found
        for view, found in seen.items():
            n[view + ".veil"], n[view + ".sharp"] = found["veil"], found["sharp"]
            others = [one for name, one in seen.items() if name != view]
            if others:
                n[view + ".alone"] = 100 * found["light"] / max(statistics.median(one["light"] for one in others), 1)
            n[view + ".tint"] = max(abs(found[c] - (statistics.median(one[c] for one in others) if others else 100)) for c in ("red", "blue"))
            if _on(self.robot.eyes, view):
                continue  # nobody folds an arm twice at the same place, so its picture always differs. `station.placed` goes by the table instead
            n[view + ".lost"] = sum(shift is None for shift in found["shifts"].values())
            for what, shift in found["shifts"].items():
                if not what and found["spread"] < placed.WIDE:
                    continue  # one tray that was pushed is no camera that was
                far = None if shift is None else self._millimetres(view, shift)
                if shift is not None and far is None and not what:
                    n[view + ".shift"] = 100 * math.hypot(*shift) / found["wide"]
                elif shift is not None:
                    n[f"{view}.{what}.arms" if what else view + ".moved"] = far
        return n

    def _millimetres(self, view, shift):
        """How far this many pixels are on the table, by a camera that knows where it stands, or None."""
        eyes = self.robot.eyes
        with contextlib.suppress(Exception):
            if view in getattr(eyes, "newest", {}) and not _on(eyes, view) and eyes.tells(view):
                eyes.look()
                tall, wide = eyes.newest[view][1].shape[:2]
                ways = []
                for x, y in ((wide * a, tall * b) for a in (0.35, 0.5, 0.65) for b in (0.4, 0.6)):
                    a, b = eyes.spot(view, x, y), eyes.spot(view, x + 20, y)
                    if a and b:
                        ways.append(math.dist(a, b) * 1000 / 20)
                return statistics.median(ways) * math.hypot(*shift) if ways else None
        return None

    # ------------------------------------------------------------ the check

    def check(self):
        """Somebody at the robot starts the day: the guard is shut, and the arms rest."""
        robot = self.robot
        with robot.lock:
            robot.bell.check()
            robot.desk.check()  # what keeps a try from starting keeps the arms still here too
            if robot.phase != "ready" or not robot.pair:
                raise Trouble("The arms are not ready.")
            if robot._heat() > robot.batch.warm:
                raise Trouble(f"The motors are still warm: {robot._heat():.0f} degrees. Give them a few minutes.")
            if self.live():
                raise Trouble(LIVE)
            if robot.cell and setups.unmeasured(robot.cell):
                raise Trouble("First check the sizes of this robot with a ruler.")
            name = "check-" + robot._name()
            if not robot.pair.start("check", name, LEASE):
                why = robot.pair.fault or robot.pair.reason or "The arms did not start."
                if robot.pair.fault:
                    robot.ready()
                raise Trouble(why)
            robot.phase, robot.stopped, robot.through = "back", threading.Event(), threading.Event()
            self.busy, self.lines = True, []
        threading.Thread(target=robot._renew, args=(name,), daemon=True).start()
        threading.Thread(target=self._check, args=(name,), name="check", daemon=True).start()

    def _check(self, name):
        robot, lines, far, code = self.robot, [], [], None
        away = threading.Thread(target=lambda: far.extend(self._outside()), daemon=True)
        away.start()
        try:
            hands = agent.Hands(robot.pair, robot.reach, robot.eyes, name, robot.job, table=robot.table)
            self.begin()
            on = self.on
            play, moved, swapped = self._moves(hands, on["pictures"])
            if not robot.pair.done(name):
                raise ValueError("The arms did not reach their start pose.")
            self.on = None
            n = {**self._numbers(dict(on, pictures={})), **play}
            with contextlib.suppress(ImportError):
                n.update({key: round(value, 3) for key, value in self._seen(on["pictures"], moved, pose=on["pose"]).items() if value is not None})
            rested = all(time.time() - row["at"] > REST for row in self.rows if row["kind"] in ("try", "cut"))
            if not rested:  # warm motors say nothing in the middle of the day
                n = {key: value for key, value in n.items() if not key.endswith(".heat")}
            lines += swapped + self._plain(n, degrees(on["samples"]) if rested else {})
            before = [one for one in self.rows if one["kind"] == "check"]
            lines += tell(different([*before, dict(n=n)], CHECKS, 1), n)
            self._row(kind="check", at=time.time(), n=n)
        except (Held, ValueError) as problem:
            code = "not-home"
            lines.append((f"The check ended before its end. {problem}", "Look from outside what holds the arm. Then bring the arms back, and check again"))
        except Exception as problem:  # an error in here is no news of the robot
            code = "program"
            print(f"The check failed ({type(problem).__name__}: {problem}).", flush=True)
            lines.append(("The check itself failed", "Bring the arms back. You can work without it. Tell Fullshift"))
        with robot.lock:  # at once: whoever pressed Stop may already have gone on, and nobody waits for the internet to do so
            self.busy = False
            if robot.returned(name, code=code):
                self.on = None
        with contextlib.suppress(Exception):
            self._guarded()
        self.lines = lines
        away.join(12)
        if self.lines is lines:  # nobody has begun another check meanwhile
            self._found(lines + far)

    def _found(self, lines):
        """What the page says of this check, also after a new start of the program."""
        self.lines = lines
        self._keep(checked=today(), lines=lines)

    def _moves(self, hands, rest):
        """One small slow movement of each joint, there and back, and each hand once shut and open again."""
        pair, reach = hands.pair, hands.reach
        home, arms, each = list(pair.commanded(hands.attempt)), (0,) if reach.one else (0, 1), pair.row.joints + 1
        play, moved, lines = {}, {}, []

        def to(places):  # `places` = {(arm, joint): how far from the start pose}
            pose = list(home)
            for (arm, joint), by in places.items():
                pose[each * arm + joint] += by
            return pose

        def go(start, end, seconds):
            rows = reach.timed(start, [end], seconds, agent.RATE, 0.015) + [end] * 15  # and half a second of standing still
            hands._play([[min(max(x, low), high) for x, (low, high) in zip(row, pair.limits)] for row in rows], listen=False, blind=True)

        def free(places):
            pose = to(places)
            return all(reach.range[arm][joint][0] <= pose[each * arm + joint] <= reach.range[arm][joint][1] for arm, joint in places) and not hands._blocked(
                home, reach.timed(home, [pose], 0.2, agent.RATE, 0.05))

        for joint in range(pair.row.joints):
            by = {arm: next((d for d in NUDGES if free({(arm, joint): d})), None) for arm in arms}
            ways = {(arm, joint): d for arm, d in by.items() if d}
            for places in ([{key: d} for key, d in ways.items()] if joint < 3 or not ways or not free(ways) else [ways]):
                out = to(places)
                go(home, out, 0.9)
                (arm, _), d = next(iter(places.items()))
                if joint == 0:  # the arms one after the other: whose camera moves, and which part of a picture is which arm
                    moved[SIDES[arm]] = self._peek()
                if joint < 3:
                    half = to({(arm, joint): d / 2})
                    go(out, half, 0.5)
                    one = self._peek()
                    go(half, home, 0.5)
                    go(home, half, 0.5)
                    off = _beside(one, self._peek(), rest, SIDES[arm], self.robot.eyes)
                    if off is not None:
                        play[f"{SIDES[arm]}.{joint + 1}.play"] = off
                    go(half, home, 0.5)
                else:
                    go(out, home, 0.9)
        shut = list(home)
        for arm in arms:
            shut[pair.row.grippers[arm]] = 0.0
        go(home, shut, 0.8)
        go(shut, home, 0.8)
        if len(moved) == 2 and _swapped(rest, moved, self.robot.eyes):
            lines.append(("When the left arm moves, the camera on the right hand sees it", "The cables of the arms or of the cameras are swapped. Do not start, and call Fullshift"))
        return play, moved, lines

    def _plain(self, n, warm):
        """What is wrong without any day before to compare it with."""
        lines = []
        for key, value in n.items():
            what, _, kind = key.rpartition(".")
            name = called(what).capitalize()
            if kind == "behind" and value > 4:
                lines.append((f"{name} does not get where it is told: {value:.0f} degrees are missing", KINDS["behind"][3]))
            if kind == "empty" and not value:
                lines.append((f"{name} does not close: {n.get(what + '.wide', 0):.0f} mm stay open", "Look between its fingers, take out what is there and check again"))
            if kind == "open" and value < 0.9 * self.robot.reach.opening * 1000:
                lines.append((f"{name} opens only {value:.0f} mm", KINDS["open"][3]))
        lines += [(f"{called(name).capitalize()} is warm before work, {heat:.0f} degrees", "Wait until it has cooled down. If it stays warm at rest, call Fullshift")
                  for name, heat in warm.items() if heat > WARM]
        return lines

    def _outside(self):
        """The computer, the network, the Office and the AI's computer. Asking them costs nothing: no question goes to the AI."""
        robot, lines = self.robot, []
        left = shutil.disk_usage(robot.home).free
        if left < FULL:
            lines.append((f"The disk of this computer is nearly full, {left / 1e9:.1f} GB are left", "Call Fullshift"))
        last = max((one.get("at") or 0 for one in robot.tries()), default=0)
        if time.time() < last - 60 or time.localtime(time.time()).tm_year < 2026:
            lines.append((f"The clock of this computer is wrong. It says {time.strftime('%d %B %Y, %H:%M', time.localtime(time.time()))}", "Set it, or connect the computer to the internet for some minutes"))
        if robot.practice or robot.fixed:
            return lines
        office = brains.linked(robot.home) and not brains.ask_office(robot.home, robot.phase, robot.tries())
        ai = not _answers((read_json(robot.home / brains.FILE) or {}).get("url"))
        if office and ai:
            lines.append(("The internet is gone: neither Fullshift nor the AI can be reached", "Look at the network box and its cable"))
        elif office or ai:
            lines.append((f"{'Fullshift' if office else 'The AI'} cannot be reached. The internet itself works", "Wait some minutes and check again. If it stays like this, call Fullshift"))
        return lines

    def _guarded(self):
        """The guard's wire has to have opened, and the arms to have lost their power, on the last day of work or since."""
        if self.live() or not any(_feel(arm) for arm in self.robot.arms):
            return  # it is worse, or nothing here has power
        seen, last = self.kept.get("guard"), self.kept.get("checked")
        if not seen or seen < ((self.kept.get("day") if last == today() else last) or ""):
            self._keep(guardless=f"Station has not seen the guard's switch work {'since ' + seen if seen else 'yet'}. {SHUT}.")

    # ------------------------------------------------------------ keeping

    def _before(self, rows):
        """What was left behind when the program ended: a try without an end, and starts that did not work."""
        notes, folders = [], sorted(f for f in (self.robot.home / "tries").glob("*") if (f / "steps.jsonl").is_file())
        if folders and not (folders[-1] / "try.json").is_file():
            at = folders[-1].stat().st_mtime
            notes.append(f"The program ended in the middle of a try, on {time.strftime('%d %B at %H:%M', time.localtime(at))}. Look what lies half done before you start")
        started = 0
        for row in rows:
            started = started + 1 if row["kind"] == "start" else 0 if row["kind"] == "up" else started
        if started > 1:
            notes.append(f"The program had to be started {started} times until the arms answered. Look at their plugs. If it comes again, call Fullshift")
        return notes

    def _shorten(self):
        """Keep the first rows of each job and the last thousand."""
        count, kept = {}, []
        for k, row in enumerate(self.rows):
            job = row["kind"], row.get("job")
            count[job] = count.get(job, 0) + 1
            if count[job] <= FIRST or k >= len(self.rows) - 1000:
                kept.append(row)
        self.rows = kept
        with contextlib.suppress(OSError, ValueError):
            write_bytes(self.file, "".join(json.dumps(row) + "\n" for row in kept).encode())

    def _row(self, **row):
        with contextlib.suppress(OSError, ValueError):  # a full disk is no reason to stop
            add_line(self.file, row)
        self.rows.append(row)

    def _keep(self, **change):
        if change.get("checked") and self.kept.get("checked") != change["checked"]:
            change["day"] = self.kept.get("checked")  # the day of the check before
        self.kept = {**self.kept, **change}
        with contextlib.suppress(OSError, ValueError):
            write_json(self.robot.home / "health.json", self.kept)


def today():
    return time.strftime("%Y-%m-%d", time.localtime(time.time()))


def began(folder):
    """The program of a real robot starts. Whether the arms answer is seen later."""
    with contextlib.suppress(OSError, ValueError):
        add_line(Path(folder) / "health.jsonl", dict(kind="start", at=time.time()))


def _feel(arm):
    """What the seven motors of this arm report: (angle, newton metres, degrees Celsius) of each, or None."""
    return arm.feel() if hasattr(arm, "feel") else None


def _on(eyes, view):
    """The hand that this camera is on, or None."""
    return getattr(eyes, "cameras", {"wrist": {"on": "left"}, "wrist2": {"on": "right"}}).get(view, {}).get("on")


def _stood(eyes, view):
    """Something short that changes when this camera is measured anew."""
    return hashlib.sha256(json.dumps(getattr(eyes, "cameras", {}).get(view, {}).get("measured")).encode()).hexdigest()[:8]


def _beside(one, other, rest, side, eyes):
    """How many pixels an arm stands beside itself when it has come to the same place from the other side, by the camera that sees it best."""
    found = []
    with contextlib.suppress(ImportError):
        for view in one.keys() & other.keys() & rest.keys():
            on = _on(eyes, view)
            if on in (None, side):
                shifts = compare(other[view], one[view], None if on else {side: rest[view]}).get("shifts", {})
                shift = shifts.get("" if on else side)
                found += [math.hypot(*shift)] if shift else []
    return max(found, default=None)


def _swapped(rest, moved, eyes):
    """Whether the camera on the other hand moves with this arm."""
    views = {_on(eyes, view): view for view in rest if _on(eyes, view)}
    if len(views) < 2:
        return False
    from PIL import Image, ImageChops, ImageStat

    def change(side, view):
        a, b = (Image.open(io.BytesIO(one[view])).convert("L").resize((160, 120)) for one in (rest, moved[side]))
        return ImageStat.Stat(ImageChops.difference(a, b)).mean[0]
    return all(change(side, views[other]) > 2 * change(side, views[side]) + 2 for side, other in (SIDES, SIDES[::-1]))


def _answers(url):
    """Whether the AI's computer answers at all, whatever it says. It is told no key."""
    parts = urlsplit(url or "")
    with contextlib.suppress(OSError, ValueError):
        if parts.scheme in ("http", "https"):
            try:
                brains._open(urllib.request.Request(url, method="HEAD"), 5).close()
            except urllib.error.HTTPError as problem:
                problem.close()
            return True
        if parts.hostname:
            socket.create_connection((parts.hostname, parts.port or 443), 5).close()
            return True
    return not url


def again(rows):
    """The same reason for a hold more than once in a day. What a person pressed or opened is no trouble."""
    held = [row for row in rows if row.get("fault") and not row["fault"].startswith(("Somebody", "The guard", "The stop button", "The AI that watches along")) and time.time() - row["at"] < 16 * 3600]
    count = sum(row["fault"] == held[-1]["fault"] for row in held) if held else 0
    return [f"On hold for the same reason {count} times today. Put that right before you go on, or call Fullshift. It was: {held[-1]['fault']}"] if count > 1 else []


def worse(tries):
    """Whether the last tries went wrong more often than the ones before, by what people said of them."""
    said = [row["right"] for row in tries if type(row.get("right")) is bool]
    now, before = said[-8:], said[:-8]
    if len(before) < 6 or now.count(False) < len(now) * before.count(False) / len(before) + 3:
        return []
    return [f"Of the last {len(now)} tries {now.count(True)} were right. Before that it was {before.count(True)} of {len(before)}. Look what has changed, or call Fullshift"]
