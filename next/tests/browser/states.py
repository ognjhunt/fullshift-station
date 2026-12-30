"""Every state of the robot's page with made-up data, for the tests and to look at without a robot:

    python -m tests.browser.states                    one address for each state
    python -m tests.browser.states --draw FOLDER      a picture of each at three sizes
"""

import argparse
import copy
import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from station import robot

JOB = dict(title="Jars in the tray", do="Put the jars into the tray, six in each.", says="I put the jars into the tray, six in each.", out="The jars and an empty tray.", press="",
           right="All six lids are on.", wrong="A jar lies on its side.", round="", over="", lessons=[], photos=[])
NONE = {**{key: "" for key in JOB}, "lessons": [], "photos": []}
SIMPLE = dict(clear=True, reading=False, line="Working", left="", held=None, over=None, trouble=None, unmoved=False, hangs=False, usd=None)
WORDS = json.loads((Path(__file__).resolve().parents[2] / "assets/arms/hiwonder-nexarm/words.json").read_text(encoding="utf-8"))
DESK = dict(name="NexArm", confirmed=True, looking=False, needs=None, roles={}, ai="Gemini 4 Helium", ais=["Gemini 4 Helium", "Gemini Robotics-ER 2"], second=True, fault=None, shots=0, places=9,
            film=True, learned={"above": dict(at=1798591707, worst=6)}, blind=[], words=WORDS, broken=None, first=None, line=None, view=None)
LINE = dict(view="above", points=[[.3, .55], [.9, .5], [.98, .95], [.2, .95]])
SAYS = [dict(n=1, at=2, kind="call", tool="look", given=dict(say="Looking for the jars")), dict(n=2, at=3, kind="answer", tool="look", wrong=False, text=""),
        dict(n=3, at=30, kind="call", tool="move", given=dict(say="Putting jar 4 into the tray", left=2, steps=[{}, {}]))]
TRY = dict(id="20261230-010203-0a1b", at=1798591707, seconds=240, done=True, note="All six jars are in the tray.", ai="Gemini 4 Helium", usd=.0399, ended="finished", film=False)
SITE = dict(approved=dict(version=1, by="Dana Birch", at=1798591707000, changed=False, new=None))  # its job came from the Office


def state(desk=True, simple=None, **more):
    one = dict(phase="ready", practice=False, ready=True, linked=True, ending=False, job=copy.deepcopy(JOB), events=[], seconds=0, question=None, answers=None, why=None, setup=None,
               tries=[], count=dict(same=0, right=0, all=0, allright=0), views=["above", "side", "wrist"], late=[], warm=None, simple={**SIMPLE, **(simple or {})})
    if desk:
        one["desk"] = copy.deepcopy(DESK if desk is True else desk)
    else:
        one["views"] = ["above", "wrist", "wrist2"]
        one["job"].update(says="I put the red block, the green block and the blue can into the tray.", out="The two blocks, the can and the tray.")
    one.update(more)
    return one


def after(how, title, words, **more):
    return dict(simple=dict(over=dict(id=TRY["id"], how=how, title=title, words=words, **more)), tries=[TRY], events=SAYS)


def rounds(**more):
    """What the program says of the pieces that are done one after the other (`station.batch.Batch.state`)."""
    return {**dict(id="20261230-010203-aaaa", running=False, doing=None, ending=False, state=None, why=None, say=None, round=0, minutes=0, right=0, wrong=0, unsure=0,
                   asks=None, missing="After 3 tries in a row that you marked right it can keep going by itself. None yet.", earned=0, of=3, checked=True, on=False), **more}


KNOWN = dict(missing=None, earned=3)
RUNS = dict(phase="running", seconds=132, events=SAYS)
WORKS = dict(line="Putting jar 4 into the tray", left="Two more after this one. About three minutes.")
STATES = {
    "1-the-job-is-there": state(**SITE),
    "2-working": state(**SITE, **RUNS, simple=WORKS),
    "3-done": state(**SITE, **after("done", "Done.", "All six jars are in the tray.")),
    "4-could-not": state(**SITE, **after("not", "I could not pack this jar.", "It has no lid. Put one on, or take the jar away.")),
    "5-stopping": state(**SITE, **{**RUNS, "ending": True}, simple=WORKS),
    "5-stopped": state(**SITE, phase="held", simple=dict(held="person")),
    "6-going-back": state(**SITE, phase="back"),
    "7-differently": state(**SITE),
    "8-switch-off": state(**SITE),
    "10-what-should-i-do": state(job=NONE),
    "11-own-done": state(**after("done", "Done.", "Three cubes stand in one tower.")),
    "12-reading": state(simple=dict(reading=True, line="Reading what you wrote"), job=dict(NONE, do="stack 3 of the cubes pls")),
    "13-thinking": state(**RUNS, simple=dict(line="I am thinking", left="I can move at any moment.")),
    "14-is-it-done": state(**after("unsure", "Is it done?", "All six jars are in the tray. The pictures do not show it clearly, so please look.")),
    "15-a-question": state(**SITE, **RUNS, question="Where should bent screws go?", answers=["Leave them", "In the left box"]),
    "16-a-question-in-words": state(**RUNS, question="Which one of the two do you mean?"),
    "17-not-moved-yet": state(simple=dict(unmoved=True)),
    "18-the-machine": state(**SITE, job=dict(JOB, says="I take the finished part out and put the next one in.", press="and the machine stands still")),
    "20-i-stopped": state(phase="held", simple=dict(held="program"), why="The page was closed, and with it the Stop button. So the arm was stopped. Open it again."),
    "21-internet": state(**after("broke", "Please check the internet.", "")),
    "22-hangs": state(phase="held", simple=dict(hangs=True, clear=False, held="program"), why=None),
    "23-motor": state(phase="held", desk=dict(DESK, broken="motor", fault="Motor 2.")),
    "24-unplugged": state(phase="held", desk=dict(DESK, broken="unplugged", fault="Motor 2.")),
    "28-the-disk-is-full": state(phase="held", desk=dict(DESK, broken="disk", fault="This computer could not write down that the arm moves.")),
    "25-cut-my-power": state(phase="held", desk=dict(DESK, broken="lost", fault="The arm does not answer.")),
    "26-no-camera-above": state(desk=dict(DESK, confirmed=False, looking=True, needs="above")),
    "27-getting-ready": state(desk=dict(DESK, confirmed=False, looking=True)),
    "30-empty": state(**SITE, desk=dict(DESK, first="empty")),
    "39-it-did-not-see-enough": state(**SITE, why="I did not see my arm well enough. Look whether the camera above me shows the whole place in front of me. If the table is dark, lay a large sheet of light paper there. Then press Start once more.",
                                      desk=dict(DESK, first="empty", skip=True, view="above")),
    "31-looking-around": state(**SITE, phase="showing", desk=dict(DESK, first="looking")),
    "32-put-out": state(**SITE, desk=dict(DESK, first="out", line=LINE, view="above")),
    "33-put-out-without-a-job": state(job=NONE, desk=dict(DESK, first="out", line=LINE, view="above")),
    "34-stopped-while-looking-around": state(job=NONE, phase="back", desk=dict(DESK, first="empty")),
    "35-a-camera-is-out": state(**SITE, late=["wrist"]),
    "36-a-camera-is-out-while-it-works": state(**SITE, **RUNS, simple=WORKS, late=["side"]),
    "37-the-computer-slept": state(**SITE, simple=dict(trouble="The computer slept, so I have not started.")),
    "38-something-broke": state(**SITE, simple=dict(trouble="Something in me went wrong. Close Fullshift and open it again.")),
    "40-guard-first": state(desk=None, simple=dict(clear=False)),
    "41-guard-working": state(desk=None, **RUNS, simple=dict(line="Picking up the green block")),
    "42-guard-stopped": state(desk=None, phase="held", why="Somebody pressed Stop.", simple=dict(held="person")),
    "43-guard-no-ai": state(desk=None, ready=False),
    "44-guard-done": state(desk=None, **after("done", "Done.", "Both blocks and the can are in the tray.")),
    "50-knowing": state(desk=None, phase="knowing", knowing=dict(step=6, steps=15)),
    "51-batch": state(desk=None, **{**RUNS, "seconds": 312}, simple=dict(line="Picking up the next can"), batch=rounds(running=True, right=5, minutes=5, round=6, state="running", missing=None, earned=None)),
    "52-is-this-right": state(desk=None, batch=rounds(right=5, unsure=1, minutes=5, state="asks", round=6, asks=dict(id=TRY["id"], pictures=["902-above.jpg"]), **KNOWN)),
    "53-batch-over": state(desk=None, batch=rounds(right=8, minutes=9, state="over", round=8, say="Nothing is left.", **KNOWN)),
    "56-batch-over-something-aside": state(desk=None, batch=rounds(right=7, wrong=1, minutes=9, state="over", round=8, say="Nothing is left. One thing lies aside: the red can, on the left beside the tray (it fell down).", **KNOWN)),
    "54-batch-stopped": state(desk=None, batch=rounds(right=5, wrong=1, minutes=9, state="stopped", round=6, say="Something fell down, or lies where I cannot get it.", on=True, **KNOWN)),
    "45-first-piece": state(desk=None, **after("done", "Done.", "I put the red block in the tray.", left=True), batch=rounds()),
    "46-third-piece": state(desk=None, **after("done", "Done.", "I put the blue can in the tray.", left=True), batch=rounds(earned=2)),
    "47-last-piece": state(desk=None, **after("done", "Done.", "I put the last can in the tray.", left=False), batch=rounds(earned=1)),
    "48-ready-for-all": state(desk=None, batch=rounds(**KNOWN)),
    "55-another-job": state(desk=None, approved=dict(version=1, by="Dana Birch", at=1798591707000, changed=True, new=dict(version=2, by="Dana Birch", at=1798591707000,
                            words=dict(title="Jars", do="Put each jar in the box, label up."), photos=0, kept=False))),
}


class Pretend:
    """A robot that says what somebody wants and remembers what was pressed."""

    def __init__(self, now, pictures=None, home=None):
        self.home = home and Path(home)
        self.pictures = Path(__file__).resolve().parents[2] / "assets/arms/hiwonder-nexarm"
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
        return SimpleNamespace(now=self.now["simple"]["reading"], start=self._press("start"))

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
        if name not in ("stop", "end", "ready", "back", "free", "judge", "tell", "size", "learn", "look_still", "look_around"):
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
            for link in {"7-differently": ["Do it differently"], "8-switch-off": ["Before you switch me off"]}.get(name, ()):
                tab.get_by_role("button", name=link).click()
                tab.wait_for_timeout(200)
            tab.wait_for_timeout(700)  # until Start may be pressed
            if given.open:
                tab.locator("#details > summary").click()
                tab.evaluate("scrollTo(0, 420)")
                tab.wait_for_timeout(300)
            tab.screenshot(path=str(Path(given.draw) / f"drawing-{name}{'-details' if given.open else ''}{size}.png"), full_page=given.open and STATES[name]["phase"] == "ready")
            tab.close()
        page.server.shutdown()


if __name__ == "__main__":
    main()
