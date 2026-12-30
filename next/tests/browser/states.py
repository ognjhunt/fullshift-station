"""Every state of the robot's page with made-up data, for the tests and to look at without a robot:

    python -m tests.browser.states                    one address for each state
    python -m tests.browser.states --draw FOLDER      a picture of each at three sizes
"""

import argparse
import copy
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from station import robot

JOB = dict(title="Blue cube into the tray", do="Put the blue cube in the tray.", right="The blue cube lies in the tray and the hand has let go of it.",
           wrong="It lies beside the tray, or the red cube was moved.", round="", over="", lessons=[], photos=[])
SIMPLE = dict(clear=True, reading=False, line=None, over=None, filled=False, trouble=None, why=None)
DESK = dict(name="NexArm", confirmed=True, looking=False, roles={}, ai="Gemini 4 Helium", ais=["Gemini 4 Helium", "Gemini Robotics-ER 2"], second=True, fault=None, shots=0, places=9,
            film=True, learned={"above": dict(at=1798591707, worst=6)}, blind=[])
SAYS = [dict(n=1, kind="call", tool="look", given=dict(say="Looking for the blue cube")), dict(n=2, kind="answer", tool="look", wrong=False, text=""),
        dict(n=3, kind="call", tool="move", given=dict(say="Going over the blue cube", steps=[{}, {}])), dict(n=4, kind="answer", tool="move", wrong=False, text="")]
TRY = dict(id="20261230-010203-0a1b", at=1798591707, seconds=74, done=True, note="I put the blue cube in the tray.", ai="Gemini 4 Helium", usd=.0399, ended="finished", film=False)


def state(desk=True, simple=None, **more):
    one = dict(phase="ready", practice=False, ready=True, linked=True, ending=False, job=copy.deepcopy(JOB), events=[], seconds=0, question=None, why=None, setup=None,
               tries=[], count=dict(same=0, right=0, all=0, allright=0), views=["above", "side", "wrist"], warm=None, simple={**SIMPLE, **(simple or {})})
    if desk:
        one["desk"] = copy.deepcopy(DESK if desk is True else desk)
    else:
        one["views"] = ["above", "wrist", "wrist2"]
    one.update(more)
    if not desk:
        one["job"].update(title="Three things in the tray", do="Put the red block, the green block and the blue can in the tray.", right="All three things lie in the tray.")
    return one


def after(how, words, **more):
    return dict(simple=dict(over=dict(id=TRY["id"], how=how, words=words, **more)), tries=[TRY], count=dict(same=0, right=0, all=0, allright=0), events=SAYS)


def rounds(**more):
    """What the program says of the pieces that are done one after the other (`station.batch.Batch.state`)."""
    return {**dict(id="20261230-010203-aaaa", running=False, doing=None, ending=False, state=None, why=None, say=None, round=0, minutes=0, right=0, wrong=0, unsure=0,
                   asks=None, missing="After 3 tries in a row that you marked right it can keep going by itself. None yet.", earned=0, of=3, checked=True, on=False), **more}


KNOWN = dict(missing=None, earned=3)
RUNS = dict(phase="running", seconds=42, events=SAYS)
STATES = {
    "0-getting-ready": state(desk=dict(DESK, confirmed=False, looking=True)),
    "1-ready-first": state(simple=dict(clear=False), job=dict(JOB, title="", do="", right="", wrong="")),
    "2-ready": state(),
    "3-reading": state(simple=dict(reading=True, line="Reading what you wrote"), job=dict(JOB, title="", right="", wrong="")),
    "4-working": state(**RUNS, simple=dict(line="Carrying the blue cube to the tray", filled=True)),
    "5-asks": state(**RUNS, simple=dict(line="Asking you"), question="There are two blue cubes. Which one do you mean?"),
    "6-done": state(**after("done", "I put the blue cube in the tray.")),
    "7-could-not": state(**after("not", "The cube slipped out of the hand twice.")),
    "8-is-it-done": state(**after("unsure", "I put the blue cube in the tray. The pictures do not show it clearly, so please look yourself.")),
    "9-stopped": state(phase="held"),
    "9c-was-stopped": state(**after("stopped", "")),
    "9b-not-at-rest": state(phase="held", why="The arm is not in its rest pose.", simple=dict(clear=False)),
    "10-going-back": state(phase="back"),
    "11-blocked": state(phase="held", desk=dict(DESK, fault="The arm does not answer.")),
    "20-guard-ready-first": state(desk=None, simple=dict(clear=False)),
    "21-guard-working": state(desk=None, **RUNS, simple=dict(line="Picking up the green block")),
    "22-guard-stopped": state(desk=None, phase="held", why="Somebody pressed Stop."),
    "23-guard-no-ai": state(desk=None, ready=False),
    "30-getting-to-know": state(desk=None, phase="knowing", knowing=dict(step=6, steps=15)),
    "31-batch": state(desk=None, **{**RUNS, "seconds": 312}, simple=dict(line="Picking up the next can"), batch=rounds(running=True, right=5, minutes=5, round=6, state="running", missing=None, earned=None)),
    "32-is-this-right": state(desk=None, batch=rounds(right=5, unsure=1, minutes=5, state="asks", round=6, asks=dict(id=TRY["id"], pictures=["902-above.jpg"]), **KNOWN)),
    "33-batch-over": state(desk=None, batch=rounds(right=8, minutes=9, state="over", round=8, say="Nothing is left.", **KNOWN)),
    "34-batch-stopped": state(desk=None, batch=rounds(right=5, wrong=1, minutes=9, state="stopped", round=6, say="Something fell down, or lies where the robot cannot get it.", on=True, **KNOWN)),
    "24-first-piece": state(desk=None, **after("done", "I put the red block in the tray.", left=True), batch=rounds()),
    "25-third-piece": state(desk=None, **after("done", "I put the blue can in the tray.", left=True), batch=rounds(earned=2)),
    "26-last-piece": state(desk=None, **after("done", "I put the last can in the tray.", left=False), batch=rounds(earned=1)),
    "27-not-right": state(desk=None, **after("done", "I put the red block in the tray.", left=True, right=False), batch=rounds()),
    "28-ready-for-all": state(desk=None, batch=rounds(**KNOWN)),
    "35-new-job": state(desk=None, approved=dict(version=1, by="Dana Birch", at=1798591707000, changed=True, new=dict(version=2, by="Dana Birch", at=1798591707000, words=dict(title="Jars", do="Put each jar in the box, label up."), photos=0, kept=False))),
}


class Pretend:
    """A robot that says what somebody wants and remembers what was pressed."""

    def __init__(self, now, pictures=None, home=None):
        self.home = home and Path(home)
        self.now, self.pressed, self.slow, self.practice, self.away = copy.deepcopy(now), [], 0, None, False
        self.eyes = SimpleNamespace(views=("above", "side", "wrist", "wrist2"), peek=lambda view: (pictures or {}).get(self._when() + view, b"\xff\xd8\xff\xd9"))
        self.batch = SimpleNamespace(enough=False, answer=self._press("answer"))
        self.job = SimpleNamespace(write=lambda **change: self.now["job"].update(change), add_photo=lambda *_: None)

    phase = property(lambda self: self.now["phase"])

    def _when(self):
        how = (self.now["simple"]["over"] or {}).get("how")
        return ("" if self.now.get("desk") else "guard") + ("work-" if self.phase not in ("ready", "knowing") else "done-" if how in ("done", "unsure") else "ready-")

    @property
    def front(self):
        start = lambda do=None, other=False, clear=False, **more: self._press("start")(do, other, clear, *more.values())
        return SimpleNamespace(now=self.now["simple"]["reading"], words=self._press("words"), start=start)

    def state(self):
        time.sleep(self.slow)
        return self.now

    def _press(self, name):
        def press(*given):
            time.sleep(self.slow)
            self.pressed.append((name, *given))
            return 0.004
        return press

    def __getattr__(self, name):
        if name not in ("stop", "end", "ready", "back", "free", "judge", "tell", "size", "learn", "look_still"):
            raise AttributeError(name)
        return self._press(name)


def serve(pretend):
    page = robot.Page(pretend)
    threading.Thread(target=page.server.serve_forever, daemon=True).start()
    return page


def main():
    from tests.browser import drive

    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--draw"), parser.add_argument("--open", action="store_true", help="with Details open"), parser.add_argument("--pictures"), parser.add_argument("only", nargs="*")
    given = parser.parse_args()
    pictures = {f.stem: f.read_bytes() for f in Path(given.pictures).glob("*.jpg")} if given.pictures else None
    names = given.only or list(STATES)
    if not given.draw:
        pages = [serve(Pretend(STATES[name], pictures, given.pictures)) for name in names]
        print("\n".join(f"{name:24}{page.url}" for name, page in zip(names, pages)), flush=True)
        threading.Event().wait()
    for name in names:
        page = serve(Pretend(STATES[name], pictures, given.pictures))
        for wide, high, size in ((1366, 768, ""), (390, 844, "-phone")):
            tab = drive.browser().new_page(viewport=dict(width=wide, height=high))
            tab.on("pageerror", lambda problem: print(name, problem, file=sys.stderr))
            tab.goto(page.url)
            tab.locator("#now h1").wait_for()
            tab.wait_for_timeout(500)
            if given.open:
                tab.locator("#details > summary").click()
                tab.evaluate("scrollTo(0, 420)")
                tab.wait_for_timeout(300)
            tab.screenshot(path=str(Path(given.draw) / f"drawing-{name}{'-details' if given.open else ''}{size}.png"), full_page=given.open and STATES[name]["phase"] == "ready")
            tab.close()
        page.server.shutdown()


if __name__ == "__main__":
    main()
