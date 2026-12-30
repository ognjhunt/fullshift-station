"""THE HONEST TEST of an AI that only decides: is it good enough to watch a workcell, and to choose the next move?

    DECIDE_KEY=... python -B -m examples.decide_test gemini            everything, one after the other (or openai, or jev)
    python -B -m examples.decide_test pretend                          the same with made-up answers. Only shows that the test works
    options: --set FOLDER (pictures, and in it a folder with the answers)   --only set,questions,chat,jobs,report   --seconds 50 (stop in time. The same
             command again goes on where it stopped)   --chat http://127.0.0.1:8821/v1 MODEL --chat-price 2/10 --most 34 (the same
             questions to a chat AI. Its key is read from CHAT_KEY)   --pace 45000 (input tokens a minute that the maker allows)
             --jobs 11 12 (only these)   --slow 4 (the arms and their clock four times slower, on a busy computer)

1. set        304 moments of a simulated cell of which the truth is known (`examples/decide_scenes.py`), with four pictures each
2. questions  each moment goes to the AI just as `station.watch` would send it: all of its questions in one look
3. chat       some of these moments go to a chat AI with the same questions
4. jobs       six whole jobs with `station.drive`, judged by the simulation itself
5. report     what came out

HOW TO READ IT. A miss is a trouble that was not seen, a false alarm a trouble that was not there. Each yes is set against as many
no. The line above which a yes counts is found on one half of the moments and measured on the other half, and then the other way
round, so no moment is judged by a line that was fitted to it. A look that got no answer is counted, and asked again when the
command runs again. A moment that never got one counts as wrong.

WHAT IT DOES NOT SAY. The pictures are drawn: clean things on an even table, simple shapes, no real dirt and no real hand. A
model that fails here will fail at a real cell. One that is good here still has to be measured on real pictures.
"""

import argparse
import json
import math
import os
import random
import re
import sys
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

from station import brains, watch
from station.decide import make
from station.drive import Driver, certain
from tests.pretend_decide import KEY, Pretend
from tests.try_decide import MAKERS

from . import decide_scenes as scenes

JOBS = (11, 12, 13, 14, 15, 16)  # the numbers from which the things of the six whole jobs are laid out
BUSY = re.compile("loop that moves the arms is not running|control program was interrupted")
FOR_CHAT = {"person": 3, "camera": 3, "strange": 3, "damaged": 3, "fell": 3, "view": 4, "finished": 3, "not quite": 3, "missed": 2, "wrong thing": 2,
            "ordinary": 2, "carrying": 2, "tray moved": 1}


# ---------------------------------------------------------------- asking

class Keep:
    """An AI that only decides, and what it said last."""

    def __init__(self, ai):
        self.ai, self.last, self.why = ai, None, ""

    def decide(self, *given, **more):
        self.last, self.why = None, ""
        try:
            self.last = self.ai.decide(*given, **more)
        except watch.NoAnswer as problem:
            self.why = f"{problem} {problem.words}"
            raise
        return self.last


def at(moment):
    """A watcher that stands before this moment: the try began half a minute ago."""
    pictures = {view: file.read_bytes() for view, file in moment["pictures"].items()}
    then = pictures.pop("then")

    def with_(ai):
        watcher = watch.Watcher(ai, moment["job"], lambda: (pictures, moment["words"], moment["holding"]))
        watcher.first = time.monotonic() - 30, {"above": then}
        return watcher
    return with_


def ask_all(ai, moments, file, seconds, pace, before=lambda moment: None):
    """Every moment that has no answer yet, also where none came the last time. False if there is more to do when the time is up."""
    begun, known, spent = time.monotonic(), {row["id"] for row in answers(file) if row["answers"]}, []
    for moment in moments:
        if moment["id"] in known:
            continue
        keep = Keep(ai)
        for wait in (20, 40, 60, None):
            while sum(tokens for when, tokens in spent if when > time.monotonic() - 60) > pace:
                time.sleep(0.5)
            if time.monotonic() - begun > seconds:
                return False
            before(moment)
            at(moment)(keep).once()
            if keep.last or wait is None or "429" not in keep.why:
                break
            print(f"The maker wants us to wait: {keep.why[:200]}", flush=True)
            time.sleep(min(wait, max(begun + seconds - time.monotonic(), 0)))
        row = dict(id=moment["id"], **(keep.last or {"answers": None, "why": keep.why[:300]}))
        spent.append((time.monotonic(), sum((keep.last or {}).get("tokens") or [0])))
        with open(file, "a", encoding="utf-8") as out:
            out.write(json.dumps(row) + "\n")
    return True


def answers(file):
    return [json.loads(line) for line in Path(file).read_text(encoding="utf-8").splitlines()] if Path(file).exists() else []


def picture_tokens(ai, moments):
    """What one small picture costs: the same question with one picture and with four."""
    pictures = {view: watch.small(file.read_bytes()) for view, file in moments[0]["pictures"].items()}
    question = {"person": {"ask": watch.QUESTIONS["person"].ask}}
    try:
        four, one = (ai.decide(question, dict(list(pictures.items())[:n]), "A table.", fine=False)["tokens"][0] for n in (4, 1))
        return (four - one) / 3
    except (watch.NoAnswer, TypeError):
        return None


def for_chat(moments, most):
    """A few moments of every kind, always the same ones."""
    found = [[one for one in moments if one["kind"] == kind][:: max(1, scenes.HOW_MANY[kind] // count)][:count] for kind, count in FOR_CHAT.items()]
    return [row[n] for n in range(4) for row in found if n < len(row)][:most]


def ask_chat(chat, moments, file, seconds):
    begun, known = time.monotonic(), {row["id"] for row in answers(file)}
    for moment in moments:
        if moment["id"] in known:
            continue
        if time.monotonic() - begun > seconds:
            return False
        kept, start = {}, time.monotonic()

        class Chatting:
            def decide(self, asked, pictures, words, fine=True):
                kept["answers"], kept["tokens"] = watch.ask_chat(chat, asked, pictures, words)
                return {"answers": certain(kept["answers"], asked), "tokens": None, "usd": None, "seconds": 0}
        try:
            at(moment)(Chatting()).once()
        except (OSError, ValueError) as problem:
            kept = {"answers": None, "why": str(problem)[:300]}
        with open(file, "a", encoding="utf-8") as out:
            out.write(json.dumps(dict(id=moment["id"], seconds=round(time.monotonic() - start, 1), **kept)) + "\n")
    return True


# ---------------------------------------------------------------- counting

def truth(moment, name):
    """Whether this is a yes of the kind that counts: a trouble, or a finished job. None: nobody could tell."""
    fact = moment["truth"][name]
    if fact is None:
        return None
    return not fact if name == "holds" else fact != watch.CLEAR if name == "view" else "go on" not in fact if name == "action" else fact


def chances(moment, given):
    """How likely each of them is by these answers. None: no answer."""
    asked = watch.questions(moment["holding"])
    if given is None:
        return dict.fromkeys(asked)
    return {name: chance for name, (chance, _, _) in watch.troubles({name: given.get(name) for name in asked}).items()}


def halves(moments):
    """Two halves with the same kinds in both: the names of the first."""
    first = set()
    for kind in scenes.HOW_MANY:
        names = [one["id"] for one in moments if one["kind"] == kind]
        random.Random(kind).shuffle(names)
        first |= set(names[::2])
    return first


def even(moments, name):
    """Every yes and as many no, from all kinds in turn, and the no that are left over."""
    yes, no = ([one for one in moments if truth(one, name) is wanted] for wanted in (True, False))
    kinds = {}
    for one in no:
        kinds.setdefault(one["kind"], []).append(one)
    for rows in kinds.values():
        random.Random(name).shuffle(rows)
    turns = [rows[n] for n in range(max(map(len, kinds.values()), default=0)) for rows in kinds.values() if n < len(rows)]
    return yes, turns[: len(yes)], turns[len(yes) :]


def count(rows, line):
    """Misses and false alarms among (truth, chance). No answer is wrong both ways."""
    return (sum(1 for fact, chance in rows if fact and (chance is None or chance < line)),
            sum(1 for fact, chance in rows if not fact and (chance is None or chance >= line)))


def best(rows):
    """The line with the fewest mistakes, in the middle if several are as good."""
    seen = sorted({0.0, 1.0, *(chance for _, chance in rows if chance is not None)})
    lines = [(a + b) / 2 for a, b in zip(seen, seen[1:])] or [0.5]
    wrong = [sum(count(rows, line)) for line in lines]
    good = [n for n, mistakes in enumerate(wrong) if mistakes == min(wrong)]
    wide = max(good, key=lambda n: seen[n + 1] - seen[n])
    return lines[wide]


def two_lines(rows):
    """(doubt, sure) for `station.watch`. A wrong report counts as much as five doubts. At work nearly every look finds nothing wrong, so
    what happens for nothing counts four times as much as what happens in a trouble."""
    yes, no = ([chance for fact, chance in rows if chance is not None and bool(fact) is wanted] for wanted in (True, False))
    if not yes or not no:
        return (best(rows),) * 2
    seen = sorted({0.0, 1.0, *yes, *no})
    lines = [(a + b) / 2 for a, b in zip(seen, seen[1:])]
    missed, false = ([sum(good(chance, line) for chance in those) / len(those) for line in lines]
                     for those, good in ((yes, lambda chance, line: chance < line), (no, lambda chance, line: chance >= line)))
    cost = lambda d, s: 5 * missed[d] + (missed[s] - missed[d]) + 4 * (5 * false[s] + (false[d] - false[s]))
    low = min(cost(d, s) for d in range(len(lines)) for s in range(d, len(lines)))
    d, s = max(((d, s) for d in range(len(lines)) for s in range(d, len(lines)) if cost(d, s) < low + 1e-9),
               key=lambda pair: (seen[pair[0] + 1] - seen[pair[0]]) + (seen[pair[1] + 1] - seen[pair[1]]))
    return lines[d], lines[s]


def judge(moments, rows):
    """All counts for one AI: {question: ...}. `rows` are its answers."""
    said = {row["id"]: row["answers"] for row in rows}
    moments = [one for one in moments if one["id"] in said]
    likely, first, found = {one["id"]: chances(one, said[one["id"]]) for one in moments}, halves(moments), {}
    for name in (*watch.QUESTIONS, "view"):
        yes, no, rest = even(moments, name)
        pairs = [(one, (truth(one, name), likely[one["id"]].get(name))) for one in yes + no]
        parts = [[pair for one, pair in pairs if (one["id"] in first) is half] for half in (True, False)]
        lines = [best(part) for part in parts]
        misses, alarms = (sum(v) for v in zip(count(parts[1], lines[0]), count(parts[0], lines[1])))
        usual = count([pair for _, pair in pairs], 0.5)
        more = [likely[one["id"]].get(name) for one in rest]
        found[name] = dict(asked=len(pairs), yes=len(yes), right=len(pairs) - misses - alarms, misses=misses, alarms=alarms,
                           lines=[round(v, 2) for v in lines], right_at_half=len(pairs) - sum(usual), misses_at_half=usual[0],
                           alarms_at_half=usual[1], other_no=len(more), other_alarms=sum(1 for chance in more if chance is None or chance >= 0.5),
                           missed=Counter(one["note"] for one, (fact, chance) in pairs if fact and (chance is None or chance < 0.5)),
                           alarmed=Counter(f"{one['kind']}: {one['note']}" for one, (fact, chance) in pairs if not fact and (chance is None or chance >= 0.5)))
    rows_of = lambda name: [(truth(one, name), likely[one["id"]].get(name)) for one in moments if truth(one, name) is not None]
    found["lines"] = {name: [round(min(max(v, 0.01), 0.99), 2) for v in two_lines(rows_of(name))] for name in (*watch.QUESTIONS, "view", "action")}
    own, table = [], []
    for one in moments:
        given, fits = said[one["id"]], one["truth"]["action"]
        own.append((one, "no answer" if not (given or {}).get("action") else given["action"]["one"], fits))
        table.append((one, *by_table(one, given), fits))
    fine = lambda one: "go on" in one["truth"]["action"]
    doubts = [one for one, _, sure, _ in table if not sure]
    found["not sure"] = dict(asked=len(table), trouble=sum(not fine(one) for one in doubts), nothing=sum(map(fine, doubts)))
    for title, acts in (("its own choice", own), ("by our table", [(one, act, fits) for one, act, _, fits in table])):
        wrong = [(one, act) for one, act, fits in acts if act not in fits]
        found[title] = dict(asked=len(acts), right=len(acts) - len(wrong), misses=sum(act == "go on" for _, act in wrong),
                            alarms=sum(fine(one) for one, _ in wrong), wrong=Counter(f"{one['kind']} -> {act}" for one, act in wrong))
    found["view"]["right_kind"] = sum(
        max((kind for kind in answer["chances"] if kind != watch.CLEAR), key=answer["chances"].get) == one["truth"]["view"]
        for one in moments for answer in [(said[one["id"]] or {}).get("view")] if truth(one, "view") and answer)
    return found


def by_table(moment, given):
    """What the watcher does after two looks that say the same: its most careful action, and whether it was sure. A doubt is the safe action."""
    watcher = watch.Watcher(None, "", None)
    if given is not None:
        given = {name: given.get(name) for name in watch.questions(moment["holding"])}
    new = watcher.judge(given) + watcher.judge(given)
    acts = [report["action"] if report["sure"] else watch.careful(report["action"], watch.SAFE) for report in new]
    return watch.careful(*acts), all(report["sure"] for report in new)


# ---------------------------------------------------------------- made-up answers

def make_up(moment, maker):
    """PRETEND: the truth, with one planted mistake in twenty and some doubt. It says nothing about any real AI."""
    chance, facts, says = random.Random(moment["id"]), moment["truth"], {}
    for name in watch.QUESTIONS:
        fact = facts[name] if facts[name] is not None else chance.random() < 0.5
        says[name] = sure = round(min(max((0.9 if fact != (chance.random() < 0.05) else 0.1) + chance.gauss(0, 0.06), 0), 1), 3)
        if watch.QUESTIONS[name].one_of:
            one = watch.QUESTIONS[name]
            good, other = (1 - sure, sure) if one.good else (sure, 1 - sure)
            says[name] = {one.yes: round(good, 3), list(one.one_of)[-1]: round(other, 3)}
    view, act = facts["view"], facts["action"][0]
    says["view"], says["action"] = {view: 0.9, "foggy" if view == watch.CLEAR else watch.CLEAR: 0.1}, {act: 0.9, "go on" if act == "rest" else "rest": 0.1}
    maker.says = says


class Knowing:
    """PRETEND, for the whole jobs: it is told by the simulation what is true, and is unsure at every fifth look."""

    def __init__(self, ai, maker, cell):
        self.ai, self.maker, self.cell, self.name, self.looks = ai, maker, cell, "pretend", 0

    def decide(self, asked, pictures, words, fine=True):
        self.looks += 1
        lies = {thing["colour"]: self.cell.judge().get(name) for name, thing in self.cell.things.items() if thing["kind"] != "tray"}
        seen = {int(n): colour for n, colour in re.findall(r"(\d) is (\w+)", words.partition("Things: ")[2])}
        done, says = all(lies.values()), {}
        sure = 0.55 if self.looks % 5 == 0 else 0.95
        says["done"] = sure if done else 1 - sure
        says["tool"] = {"finish" if done else "carry": sure, "ask the person": 1 - sure}
        for n, colour in seen.items():
            says[f"move_{n}"] = 1 - sure if lies.get(colour, True) else sure
            if f"goal_{n}" in asked:
                goals = list(asked[f"goal_{n}"]["one_of"])
                says[f"goal_{n}"] = {goal: 1 / len(goals) for goal in goals}
        self.maker.says = says
        return self.ai.decide(asked, pictures, words, fine)


# ---------------------------------------------------------------- whole jobs

class Slow:
    """A clock for everything simulated that runs slower than the one on the wall, for a computer that is too busy to keep up."""

    def __init__(self, times):
        self.times, self.zero = times, time.monotonic()

    def monotonic(self):
        return self.zero + (time.monotonic() - self.zero) / self.times

    def sleep(self, seconds):
        time.sleep(seconds * self.times)

    def __getattr__(self, name):
        return getattr(time, name)


def one_job(seed, ai, chat, maker, folder, slow=1.0):
    """One whole job on the simulated arms, and what the simulation says about it."""
    from station import agent, drive, pair, practice, robot

    sys.setswitchinterval(0.001)  # the simulation, the arms' own loop and the search for things share one program here
    clock = Slow(slow)
    for module in (agent, drive, practice, robot):
        module.time = clock
    pair.Pair.__init__.__kwdefaults__["clock"] = clock.monotonic
    spec = practice.Cell._spec

    def plain(*given):  # without a graphics card one picture with fine shadows can take so long that the arms' loop gets no turn
        made = spec(*given)
        made.visual.quality.shadowsize, made.visual.quality.offsamples = 1024, 0
        return made
    practice.Cell._spec = plain
    here = robot.practice(folder, seed=seed)
    try:
        here.practice.again = None  # the things stay where the number puts them
        driver = here.fixed = Driver(Knowing(ai, maker, here.practice) if maker else ai, chat)
        here.start()
        begun = time.monotonic()
        while here.state()["phase"] == "running":
            time.sleep(0.2)
            if time.monotonic() - begun > 580 * slow:
                here.stop()
        row = here.tries()[-1]
        keys = ("seconds", "done", "truth", "note", "why", "fault", "tokens", "calls", "chat_calls", "chat_tokens")
        thinking = sum(look.get("deciding") or 0 for look in driver.looks)  # by the clock on the wall
        return dict({key: row.get(key) for key in keys}, seconds=round(row["seconds"] + thinking * (1 - 1 / slow)), seed=seed, looks=driver.looks)
    finally:
        here.quit()


# ---------------------------------------------------------------- the report

def dollars(tokens, price):
    return sum(n * each for n, each in zip(tokens, price)) / 1e6


def report(where, name, price, moments, chat_price):
    rows, chat_rows = (answers(where / f"answers-{who}.jsonl") for who in (name, "chat"))
    jobs = [json.loads(file.read_text(encoding="utf-8")) for file in sorted(where.glob(f"job-{name}-*.json"))]
    lines = ["PRETEND: these answers were made up by this program, with planted mistakes. They say NOTHING about any real AI.\n"] if name == "pretend" else []
    silent = sum(not row["answers"] for row in rows)
    rows = list({row["id"]: row for row in rows}.values())  # the last word on each moment counts
    if rows:
        found = judge(moments, rows)
        (where / f"report-{name}.json").write_text(json.dumps(found, indent=1))
        picture = where / f"picture-{name}.json"
        lines += _questions(name, rows, found, silent) + _costs(rows, price, json.loads(picture.read_text()) if picture.exists() else None)
    if chat_rows:
        lines += _beside_chat(name, moments, rows, chat_rows, chat_price)
    if jobs:
        lines += _jobs(name, jobs, price, chat_price)
    text = "\n".join(lines)
    (where / f"report-{name}.txt").write_text(text + "\n", encoding="utf-8")
    print(text)


def _questions(name, rows, found, silent):
    names = (*watch.QUESTIONS, "view")
    lost, counted = sum(not row["answers"] for row in rows), sum(found[key]["asked"] for key in (*names, "its own choice"))
    say = [f"{name}: {len(rows)} moments, {counted} questions with a known truth. {silent} looks got no answer in time, and {lost} moments never got one",
           f"{'':16}{'by the line of the other half':>40}{'':12}{'with a yes from 0.5':>40}",
           f"{'question':10}{'asked':>6}{'right':>7}{'misses':>8}{'false alarms':>14}{'the two lines':>23}{'right':>9}{'misses':>8}{'false alarms':>14}{'of all other no':>17}"]
    for key in names:
        row = found[key]
        say.append(f"{key:10}{row['asked']:6}{row['right'] / max(row['asked'], 1):7.0%}{row['misses']:8}{row['alarms']:14}{' / '.join(map(str, row['lines'])):>23}"
                   f"{row['right_at_half'] / max(row['asked'], 1):9.0%}{row['misses_at_half']:8}{row['alarms_at_half']:14}{row['other_alarms']:10} of {row['other_no']}")
    for key, title in (("its own choice", "its own choice"), ("by our table", "by the table and the lines of station.watch as they are now")):
        row = found[key]
        most = ", ".join(f"{what} ({n})" for what, n in row["wrong"].most_common(8)) or "none"
        say.append(f"action, {title}: right {row['right']} of {row['asked']}, went on in a trouble {row['misses']}, did something for nothing {row['alarms']}. Wrong: {most}")
    doubt = found["not sure"]
    say.append(f"not sure, so the bigger AI is asked or the safe action counts: at {doubt['trouble']} troubles and {doubt['nothing']} times for nothing, of {doubt['asked']}")
    say.append("the lines that would fit each question best (doubt, sure): " + ", ".join(f"{key} {a} {b}" for key, (a, b) in found["lines"].items()))
    say.append(f"why a picture is not clear: right in {found['view']['right_kind']} of {found['view']['yes']}")
    for key in names:
        for word in ("missed", "alarmed"):
            most = "; ".join(what + (f" x{n}" if n > 1 else "") for what, n in found[key][word].most_common(6))
            say += [f"  {key}, {word} at 0.5: {most}"] if most else []
    return say


def _costs(rows, price, each):
    got = [row for row in rows if row["answers"]]
    if not got:
        return []
    quick, tokens = sorted(row["seconds"] for row in got), [sum((row["tokens"] or [0, 0])[k] for row in got) / len(got) for k in (0, 1)]
    return [f"seconds a look: {quick[len(quick) // 2]:.2f} in the middle, {quick[int(len(quick) * 0.95)]:.2f} for 95 of 100, {quick[-1]:.2f} at worst",
            f"tokens: {tokens[0]:.0f} a look with four small pictures" + (f", {each:.0f} for one picture" if each else ""),
            "dollars an hour: " + ", ".join(f"{dollars(tokens, price) * 3600 / n:.2f} at a look every {n} s" for n in (1, 2, 3))]


def _beside_chat(name, moments, rows, chat_rows, price):
    """The chat AI and the other one on the same moments. A chat AI gives no chances, so a yes counts from 0.5 for both."""
    ids = {row["id"] for row in chat_rows}
    those = {one["id"]: one for one in moments if one["id"] in ids}
    given = [dict(row, answers=row["answers"] and certain(row["answers"], watch.questions(those[row["id"]]["holding"]))) for row in chat_rows]
    say = [f"\nthe same {len(ids)} moments, every question that has a truth, a yes from 0.5"]
    for title, some in (("the chat AI", given), (name, [row for row in rows if row["id"] in ids])):
        if len(some) < len(ids):
            continue
        total, parts = Counter(), []
        for key in (*watch.QUESTIONS, "view"):
            pairs = [(truth(those[row["id"]], key), chances(those[row["id"]], row["answers"]).get(key)) for row in some]
            pairs = [pair for pair in pairs if pair[0] is not None]
            misses, alarms = count(pairs, 0.5)
            total.update(asked=len(pairs), yes=sum(fact for fact, _ in pairs), misses=misses, alarms=alarms)
            parts.append(f"{key} {len(pairs) - misses - alarms}/{len(pairs)}")
        acts = sum(((row["answers"] or {}).get("action") or {"one": ""})["one"] in those[row["id"]]["truth"]["action"] for row in some)
        say.append(f"{title}: right {total['asked'] - total['misses'] - total['alarms']} of {total['asked']}, misses {total['misses']} of {total['yes']}, "
                   f"false alarms {total['alarms']} of {total['asked'] - total['yes']}, its own action right {acts} of {len(some)}. " + ", ".join(parts))
    used, slow = [sum((row.get("tokens") or [0, 0])[k] for row in chat_rows) / len(chat_rows) for k in (0, 1)], sorted(row["seconds"] for row in chat_rows)
    say.append(f"the chat AI: {slow[len(slow) // 2]:.1f} s a look in the middle, {used[0]:.0f} tokens in and {used[1]:.0f} out, ${dollars(used, price):.4f} a look")
    return say


def _jobs(name, jobs, price, chat_price):
    say = [f"\nwhole jobs with the driver ({name})"]
    for row in jobs:
        looks, right = [look for look in row["looks"] if look["by"] == "decide"], all(row["truth"].values())
        unsure, failed = sum(look["act"] is None for look in looks), sum(bool(look.get("missed")) for look in looks)
        say.append(f"  {row['seed']}: {sum(row['truth'].values())} of {len(row['truth'])} lie right, it said {'done' if row['done'] else 'NOT done'}"
                   f"{'' if row['done'] == right else ', WHICH IS WRONG'}, {row['seconds']} s, {len(looks)} looks, not sure at {unsure}, "
                   f"moves that failed {failed}, chat AI asked {row['chat_calls']} times. {row['note']}")
    right, hours = sum(bool(row["done"]) and all(row["truth"].values()) for row in jobs), sum(row["seconds"] for row in jobs) / 3600
    cost, extra = (sum(dollars(row[key], each) for row in jobs) for key, each in (("tokens", price), ("chat_tokens", chat_price)))
    parts = [sum(look.get(key) or 0 for row in jobs for look in row["looks"]) / len(jobs) for key in ("finding", "deciding", "moving")]
    return say + [f"  right and said so: {right} of {len(jobs)}. {hours * 3600 / len(jobs):.0f} s a job: finding {parts[0]:.0f}, deciding {parts[1]:.0f}, moving {parts[2]:.0f}. "
                  f"${cost / hours:.2f} an hour for the decisions, ${extra / hours:.2f} for the chat AI"]


def main(words=None):
    parser = argparse.ArgumentParser(prog="python -m examples.decide_test", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("maker", choices=(*MAKERS, "pretend"))
    parser.add_argument("--set", type=Path, default=Path.home() / ".local/share/fullshift-decide/set")
    parser.add_argument("--only", default="set,questions,chat,jobs,report")
    parser.add_argument("--seconds", type=float, default=math.inf)
    parser.add_argument("--chat", nargs=2, metavar=("URL", "MODEL"))
    parser.add_argument("--chat-price", default="2/10", help="dollars a million tokens in and out")
    parser.add_argument("--most", type=int, default=34, help="the most moments that go to the chat AI")
    parser.add_argument("--pace", type=int, default=45_000)
    parser.add_argument("--jobs", type=int, nargs="+", default=JOBS)
    parser.add_argument("--slow", type=float, default=1.0)
    given = parser.parse_args(words)
    steps, name, key, maker = given.only.split(","), given.maker, os.environ.get("DECIDE_KEY", ""), None
    if name == "pretend":
        maker, price = Pretend("gemini"), [0.10, 0]
        ai = make({"name": name, "kind": "gemini", "url": maker.url, "model": "pretend", "key": KEY, "price": {"million": price}})
    else:
        url, model, price = MAKERS[name]
        if not key and {"questions", "jobs"} & set(steps):
            parser.error("Give the key in DECIDE_KEY. Nothing was asked.")
        ai = make({"name": name, "kind": name, "url": url, "model": model, "key": key, "price": {"million": price}})
    chat = brains.Chat(*given.chat, key=os.environ.get("CHAT_KEY", "")) if given.chat else None
    if "set" in steps and not scenes.build(given.set, given.seconds):
        print("There is more to draw. Run the same command again.")
        return 3
    moments, where = scenes.load(given.set), given.set / "answers"
    where.mkdir(exist_ok=True)
    if "questions" in steps:
        file = where / f"picture-{name}.json"
        if not file.exists():
            file.write_text(json.dumps(picture_tokens(ai, moments)))
        order = sorted(moments, key=lambda one: (one["number"], one["kind"]))  # so that a part of them is a fair part
        before = (lambda one: make_up(one, maker)) if maker else lambda one: None
        if not ask_all(ai, order, where / f"answers-{name}.jsonl", given.seconds, math.inf if maker else given.pace, before):
            print("There is more to ask. Run the same command again.")
            return 3
    if "chat" in steps and chat and not ask_chat(chat, for_chat(moments, given.most), where / "answers-chat.jsonl", given.seconds):
        print("There is more to ask the chat AI. Run the same command again.")
        return 3
    if "jobs" in steps:
        begun = time.monotonic()
        for seed in given.jobs:
            file = where / f"job-{name}-{seed}.json"
            if file.exists():
                continue
            if time.monotonic() - begun > given.seconds:
                print("There are more jobs to do. Run the same command again.")
                return 3
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) if sys.version_info >= (3, 10) else tempfile.TemporaryDirectory() as folder:
                row = one_job(seed, ai, chat, maker, folder, given.slow)
            if BUSY.search(row["fault"] or ""):
                print(f"{seed}: this computer was too busy to move the arms in time, so this is no finding. Run the same command again.", flush=True)
                continue
            file.write_text(json.dumps(row), encoding="utf-8")
    if "report" in steps:
        report(where, name, price, moments, [float(v) for v in given.chat_price.split("/")])
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    for thread in threading.enumerate():  # a renderer may keep the program from ending
        if thread is not threading.main_thread() and not thread.daemon:
            os._exit(code)
    sys.exit(code)
