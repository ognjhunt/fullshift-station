"""The first day at a site, from the van to paid work: the one next thing, what runs beside it, and what to do when it is late.

    plan(root, now)                      where the day stands, worked out afresh each time from the station's own files
    says(plan)                           the same in some twenty lines, for an agent to read out
    start(root, now, by)                 the clock of the day begins
    tick_off(root, now, step, by, note, passed)    a person says what no file can show

A step is done when the station's files show it, and then nobody can tick it off by hand. Only what no file can show rests on
a person's word. What was shown on another day does not count for this one, and what was shown before something was changed is
open again. So a plan is never more hopeful than the station is.

Often the robot already stands where it will work. The site's setting "standing" says so. Then nothing has to be tried at home,
brought or put up, and what was shown at the robot in the 24 hours before the day began still counts.

The order and the minutes were put together from what companies that set up a cell in a day say about it. Nobody has published
a measured day, so the minutes are something to be held against, not a promise. A day ends with somebody beside the robot.
Leaving it alone is another decision, on later evidence, and nothing here gives it.
"""
from datetime import timedelta, timezone
from functools import cached_property
from pathlib import Path
from statistics import median_low

import actions
import cameras
import common
import incidents
import layouts
import oncall
import people
import rounds
import setups
import sources
import work
from common import clock, moment, since, spoken, stamp, words

SLACK = 45 * 60                                              # seconds set aside for repairs, between the tries and the real work
LEAST = 5 * 60                                               # a step that has used up its minutes still needs some
OVER = 14 * 3600                                             # a day that has gone on for this long was left, not worked
KEPT = timedelta(days=30)                                    # how long a word given before the day holds
STOOD = timedelta(days=7)                                    # longer than this, nobody can say what happened to a robot meanwhile
THERE = timedelta(hours=24)                                  # how long what was shown counts at a robot that already stood in its place
HERE = timedelta(hours=10)                                   # a day at a site takes seven to ten hours: whoever works later is not asked today
WORKED = 100 * 60                                            # two hours of work, less the first unit and a pause or two
PAUSE = 30 * 60                                              # a longer gap between two units is not work
ANY = setups.PARTS
MOVING = tuple(part for part in ANY if part not in ("camera", "light"))       # what the arm check stands on: a camera only looks on


def _step(id, title, stage, who, minutes, say, done, then, late=0, due=None, needs=(), never=False, meanwhile=None, note=None, undone_by=()):
    return dict(id=id, title=title, stage=stage, who=who, minutes=minutes, say=say, done=done, then=then, late=late, due=due, needs=needs,
                never=never, meanwhile=meanwhile, note=note, undone_by=undone_by)


# In the order of the work: a step stands after everything it needs.
# say    what to do, said to the operator            then       what to do when it is late or goes wrong
# done   what makes it done                          late       minutes after its planned end from which it counts as late
# needs  what must be done first                     meanwhile  what the agent does beside it
# never  it can never be skipped or cut              undone_by  a change to one of these parts and it has to be shown again
# due    before the day: when. For what an agent does on the day: the step it must be ready for
# note   what a person's word must say to be worth anything
STEPS = [
    # ---- before the day
    _step("job", "Choose one job", "before", "agent", 60,
          "Narrow it to one task, one kind of item, one place and one container. Write it as a job file, read it back to the "
          "site, and save a first look at the station with that job in it.",
          "a saved look at the station names a job that has its file",
          "Take the smallest job the site would pay for.",
          due="two weeks before"),
    _step("spot", "See the place", "before", "site", 30,
          "Ask the site to film the way from the door to the spot: the floor, the lights, the windows, what passes behind. Ask "
          "for a photo of the outlet and its breaker label. Plan to bring your own internet, so that you need nothing from their "
          "network.",
          "you have seen the film, and the outlet has the plug, the voltage and the current the robot needs",
          "No fitting outlet means an electrician, and that takes days. Move the date or the spot.",
          due="two weeks before"),
    _step("permission", "The site's permission", "before", "site", 30,
          "Get the site's yes in writing: this job, this spot, these hours, what may be filmed, and who may stop, clear and "
          "restart the robot.",
          "somebody who may decide it for the site has said yes",
          "Without it nothing is set up. Move the date.",
          due="two weeks before", needs=("job",), never=True,
          note="who at the site said yes, and when"),
    _step("review", "The safety review", "before", "a qualified person", 120,
          "Have a person who is qualified in machine safety review this robot, this tool, this spot and this job, and sign it. "
          "Ask the insurer too. Your agent may list hazards for them. It may not judge them.",
          "that person has signed",
          "Without a signature nothing moves with people near. Move the date.",
          due="ten days before", needs=("job",), never=True, undone_by=("robot", "tool"),
          note="who signed it, what they are qualified as, and when"),
    _step("eyes", "Choose how each unit is settled", "before", "agent", 30,
          "Save the cameras this job is watched with. Any set will do, a wrist camera alone as well. With no camera at all, save "
          "what settles a unit instead: the site's own record, a scale, the machine's counter or a person.",
          "the cameras are saved, or what settles a unit without one",
          "Take the site's own record of finished work.",
          due="ten days before", needs=("job",)),
    _step("people", "The hours, and who is called", "before", "agent", 45,
          "Save the site's shift hours and everybody who is called: who runs the robot, who stands in, who is on the floor, who "
          "has the keys. Send each of them a test alert.",
          "the hours are saved, and everybody on the list has answered a test alert",
          "Ring whoever has not answered. A number that nobody answers comes off the list.",
          due="two days before"),
    _step("samples", "Get the real items", "before", "site", 30,
          "Ask the site for five or more of each item, the worst ones too: shiny, limp, wet, torn, heaviest. Ask for some in the "
          "state they arrive in, such as labelled an hour ago.",
          "you have the items in your hands",
          "Narrow the job to the items you do have.",
          due="ten days before", needs=("job",)),
    _step("tries", "Twenty tries at home", "before", "you", 240,
          "Build the spot at home: the same table height and light, and any cameras in the same places. Count twenty tries with "
          "the items spread over the whole work area, then ten more with things shifted a little. Stop the robot its usual way "
          "before you reach in.",
          "20 tries are saved as rehearsals and settled, and no more than 4 of them missed",
          "What misses at home misses more on site. Fix one cause and count again, or narrow the job.",
          due="three days before", needs=("job",)),
    _step("versions", "Write down what it is made of", "before", "agent", 30,
          "Write down the versions of robot, tool, software and model, the table height, the start pose, and for any camera its "
          "name, picture size and exposure. Keep any pictures of the tries: they are what the site has to match. Nothing is "
          "updated after this.",
          "robot, tool, and software or model are written down",
          "Ask the robot's own software. What nobody can find out is written down as not known.",
          due="three days before"),
    _step("restart", "Pull the plug at home", "before", "you", 30,
          "Pull the plug, put it back, and time how long it takes until the robot can work. Then let somebody who has never done "
          "it do it from your card.",
          "somebody else has restarted it from the card",
          "Then the site would wait for you each time. Rewrite the card and try again.",
          due="two days before"),
    _step("bag", "Pack the bag", "before", "you", 30,
          "Spare gripper parts, a spare camera, cables, power strip, mounts, clamps, tape, tape measure, level, plug tester, "
          "router with its own internet, keyboard, mouse and screen, a light, cones.",
          "everything on the list is in the van",
          "Mounts, clamps, cables and the router first.",
          due="the day before"),

    # ---- the day
    _step("meet", "Meet the site", "day", "you", 15,
          "Meet your contact, walk the spot against the film, and agree by when you must be out.",
          "you have met them and seen the spot",
          "Nobody there after 30 minutes: ring the second contact. After an hour: agree a new date, and still check the outlet, "
          "the internet and the floor.",
          late=15,
          meanwhile="save the agreed time as the site's stop_by, and read out what the day will be"),
    _step("unload", "Bring it to the spot", "day", "you", 30,
          "Bring everything to the spot. Use a trolley, and a second person for anything heavy.",
          "the robot and its table are at the spot",
          "Leave the extras in the van.",
          late=15, needs=("meet", "permission"),
          meanwhile="check this computer: awake, its clock, its disk and the internet"),
    _step("fix", "Set it down and fix it", "day", "you", 30,
          "Set it down, level it, and fix it the way its maker says. Measure the table height and where the base stands, and "
          "compare with home. Then push it by hand: it must not move.",
          "it stands level, does not move when pushed, and is measured",
          "If the site allows no bolts: a weighted base, or clamps rated for it. If it moves by hand, the robot does not move "
          "today.",
          late=15, needs=("unload",),
          meanwhile="write down the measures and compare them with home"),
    _step("power", "Power and start", "day", "you", 10,
          "Plug it into the outlet you were shown, alone on its breaker, and start it the way its maker says.",
          "the robot is on and its own software answers",
          "Try a strip and an outlet you know are good. A breaker that trips means stop: call an electrician, and use the day to "
          "measure and photograph.",
          late=15, needs=("fix",),
          meanwhile="list the devices and any cameras, and compare names and versions with what was written down at home"),
    _step("stop", "The stop button test", "day", "you", 5,
          "With nobody near it, press the red stop button. The robot's own screen must say that it is stopped, and it must stay "
          "so until it is reset its usual way.",
          "the button was pressed and the robot stopped",
          "If it does not stop, switch the power off. Nothing moves until a technician has put it right.",
          late=10, needs=("power",), never=True, undone_by=("robot", "controller", "firmware"),
          note="what the robot did when the button was pressed"),
    _step("robot", "Read the robot", "day", "agent", 20,
          "Connect the robot's controller, or what its software saves, so that its stops and its units are known. When this robot "
          "cannot be read, a person says so, and who will write down its stops.",
          "something was read from it since the day began",
          "Go on without it, and write down each stop by hand.",
          due="first", needs=("power",),
          note="why it cannot be read, and who writes down when it stops and goes on"),
    _step("call", "The test call to everybody", "day", "agent", 15,
          "Send everybody on the list a test alert, their phones locked and on silent. Whoever does not answer cannot be counted "
          "on. Nobody is woken for it: from somebody who works at other hours, an answer from the last weeks is enough.",
          "everybody on the list has answered a test alert since the day began",
          "Ring them. Somebody who cannot be reached comes off the list, and somebody else goes on it.",
          due="handover", needs=("people",), never=True),
    _step("cameras", "Mount and match the cameras", "day", "you", 40,
          "With the robot stopped, mount each camera where it was at home. Hold its picture against the one from home: the edges "
          "of the table and the base should lie on top of each other. Then look at each picture and say that this is how it must "
          "look.",
          "every camera the job relies on has a view that a person approved since the day began",
          "Move the camera, not the model. Still off: put the table height back, use the mount kit, add a light. No match after "
          "90 minutes: expect the robot to miss, and take the simpler job or a new date.",
          late=20, needs=("power", "eyes"),
          meanwhile="show each fresh picture beside the one from home"),
    _step("arm", "The arm check", "day", "you", 20,
          "Stand where you can press the stop button. Make one small move at a time, a few centimetres. Your agent asks the "
          "robot's software for it after your yes. If it cannot, you make the move with the robot's own controls. Say each time "
          "what you saw.",
          "an arm check that passed is saved, and nothing was changed after it",
          "Stop at the first wrong move and leave the robot where it is. That is a job for a technician.",
          late=15, needs=("permission", "review", "versions", "stop", "cameras"), never=True, undone_by=MOVING,
          meanwhile="compare what was asked, what the robot reports and what any pictures show, and save the result. Where there "
                    "are cameras, it keeps a picture from each place of the arm for a better approval"),
    _step("walk", "The safety walk", "day", "site", 20,
          "Walk round the cell with whoever answers for safety here: whether it stands where the safety review says, how far it "
          "reaches, where people pass, the stop button, how it is switched off and locked, who may restart it. Hang the card on "
          "the cell. Have them sign.",
          "they have signed",
          "Without a signature it does not run with people near. Being late is no exception.",
          late=10, needs=("stop",), never=True, undone_by=("robot", "tool", "bench"),
          note="who signed it, and what they answer for at the site",
          meanwhile="write the card for the cell: who to call, the line to stay behind, the red button"),
    _step("watch", "Start the watch", "day", "agent", 10,
          "Start the watch and leave it running, and see that the site's hours cover today's real work.",
          "the watch is running, and will be looking when the real work begins",
          "Ask for a look at the whole station: it says what is wrong.",
          due="work", needs=("stop", "cameras")),            # sooner, it calls people about cameras in the van and about the stop test
    _step("first", "The first unit", "day", "you", 20,
          "Let the robot make one unit, slowly, with your hand on the stop. Watch it from start to end.",
          "one unit came out right since the last change",
          "After three tries, change one thing at a time, and first what differs from home: the view, if there is a camera, the "
          "table height, the item, the start pose, the speed.",
          late=20, needs=("arm", "walk"),
          meanwhile="check it, from its pictures or from what else settles it, and save it as a rehearsal"),
    _step("bad", "The bad case", "day", "you", 10,
          "With the cell stopped, set up the deliberately bad case and have it checked. The answer has to be: not delivered.",
          "the bad case was called not delivered",
          "If it is called delivered, nothing counts until you know why.",
          late=10, needs=("first",), never=True,
          meanwhile="check it like any other unit and save it as a test"),
    _step("trials", "Twenty tries here", "day", "you", 45,
          "Five tries first, spread over the whole work area: the corners, each item, each way round. With no more than one miss, "
          "go on to twenty. Stop the robot its usual way before you reach in.",
          "20 tries since the last change are settled and no more than 4 of them missed. With a job so slow that 20 take more than "
          "45 minutes, as many as fit in that time are enough, but at least 5, with one miss at most",
          "Two misses in the first five: stop and look at where they went wrong. Five misses: no paid work. Fix one cause, write "
          "down the change, and count from zero. New training is work for tomorrow.",
          late=25, needs=("first",),
          meanwhile="check and save each try as a rehearsal, and say at which step the misses fail"),
    _step("work", "The first real work", "day", "you", 120,
          "Start real work and stay beside it. Keep a place open where the same work can be done by hand.",
          "there were about two hours of real work with somebody beside it",
          "Under half the agreed pace after an hour: take only the easiest items, leave the rest to hands, and tell the site.",
          late=30, needs=("job", "walk", "bad", "trials", "watch"),
          meanwhile="check every unit, and see that the watch notices and tells"),
    _step("drills", "Try three mishaps", "day", "site", 25,
          "From now on nothing is changed until tomorrow. Pull the internet cable, cover a camera if there is one, from outside "
          "the robot's reach, and let somebody from the site restart the cell from the card.",
          "each of them was tried and somebody from the site did the restart",
          "What did not work goes on the handover, and the cell is not left running with nobody there.",
          late=10, needs=("work",),
          note="who from the site did the restart, and what happened in each",
          meanwhile="see that the watch notices, and help to end the trouble it opens before the handover"),
    _step("handover", "Hand it over", "day", "site", 25,
          "Hold your count against the site's. Say what the cell can do and what it cannot, who is called, and when you are back "
          "tomorrow. Somebody from the site says that they have it.",
          "somebody from the site has said that they have it",
          "Leave the cell stopped rather than half handed over.",
          late=20, needs=("drills", "call", "watch"),
          note="who at the site took it, and what the two counts were",
          meanwhile="write the shift sheet and the pack for the site, and take today's extra hours out of the site's hours again"),
]
BY_ID = {step["id"]: step for step in STEPS}
# Everything that must come before a step, however far back. Only the watch counts just for the step that names it: it has to run when
# the real work begins and when the cell is handed over, and the restart that is tried between the two stops it.
NEEDS = {}
for _one in STEPS:
    NEEDS[_one["id"]] = list(dict.fromkeys(name for need in _one["needs"] for name in (*(far for far in NEEDS[need] if far != "watch"), need)))
# What was left open before the day and still has to be done on it. The rest is behind us once the day has begun.
STILL = {name for step in STEPS if step["stage"] == "day" for name in NEEDS[step["id"]] if BY_ID[name]["stage"] == "before"}
# What a robot that already stands where it will work does not need.
STANDS = ("spot", "samples", "tries", "restart", "bag", "meet", "unload", "fix", "power")
# What the files show counts only from the moment these were shown here. Before that the robot had no power, or had not moved, at this place.
# The cameras are not among them: the arm check itself asks for a better approval.
AFTER = {"stop": ("power",), "arm": ("power", "stop"), "first": ("arm",), "bad": ("arm",)}
SHOWN = {"power": "the robot was switched on here", "stop": "the stop button was tested here", "arm": "the arm check here"}

BEGIN = 'start-day by="FIRST LAST"'
STANDING = "save site standing=true"
ASK = ("Does the robot already stand where it will work?", f"- Yes: {STANDING}",
       f"- No: go on with the list below. Once you are at the site with it, the day begins: {BEGIN}", "")
GATE = "Go through this list two days before. Whatever is still open then: move the date or narrow the job. Nobody travels in hope."
KEEPS = "What was shown at the robot in the 24 hours before the day still counts."
BEGINS = f"When somebody stands at the robot, at the site, the day begins: {BEGIN}"
ANOTHER = ("Another site, or another place here? Save its hours and its people, and get its permission and a safety review of the new spot. "
           "If you bring the robot there, tick spot, samples, restart and bag before you drive.",
           f"If the robot already stands there: {STANDING}", f"Then, once somebody stands at it: {BEGIN}")
CUT = ("the second kind of item: only the easiest one runs today", "speed: let it run as slowly as it does now",
       "the connection to the Fullshift website", "the link to the site's own order system: count on a sheet of paper")
NEVER = "Never dropped, however late: " + ", ".join(step["title"][0].lower() + step["title"][1:] for step in STEPS if step["never"]) + "."
ALONE = (
    "Not on the first day. Companies that do this for a living stay for the first day, and some of them for weeks.",
    "Before the site decides that nobody has to stand beside it: 59 units in a row without a miss mean that at least 95 in 100 come out "
    "right, and 299 in a row mean 99. Twenty only show that nothing is badly wrong.",
    "Also: everybody on the list has answered a test alert, somebody can be reached all through the shift, and the site has restarted the "
    "cell without you.",
    "That is the site's decision, with the person who signed the safety review. Station does not give it.")


# ------------------------------------------------------------------------------------------------ what the files show

def _state(done, how, at=None, **more):
    """What is known of one step. "at" is when it was shown, or when it came undone. "hand" is true when a person's word settles it."""
    return dict({"done": done, "how": words(how, 400), "at": at, "hand": False, "again": False, "wrong": False, "left": None,
                 "times": [], "from": None, "under way": False}, **more)


def _day(at):
    return f"{at.astimezone():%A} {clock(at)}"


def _when(at, now):
    """at 6:37 PM, yesterday at 6:37 PM, on Monday 21 December at 6:37 PM."""
    day, days = at.astimezone(), (now.astimezone().date() - at.astimezone().date()).days
    return ("" if days == 0 else "yesterday " if days == 1 else f"on {day:%A} {day.day} {day:%B} ") + f"at {clock(at)}"


def _passed(look):
    """Did the arm check in this look pass, with a person's name on it?"""
    check = look.get("arm_check")
    return isinstance(check, dict) and check.get("passed") is True and common.is_person(check.get("by"))


class Seen:
    """The station as its files show it at this moment. Each file is read when a step asks for it, and only once."""

    def __init__(self, root, now, again=False):
        """With `again`, as if the newest start were not there, as long as nobody has said a word since."""
        self.root, self.now = Path(root), now
        written = [dict(one, at=at) for one in common.lines(self.root / "watch" / "oneday.jsonl") for at in [self.time(one.get("at"))] if at]
        # A start that another one follows before anybody said a word was a mistake. So is one that nobody ever said a word after.
        self.written = [one for one, after in zip(written, written[1:] + [None]) if one.get("event") != "start"
                        or (after.get("event") != "start" if after else not again and (now - one["at"]).total_seconds() <= OVER)]
        starts = [one for one in self.written if one.get("event") == "start"]
        over = [one for one in self.written if one.get("step") == "handover"]
        first = last = len(starts) - 1
        while first > 0 and starts[first].get("goes_on"):
            first -= 1
        self.started = starts[last]["at"] if starts else None
        self.begun = starts[first]["at"] if starts else None                 # what was shown from here on counts
        self.without = starts[first].get("without") or [] if starts else []  # what had not been done when it began
        self.finished = over[-1]["at"] if starts and over and over[-1].get("passed") and over[-1]["at"] >= self.started else None
        self.handed = over[-1].get("job") if self.finished else None         # the job that was handed over
        self.left, self.goes_on = None, False                # the day that was begun and never finished, and whether it can still go on
        if self.started and not self.finished and (now - self.started).total_seconds() > OVER:
            self.goes_on = now - self.begun <= STOOD         # from when it was shown, or a day that goes on each week would never end
            self.left, self.started, self.begun = self.started, None, None
        self.stage = "before" if not self.started else "running" if self.finished else "day"
        try:
            self.asked = self.site.get("standing")
        except (OSError, ValueError, AttributeError):
            self.asked = None
        self.asked = self.asked if isinstance(self.asked, bool) else None    # None: nobody has said whether the robot already stands there
        stood = bool(self.started and starts[first].get("standing"))         # as it was when the day began: the handover clears the setting
        self.standing = stood if self.asked is None else self.asked
        # When the day before this one was over. What was said or shown until then was about that one, perhaps at another site. Only
        # when the robot stood in its place on both days is an unfinished one no end: then it is the same place.
        self.ended = here = None
        for one in reversed(starts[:len(starts) if self.left and not self.goes_on else max(first, 0)]):
            after = next((each["at"] for each in starts if each["at"] > one["at"]), now)
            given = [each["at"] for each in over if each.get("passed") and one["at"] <= each["at"] <= after]
            if given or not (self.standing and one.get("standing")):
                self.ended = given[-1] if given else min(after, one["at"] + timedelta(seconds=OVER))
                here = after if given else self.ended        # between a handover and the next day nobody can say at which place it was
                break
        self.since = self.begun or now - KEPT
        if self.standing and (stood or self.stage == "before"):
            self.since = max((self.begun or now) - THERE, here or now - KEPT)

    def time(self, text):
        """A written time, or None when it is none. One that lies ahead was written under a wrong clock and says nothing."""
        try:
            at = moment(text)
        except (TypeError, ValueError):
            return None
        return at if at <= self.now + timedelta(minutes=2) else None

    @cached_property
    def station(self):
        return actions.station(self.root)

    @cached_property
    def looks(self):
        """The saved looks at the station with their times, the newest last."""
        found = [(self.time(one.get("recorded_utc")), one) for one in self.station.all_stations()]
        return sorted((one for one in found if one[0]), key=lambda one: one[0])

    @cached_property
    def job(self):
        return next((look["job"]["id"] for _, look in reversed(self.looks) if (look.get("job") or {}).get("id")), None)

    @cached_property
    def card(self):
        return self.station.job_called(self.job) if self.job in self.station.jobs() else {}

    @cached_property
    def site(self):
        return common.read(self.root / "watch" / "site.json", {}) or {}

    @cached_property
    def cameras(self):
        return cameras.load(self.root)

    @cached_property
    def relied(self):
        return [one for one in self.cameras if one["needed"]]

    @cached_property
    def running(self):
        """What the watch last wrote down, or {} when that is more than three minutes old: then the watch is not running."""
        kept = common.read(self.root / "watch" / "now.json", {}) or {}
        at = self.time(kept.get("at"))
        return kept if at and (self.now - at).total_seconds() <= 180 else {}

    def equipment(self, until):
        """What the newest look up to a moment that names the equipment says it is made of, by the names that setups uses."""
        named = [look["equipment"] for at, look in self.looks if at <= until and isinstance(look.get("equipment"), dict)]
        return {setups.SAME.get(key.lower(), key.lower()): value for key, value in (named[-1] if named else {}).items()
                if value and isinstance(value, str)}

    @cached_property
    def changes(self):
        """[(when, which parts, in words)]. Up to the first arm check of the day, writing something down for the first time is learning
        it. After that check the station is as it was shown, so whatever is written down then was changed. Two things are not: the
        first approval of a camera's view, and what a look at the station already said."""
        here = self.stage != "before" or self.standing
        shown = next((at for at, look in self.looks if here and at >= self.since and _passed(look)), None)
        known, out = self.equipment(shown) if shown else {}, []

        def learned(key, change, at):
            said = str(change.get("to") or "").lower()       # the very same words: "another UR5e" is not the UR5e that was there
            before = self.equipment(at).get(key, "").lower() if key in ("robot", "tool") else ""
            if before and before not in said and said not in before:
                return False                                 # a look had already named another one
            return (not shown or at <= shown or key.startswith("camera") and said.startswith("view approved")
                    or said and said == known.get(key, "").lower())
        for one in setups.every(self.root):
            at = self.time(one["at"])
            swapped = {key: change for key, change in one["changed"].items() if at and (change.get("from") or not learned(key, change, at))}
            if swapped:
                out.append((at, {key.partition(" ")[0] for key in swapped}, setups.says({"changed": swapped})))
        return out

    def changed(self, parts, after):
        """The last change to one of these parts after a moment, or None."""
        return next(((at, said) for at, which, said in reversed(self.changes) if at > after and which & set(parts)), None)

    @cached_property
    def units(self):
        """[(when it ended, kind, True | False | None)] for this job since the day began. None waits for an answer.

        The deliberately bad case tests the check itself, so there the check's own answer counts and never the word of a person who
        put it right afterwards."""
        saved, stands = self.station.everything(f"{self.since:%Y%m%dT%H%M%SZ}")
        out, self.timeless = [], 0
        for one in saved:
            if one["id"] in stands and self.job and (one.get("job") or {}).get("id") == self.job:
                at = self.time(self.station.instant(one))
                if at and at >= self.since:
                    kind = self.station.kind_of(one)
                    came = one.get("verdict") if kind == "test" else self.station.outcome(one)
                    out.append((at, kind, {"delivered": True, "not delivered": False}.get(came)))
                self.timeless += not self.station.instant(one)
        return sorted(out, key=lambda one: one[0])

    def tried(self, *kinds):
        """The units of these kinds since the last change, and a sentence when there were earlier ones that no longer count."""
        mine, change = [one for one in self.units if one[1] in kinds], self.changed(ANY, self.since)
        if not change or not any(at <= change[0] for at, _, _ in mine):
            return mine, ""
        lost = f"What came before {clock(change[0])} no longer counts: something was changed then ({change[1]})."
        return [one for one in mine if one[0] > change[0]], words(lost, 250) + " "

    def nothing(self, again=""):
        """The state of a step that waits for saved units."""
        lost = f" {self.timeless} saved without the time they ended cannot be placed on this day." if self.timeless else ""
        return _state(False, f"{again}Nothing that counts here is saved yet.{lost}", again=bool(again))

    def stop_by(self):
        """When everybody must be out, as agreed with the site for this day. Without that, the end of the site's visiting hours."""
        agreed, visits = self.site.get("stop_by"), self.site.get("visits")
        if agreed:
            hour, minute = map(int, str(agreed).split(":"))
            local = self.started.astimezone().replace(tzinfo=None)
            at = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
            at = (at if at > local else at + timedelta(days=1)).astimezone(timezone.utc)
            return at if (at - self.started).total_seconds() <= OVER else None         # a time left from another day
        found = common.stretch(visits, self.started) if visits and visits.strip().lower() not in ("always", "any time", "24/7") else None
        return found[1] if found else None


def _said(see, step, how="Nobody has said so yet."):
    """What a person said about a step that no file can show. The newest word stands."""
    if step["id"] == "stop":                                 # the monthly checks ask for the same button, so it is kept with them
        said = [dict(thing, at=see.time(one["at"]), by=one.get("by"), passed=thing["answer"] == rounds.PASSED, note=thing["says"])
                for one in common.lines(see.root / "watch" / "checks.jsonl") if one.get("round") == "by hand" and see.time(one["at"])
                for thing in one["items"] if thing["item"] == "stop button" and common.is_person(one.get("by"))]
    else:
        said = [one for one in see.written if one.get("event") == "said" and one.get("step") == step["id"]]
    begins = see.since if step["stage"] == "day" else (see.begun or see.now) - KEPT
    if step["stage"] == "before" and see.ended:              # it was about another day, and perhaps about another place
        begins = max(begins, see.ended + timedelta(seconds=1))
    last = said[-1] if said else None
    if not last:
        return _state(False, how, hand=True)
    who = f"{last['by']}, {clock(last['at'])}: {last['note'] or 'done'}"
    if last.get("here") and (see.stage == "before" or last["at"] < see.begun):
        return _state(False, "That was said about the place before this one. " + how, hand=True)
    if last["at"] < begins:
        return _state(False, "That was said for an earlier day. " + how, hand=True)
    if "job" in step["needs"] and step["stage"] == "before" and last.get("job") != see.job:
        return _state(False, "That was said for another job. It has to be said again for this one.", hand=True, again=True)
    passed, times = last["passed"] is True, [one["at"] for one in said if one["passed"] is True and one["at"] >= begins]
    return _state(passed, who if passed else f"Not right. {who}", last["at"] if passed else None, hand=True, wrong=not passed, times=times)


def _job(see, step):
    if not see.job:
        return _state(False, "No saved look at the station names a job yet.")
    title = see.card.get("title") or see.card.get("task")
    return _state(True, f"{title}.") if title else _state(False, f"The file of the job {see.job} is gone or says nothing.", again=True)


CHOOSE = ("Ask the site which it has: its own scan, a scale, a counter, or a person who checks. Then, for a person: "
          "save site settled_by=person (or " + ", ".join(f'"{way}"' if " " in way else way for way in layouts.INSTEAD if way != "person") + ")")


def _instead(see):
    return " or ".join(layouts.INSTEAD[way] for way in see.site.get("settled_by") or [])


def _eyes(see, step):
    broken = [f"{one['id']}: {one['broken']}" for one in see.cameras if one.get("broken")]
    if broken:
        return _state(False, " ".join(broken))
    if not see.relied and not _instead(see):
        return _state(False, f"No camera is saved that the job relies on, and nothing that settles a unit without one. {CHOOSE}")
    if not see.cameras:
        return _state(True, f"No camera. A unit is settled by {_instead(see)}.")
    told = layouts.advise(layouts.work_of(see.card), see.cameras, instead=see.site.get("settled_by") or ())
    missing = " and no ".join(one["view"] for one in told["missing"] if one["needed"])
    if missing and not _instead(see):
        return _state(False, f"There is no {missing} view, and nothing is saved that settles a unit without it. {CHOOSE}")
    return _state(True, f"Cameras: {', '.join(one['id'] for one in see.cameras)}." + (
        f" There is no {missing} view. What the others cannot show is settled by: {_instead(see)}." if missing else ""))


def _cameras(see, step):
    wrong, seen = [], []
    if not see.relied:
        way = _instead(see)
        return _state("not needed", f"No camera is relied on here. A unit is settled by {way}.") if way else _state(False, "No camera is saved yet.")
    for one in see.relied:
        held, why = cameras.approved(see.root, one)
        if one.get("broken") or not held:
            wrong.append((one["id"], one.get("broken") or why, cameras.folder(see.root, "views", one["id"]).is_dir()))
        elif moment(held["approved"]) < see.since:
            wrong.append((one["id"], "approved before this day began", False))
        else:
            seen.append((moment(held["approved"]), one["id"], held["by"], bool(one["marks"])))
    if wrong:
        return _state(False, " ".join(f"{name}: {why.rstrip('.')}." for name, why, _ in wrong), again=any(before for _, _, before in wrong))
    blind = " or ".join(name for _, name, _, marks in seen if not marks)
    return _state(True, f"Approved: {', '.join(f'{name} by {by}' for _, name, by, _ in seen)}." + (
        f" Station cannot tell by itself whether {blind} moves, so a person looks at it before each shift." if blind else ""), max(seen)[0])


def _versions(see, step):
    made = setups.every(see.root)
    have = {key.partition(" ")[0] for key, value in (made[-1]["parts"] if made else {}).items() if value} | set(see.equipment(see.now))
    missing = [name for name in ("robot", "tool") if name not in have] + ["software or model"] * (not have & {"software", "sdk", "program", "policy"})
    return _state(not missing, f"Not written down: {', '.join(missing)}." if missing else "Robot, tool and software are written down.")


def _answered(see, after, today=False):
    """Has everybody on the list answered a test alert after a moment? With `today`, nobody is woken who only works later: an answer
    from the last weeks is enough from them."""
    book, never, before, away, times = people.load(see.root), [], [], [], []
    for one in book["people"]:
        name, at = words(one.get("name") or one["id"], 60), see.time(one.get("drilled"))
        if not at:
            never.append(name)
        elif at >= after:
            times.append(at)
        elif today and at >= see.now - timedelta(days=people.DRILL_DAYS) and not _on_today(see, one.get("hours") or "always"):
            times.append(at)
            away.append(f" {name} works at other hours and answered {_when(at, see.now)}.")
        else:
            before.append(f"{name} answered {_when(at, see.now)}, {'before the day began' if today else 'too long ago'}. ")
    if never or before:
        return _state(False, "".join(before) + ("Send it again. " if before else "")
                      + (f"No answer to a test alert yet from {', '.join(never)}." if never else ""))
    if not times:
        return _state(False, "Nobody is on the list yet.")
    shift = rounds.shift_at(see.site, see.now)
    gap = people.reachable(book, see.now if shift["state"] == "on" else rounds.next_shift(see.site, see.now) or see.now)["say"]
    return _state(True, "Everybody on the list has answered." + "".join(away) + (f" In the next shift: {gap}" if gap else ""), max(times))


def _on_today(see, hours):
    begins = see.started or see.now
    opens = common.opens(hours, begins)
    return bool(opens and opens < begins + HERE)


def _people(see, step):
    if not see.site.get("hours"):
        return _state(False, "The site's shift hours are not saved.")
    common.hours(see.site["hours"])
    return _answered(see, see.now - timedelta(days=people.DRILL_DAYS))


def _robot(see, step):
    listed = [one["id"] for one in sources.load(see.root) if one["from"] != "outbox"] + [path.stem for path in (see.root / "outbox").glob("*.jsonl")]
    if not listed:
        said = _said(see, step, f"Nothing here reads it. Connect it, or let a person say why not and who writes down its stops: {_hint(step)}.")
        return dict(said, done="not needed") if said["done"] else said
    heard = work.logged(see.root, max(see.since, see.now - timedelta(days=1)), see.now)
    if (see.running.get("robot") or {}).get("fresh") or heard:
        return _state(True, f"Read from: {', '.join(listed)}.", moment(heard[0]["at"]) if heard else see.now)
    off = "." if see.running else ", and the watch that reads it is not running."
    return _state(False, f"{', '.join(listed)}: nothing was read since the day began{off}")


def _watch(see, step):
    if not see.running:
        return _state(False, "The watch is not running.")
    try:
        agent = oncall.settings(see.root)
    except ValueError:                                       # the watch goes on without one, and says so itself
        agent = None
    return _state(True, "It is running." if agent else "It is running. No agent is set up to look into trouble, so its fixed rules do that alone.")


def _arm(see, step):
    checks = [(at, look["arm_check"]) for at, look in see.looks if isinstance(look.get("arm_check"), dict)]
    if not checks or checks[-1][0] < see.since:
        return _state(False, "The last arm check was before this day began." if checks else "No arm check is saved yet.")
    at, check = checks[-1]
    note = words(check.get("note") or "", 200)
    if check.get("passed") is not True:
        return _state(False, f"It did not pass. {note}", wrong=True)
    by = check.get("by") if isinstance(check.get("by"), str) else ""
    if not common.is_person(by):
        return _state(False, 'It passed, but it does not say who stood at the robot. Ask that person, and save the setup again with their name as "by" in arm_check.')
    return _state(True, f"It passed, with {words(by, 60)} at the robot. {note}", at,
                  times=[when for when, look in see.looks if when >= see.since and _passed(look)])


def _count(came, usual=0):
    """May real work follow after these tries, is something wrong, and why. `came` holds True or False for each, the oldest first,
    and `usual` is how many seconds one of them usually takes: twenty of a slow unit would be the whole day.

    The limits tell a robot that has got clearly worse from one that had bad luck: when 95 in 100 come out right at home, 3 misses in
    20 happen by chance once in 13 times, 5 once in 400. Nobody can try on until it looks good: five misses in the first twenty stay.
    """
    tried, good = len(came), sum(came)
    missed, said = tried - good, f"{good} of {tried} came out right"
    if came[:20].count(False) >= 5 or missed >= 5 and missed * 5 >= tried:
        return False, True, f"{said}. That is no paid work. Fix one cause, write down what was changed, and count again from zero."
    if missed >= 2 and tried <= 5:
        return False, True, f"{said}. Stop and look at where they went wrong before you try more."
    if tried < 20 and not (tried >= 5 and missed <= 1 and tried * usual >= SLACK):
        return False, False, f"{said}. {20 - tried} more to go."
    return True, False, f"{said}, so in the long run it could be as few as {work.share(good, tried)['low'] * 100:.0f} in 100." + (
        " Real work only on the items that came out right." if missed * 10 > tried else "")


def _tries(see, step):
    """At home there are days for it, so twenty are twenty, however slow."""
    return _tally(see, *see.tried("rehearsal", "work"))


def _trials(see, step):
    """The tries after the first good unit: what it took to get that one is not held against them."""
    units, again = see.tried("rehearsal")
    first = see.states["first"]["at"] if see.states["first"]["done"] is True else None
    gaps = [(b[0] - a[0]).total_seconds() for a, b in zip(units, units[1:])]             # the middle one: a lunch break makes no slow unit
    return _tally(see, [one for one in units if first and one[0] > first], again, median_low(gaps) if gaps else 0)


def _tally(see, units, again, usual=0):
    settled = [one for one in units if one[2] is not None]
    waiting = f" {len(units) - len(settled)} more wait for a person's answer." if len(units) > len(settled) else ""
    if not settled:
        return see.nothing(again) if not waiting else _state(False, again + waiting.strip())
    fits, wrong, says_ = _count([one[2] for one in settled], usual)
    if fits:
        return _state(True, says_, settled[:20][-1][0])
    return _state(False, again + says_ + waiting, wrong=wrong, again=bool(again))


def _ground(see, name):
    """The moment from which something can have been shown here: once everything it stands on was. None while that is still open."""
    under = [see.states[need] for need in AFTER.get(name, ()) if see.states[need]["done"] != "not needed"]
    return max([see.since] + [state["from"] for state in under]) if all(state["from"] for state in under) else None


def _here(see, name, *kinds):
    """The units of these kinds since the last change and since the arm check at this place."""
    units, again = see.tried(*kinds)
    ground = _ground(see, name)
    kept = [one for one in units if ground and one[0] >= ground]
    return kept, again + ("What was saved before the arm check here does not count. " if len(kept) < len(units) else "")


def _first(see, step):
    units, again = _here(see, "first", "rehearsal", "work")
    right = next((at for at, _, good in units if good), None)
    if right:
        return _state(True, f"It came out right at {clock(right)}.", right)
    if not units:
        return see.nothing(again)
    waiting = sum(good is None for _, _, good in units)
    more = f" {waiting} of them wait for a person's answer." if waiting else ""
    return _state(False, f"{len(units)} tried since the last change, and none has come out right.{more}", wrong=len(units) - waiting >= 3)


def _bad(see, step):
    tests, again = _here(see, "bad", "test")
    if not tests:
        return see.nothing(again)
    at, _, called = tests[-1]
    if called is None:
        return _state(False, "The check could not tell. Give it a better picture or another record, and try the bad case again.")
    return _state(False, "It was called delivered. Nothing counts until you know why.", wrong=True) if called else _state(True, "It was caught.", at)


def _work(see, step):
    shown = [see.states[name]["at"] for name in ("bad", "trials") if see.states[name]["done"] is True]
    units = [one for one in see.units if one[1] == "work" and len(shown) == 2 and one[0] > max(shown)]
    if not units:
        return see.nothing()
    worked = sum(min((b[0] - a[0]).total_seconds(), PAUSE) for a, b in zip(units, units[1:]))
    right, missed, waiting = (sum(good is answer for _, _, good in units) for answer in (True, False, None))
    said = f"{len(units)} units in {spoken(worked)} of work: {right} right, {missed} not, {waiting} waiting for an answer."
    long = worked >= WORKED
    wrong = missed >= 5 and missed * 5 >= right + missed or long and missed > 0 and not right      # the limits of the twenty tries
    if wrong:
        said += " That is no paid work. Fix one cause, write down what was changed, and go on from the arm check."
    elif long and waiting * 2 > len(units):
        said += " Settle those before you hand over."
        long = False
    done = long and not wrong
    return _state(done, said, units[-1][0] if done else None, wrong=wrong, left=max(LEAST, step["minutes"] * 60 - worked), **{"under way": True})


KNOWN = {"job": _job, "eyes": _eyes, "people": _people, "tries": _tries, "versions": _versions, "robot": _robot, "cameras": _cameras, "arm": _arm,
         "watch": _watch, "call": lambda see, step: _answered(see, see.since, today=True), "first": _first, "bad": _bad,
         "trials": _trials, "work": _work}


def _known(see, step):
    """One step as it stands. A file that cannot be read never counts as done, and never hides the other steps."""
    early = step["stage"] == "day" and see.stage == "before"
    if see.standing and step["id"] in STANDS:
        return _state("not needed", "The robot already stands where it will work.")
    if early and not see.standing:
        return _state(False, "That comes on the day itself.")
    if step["stage"] == "before" and see.stage != "before" and step["id"] not in STILL:
        return _state("not needed", "The day has begun without it.")
    try:
        if see.finished and see.job == see.handed:           # the months of units since then need not be read, only what a change asks for
            if step["id"] in ("trials", "work") or step["id"] in ("first", "bad") and not see.changed(ANY, see.finished):
                return _state(True, "It was shown on the day itself.", see.finished)
        state = KNOWN.get(step["id"], _said)(see, step)
        change = see.changed(step["undone_by"], state["at"]) if state["done"] is True and state["at"] else None
        ground = _ground(see, step["id"]) if step["id"] in SHOWN else None
        if ground:                                           # made again later, it takes nothing away from what followed the first one
            state["from"] = min((at for at in state["times"] if at >= ground and not see.changed(step["undone_by"], at)), default=None)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as problem:
        return _state(False, f"This cannot be told: {words(problem, 200) or type(problem).__name__}")
    if change:
        ask = " Ask whoever signed it whether it still holds, and write down what they say." if step["id"] == "review" else ""
        how = words(f"It was right until {clock(change[0])}. Then something was changed ({change[1]}).", 400 - len(ask)) + ask
        return dict(state, done=False, again=True, at=change[0], how=how)
    if step["id"] in SHOWN and state["done"] is True and not state["from"]:
        late = next(name for name in AFTER[step["id"]] if see.states[name]["done"] != "not needed"
                    and not (see.states[name]["from"] and see.states[name]["from"] <= state["at"]))
        return dict(state, done=False, again=True, at=None, how=f"This was saved before {SHOWN[late]}. Do it again.")
    if early and state["done"] is False and not state["wrong"]:
        return dict(state, how="That comes on the day itself.", again=False)
    return state


# ------------------------------------------------------------------------------------------------ the clock

def _flow(see, slack):
    """[(step, begins, ends)] for every open step, when it goes on from here by the minutes in the table."""
    out, at = [], see.now
    reached = max([see.started] + [state["at"] for name, state in see.states.items() if state["at"] and BY_ID[name]["who"] != "agent"])
    for step in see.open:
        state, left = see.states[step["id"]], step["minutes"] * 60
        if state["left"]:
            left = state["left"]
        elif step["id"] == "work":                           # the time for repairs comes first, or what is left of it
            at = max(at, min(see.planned["work"], (at if out else reached) + timedelta(seconds=slack)))
        elif not out:                                        # some of its minutes have gone by, or all of them
            left -= (see.now - reached).total_seconds()
            see.over, left = left <= 0, max(LEAST, left)
        out.append((step["id"], at, at + timedelta(seconds=left)))
        at = out[-1][2]
    return out


def _clock(see):
    """Set the plan of the day beside how it is really going. Only what a person does takes time: an agent works beside it."""
    states = see.states
    hands = [step for step in STEPS if step["stage"] == "day" and step["who"] != "agent" and states[step["id"]]["done"] != "not needed"
             and not (states[step["id"]]["done"] is True and states[step["id"]]["at"] < see.started)]     # shown yesterday: no part of today
    see.planned, at = {}, see.started
    for step in hands:
        at += timedelta(seconds=SLACK if step["id"] == "work" and "trials" in see.planned else 0)
        see.planned[step["id"]] = at
        at += timedelta(minutes=step["minutes"])
    see.open, see.over = [step for step in hands if states[step["id"]]["done"] is False], False
    flow = _flow(see, SLACK)
    see.begins, see.ends = {name: begins for name, begins, _ in flow}, flow[-1][2] if flow else see.now
    see.late = max(0, int((see.ends - at).total_seconds()))


def _late(see, step):
    """Seconds since a step counts as late: its planned end and some grace, or the moment that what waits for it was to begin."""
    if see.stage != "day" or step["stage"] != "day" or see.states[step["id"]]["done"] is not False:
        return 0
    waits, state = see.planned.get(step["due"] or step["id"]), see.states[step["id"]]
    if not waits:
        return 0
    if state["again"] and state["at"]:                       # it was in time, and came undone only then
        waits = max(waits, state["at"])
    return max(0, int((see.now - waits).total_seconds()) - (0 if step["due"] else (step["minutes"] + step["late"]) * 60))


def _look(root, now):
    """Read the station and work out every step and, on the day, the clock."""
    see = Seen(root, now)
    see.states = {}
    for step in STEPS:
        see.states[step["id"]] = _known(see, step)
    if see.stage == "day":
        _clock(see)
        if see.states["watch"]["done"] is True and see.states["work"]["done"] is False:
            see.states["watch"] = _will_look(see, see.begins["work"])
    return see


def _will_look(see, begins):
    """The watch looks only while a shift is on. A setup by day at a site that works by night would go unwatched, and nobody would know."""
    try:
        if rounds.shift_at(see.site, begins)["state"] == "on":
            return see.states["watch"]
        hours, until = see.site.get("hours") or "always", (see.stop_by() or see.ends).astimezone()
        early = max(see.now, begins - timedelta(minutes=rounds.READY)).astimezone()        # sooner, it would call people about what is not up yet
        return _state(False, f"It is running, but it looks only during the site's hours ({words(hours, 80)}), and the real work is planned for "
                             f"{clock(begins)}. Add today to those hours, from {clock(early)} until you leave: "
                             f"save site '{{\"hours\": \"{hours}, {early:%a %H:%M}-{until:%H:%M}\"}}'")
    except (OSError, ValueError, AttributeError) as problem:
        return _state(False, f"It is running, but the site's hours cannot be read: {words(problem, 200)}")


def _fits(see):
    """What to say, and what else to drop, when the rest of the day does not fit before everybody must be out."""
    try:
        stop = see.stop_by()
    except (OSError, ValueError, AttributeError) as problem:
        return None, [f"The time by which you must be out cannot be read: {words(problem, 200)}"], []
    if not stop:
        return None, ["Nobody has saved by when you must be out. Agree it with the site: save site stop_by=17:00"], []
    if not see.open or see.ends <= stop:
        return stop, [], []
    says_ = [f"What is left ends about {clock(see.ends)}, and you must be out by {clock(stop)}."]
    repairs, flow = "the time set aside for repairs", _flow(see, 0)
    if flow[-1][2] <= stop:
        return stop, says_ + [f"It fits without {repairs}: go straight from the tries to the real work."], [repairs]
    fits = [name for name, _, ends in flow if ends <= stop]
    says_.append(f"Not everything fits, even without {repairs}. What still does is everything up to: {BY_ID[fits[-1]]['title']}." if fits else
                 "Nothing more fits today.")
    says_.append("Leave the cell stopped at the end, and agree with the site to go on tomorrow. What was shown today still counts then, if nobody "
                 "has moved or changed anything.")
    waits = "first real work" if see.states["work"]["done"] is False and "work" not in fits else "handover"
    return stop, says_, [repairs, f"the {waits}: it waits until tomorrow"]


# ------------------------------------------------------------------------------------------------ the plan

def _trouble(root, now):
    """The open trouble that nothing may go past: ([the lines], is anybody in danger)."""
    try:
        found = [one for one in incidents.every(Path(root), still_open=True) if one["level"] in ("danger", "now")]
        return [incidents.line(one, now) for one in found], any(one["level"] == "danger" for one in found)
    except (OSError, ValueError, KeyError, TypeError) as problem:
        return [f"The record of trouble cannot be read: {words(problem, 200)}"], False


def _advice(see, step):
    """The table's words for a step, made to fit this station: its cameras, how its units are settled, and whether the robot was brought here."""
    name, say, more = step["id"], step["say"], step["meanwhile"]
    if name == "cameras":
        rides = [one["id"] for one in see.relied if one["mount"] in ("arm", "moving")]
        if see.standing:
            say = ("With the robot stopped, see that each camera is fixed and cannot slip. Look at its picture: the whole work area, sharp and lit, "
                   "with nothing in the way. Then say that this is how it must look.")
            more = "show each fresh picture"
        if rides:
            home = ("", "") if see.standing else (" as at home", " as in the picture from home")
            arm = ("shows something else in each place of the arm. With the robot stopped, check only that it sits in its bracket"
                   f"{home[0]}, is sharp, and shows the fingers{home[1]}. Approve one picture now. During the arm check your agent keeps one from "
                   "each place of the arm, and you approve those before the first unit.")
            say = f"A camera on the arm {arm}" if len(rides) == len(see.relied) else f"{say} But a camera on the arm ({', '.join(rides)}) {arm}"
    elif name == "versions" and see.standing:
        say = ("Write down the versions of robot, tool, software and model, the table height, the start pose, and for any camera its name, picture "
               "size and exposure. Nothing is updated after this.")
    elif name == "walk" and see.standing:                    # nobody has set it down and pushed it today
        say += " Push the robot's base by hand as well: it must not move."
    elif name == "bad":
        ways, case = see.site.get("settled_by") or [], words(see.card.get("test") or "", 200).rstrip(".")
        if not see.relied and ways:
            say = say.replace("have it checked", f"have it judged the way a unit is settled here: by {_instead(see)}")
        if case:                                             # what the job itself says of the answer is not said twice
            say = (say.partition(" The answer has to be")[0] if "not delivered" in case.lower() else say) + f" Here: {case}."
        if "person" in ways:
            say += " If a person judges it, then somebody who did not set it up."
    return say, more


def plan(root, now):
    """Where the day stands: {"stage","started","ends","stop","now","beside","steps","late_s","cut","ready","why not","notes","alone", ...}.

    "stage" is before, day, or running once the cell was handed over. "now" is the one next step for a person, or None when there
    is nothing for hands to do. "beside" is what an agent can do at the same time. "ready" says whether real work may begin with
    somebody beside it, and "why not" what is missing. "stop" is when everybody must be out. "alone" is advice for a later day.
    "standing" says whether the robot already stood in its place, and "ask" whether somebody still has to be asked that. "danger" is
    true while somebody may be hurt: then there is no next step. "under way" is true once real work was done, and "over" when a step
    has used up its minutes.
    """
    see = _look(root, now)
    states, day = see.states, see.stage == "day"

    def open_(name):
        return states[name]["done"] is False
    under = day and states["work"]["under way"]              # whoever stands beside a running robot stays there, whatever the watch does
    lines, danger = _trouble(root, now)
    can = [step for step in STEPS if open_(step["id"]) and not danger
           and not any(open_(need) for need in NEEDS[step["id"]] if not (under and step["id"] == "work" and need == "watch"))
           and (see.stage != "before" or step["stage"] == "before")]
    # On the day, first whatever hands can do there. Somebody else's signature may come while that goes on.
    hands = sorted((step for step in can if step["who"] != "agent"), key=lambda step: see.stage != "before" and step["stage"] == "before")
    stop, notes, cut = _fits(see) if day else (None, [], [])
    late = see.late if day else 0
    if see.left:
        notes.append(f"The day that began {_day(see.left)} was not finished." + (
            f" Same place, and nobody has touched the robot since? Then it can go on, and what was shown then still counts: {BEGIN} goes_on=true"
            if see.goes_on else f" Begin a new one when you are at the robot: {BEGIN}"))
        if see.goes_on:
            notes.append(f"If not, a new day begins, and what was shown then may have to be shown again: {BEGIN} goes_on=false")
    missing = [f"{BY_ID[name]['title']} ({name})" for name in ("permission", "review") if day and open_(name)]
    if missing:
        notes.insert(0, f"The robot may not move yet. Still missing: {' and '.join(missing)}. The times below hold only if that comes in time.")
    if day and see.without and open_("first"):
        new = BY_ID["tries"]["title"] in see.without
        notes.append(f"This day began without: {', '.join(see.without)}."
                     + (" Nobody has seen yet that the robot can do this job, so expect the first units to take longer." if new else ""))
    if see.stage == "before":                                # tested where it already stands, before the day has begun
        notes += [f"{step['title']}: {states[step['id']]['how']} {step['then']}" for step in STEPS
                  if step["stage"] == "day" and states[step["id"]]["wrong"]]
    why = ["The day at the site has not begun."] if see.stage == "before" else [
        f"{BY_ID[name]['title']}: {states[name]['how']}" for name in [*NEEDS["work"], "work"]
        if open_(name) and (name != "work" or states[name]["wrong"])]
    trouble = [f"Trouble comes first: {line}." for line in lines]
    why, notes = why + trouble, trouble[:3] + ([] if danger else notes)

    def shown(step):
        state, name = states[step["id"]], step["id"]
        begins = see.begins.get(step["due"] if step["due"] in BY_ID else name) if day and state["done"] is False else None
        return {**{key: step[key] for key in ("id", "title", "stage", "who", "minutes")},
                **{key: state[key] for key in ("done", "how", "again", "wrong")}, "by_hand": state["hand"],
                "at": stamp(begins) if begins else None, "late_s": _late(see, step)}

    def told(step):
        name = step["id"]
        try:
            say, more = _advice(see, step)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):   # a file it asks for cannot be read, and its own step says so
            say, more = step["say"], step["meanwhile"]
        if name == "work" and states["work"]["wrong"]:
            say = "Stop the real work. Too much of it goes wrong."
        elif lines and name in ("work", "handover"):
            say = ("Do not hand it over yet" if name == "handover" else "Start no new unit" if under else "Do not start real work yet") + (
                f". First end the open trouble: {'; '.join(lines[:3])}. To see what is missing: trouble")
        elif name == "work" and open_("watch"):
            how = states["watch"]["how"].replace("It is running, but", "The watch is running, but")
            say = f"{how} Stay beside the robot with your hand near the stop, and start no new unit until it runs again."
        return {**shown(step), "say": say, "done when": step["done"], "meanwhile": more, "tick": _hint(step) if states[name]["hand"] else None,
                **{key: step[key] for key in ("then", "never", "due", "note")}}
    return {"stage": see.stage, "at": stamp(now), "started": stamp(see.started) if see.started else None, "ends": stamp(see.ends) if day else None,
            "stop": stamp(stop) if stop else None, "now": told(hands[0]) if hands else None,
            "beside": [told(step) for step in can if step["who"] == "agent"], "steps": [shown(step) for step in STEPS], "late_s": late,
            "cut": [*CUT, *cut] if late > LEAST or cut else [], "ready": not why, "why not": why, "notes": notes, "alone": list(ALONE),
            "standing": see.standing, "ask": see.stage == "before" and see.asked is None and not see.goes_on and not danger,
            "danger": danger, "under way": under, "over": day and see.over}


def _hint(step):
    """How a person's word on a step is written down."""
    return f'tick {step["id"]} by="FIRST LAST" passed=true note="WHAT THEY SAW"'


def _low(title):
    return title[0].lower() + title[1:]


def says(plan):
    """The plan in plain words, at most some twenty-five lines: where we are, the next thing, what runs beside it, what is late."""
    def named(one):                                          # with its id where a person's word is what it waits for
        return one["title"] + (f" ({one['id']})" if one["by_hand"] else "")
    stage, next_, late, every = plan["stage"], plan["now"], plan["late_s"] > LEAST, {one["id"]: one for one in plan["steps"]}
    mine = [one for one in plan["steps"] if one["stage"] == ("before" if stage == "before" else "day") and one["done"] != "not needed"]
    done = f"{sum(one['done'] is True for one in mine)} of {len(mine)} steps are done"
    if stage == "before":
        out = [*(ASK if plan["ask"] else ()), f"Before the day at the site. {done}."]
    elif stage == "day":
        agreed = every["meet"]["done"] is not False
        ends = f"{clock(plan['ends'])} at the earliest" if plan["over"] else f"about {clock(plan['ends'])}"
        out = [f"The day at the site, {clock(plan['at'])}. It began at {clock(plan['started'])}. {done}. The end is {ends}"
               + (f", {spoken(plan['late_s'])} later than planned" if late else "")
               + (", if this step is done in five minutes." if plan["over"] else ".")
               + ("" if not plan["stop"] else f" You must be out by {clock(plan['stop'])}." if agreed else
                  f" The settings say that you must be out by {clock(plan['stop'])}. Ask the site whether that is right for today.")]
    else:
        out = ["The cell has been handed over. From now on each shift has its own rounds."]
    out += plan["notes"]
    if plan["danger"]:                                       # nothing else is worth reading now
        return "\n".join(out + ["", "Stop here. Somebody may get hurt. Leave the cell, and keep everybody away from it.",
                                "If anybody is hurt, or there is smoke or fire, call the emergency number first.", "Then see what to do: trouble"])
    if next_:
        whose = {"you": "for you", "site": "with the site"}.get(next_["who"], f"for {next_['who']}")
        out += ["", f"Next, {whose}: {next_['title']} ({next_['minutes']} min)", next_["say"],
                f"It is done when {next_['done when']}." + (" It is never skipped." if next_["never"] else "")]
        if next_["again"] or next_["wrong"] or not next_["by_hand"]:
            out.append(f"So far: {next_['how']}")
        if next_["late_s"] or next_["wrong"]:
            out.append((f"This is {spoken(next_['late_s'])} late. " if next_["late_s"] else "") + next_["then"])
        if next_["meanwhile"]:
            out.append(f"Meanwhile your agent will {next_['meanwhile']}.")
        if next_["tick"]:
            out.append(f"When a person says how it went: {next_['tick']} (passed=false when it is not right)."
                       + (f" The note says {next_['note']}." if next_["note"] else ""))
    elif stage == "before":
        out += ["", "Everything is done. Say so when you stand at the robot: then the day begins." if not plan["beside"] else
                "Nothing for your hands right now."]
    elif stage == "day":
        out += ["", "Nothing for your hands until your agent is through with what is below."]
    if plan["beside"]:
        out += ["", "Your agent can do now:"]
        out += [f"- {named(one)}. {one['how']}" + (f" This is {spoken(one['late_s'])} late." if one["late_s"] else "") for one in plan["beside"][:4]]
    if stage == "before":
        others = [named(one) for one in mine if one["done"] is False and one["who"] != "agent" and one["id"] != (next_ or {}).get("id")]
        early = [_low(one["title"]) for one in plan["steps"] if one["stage"] == "day" and one["done"] is True and one["who"] != "agent"]
        out += ["", f"Also still open: {', '.join(others)}."] if others else []
        out += ["", f"Already shown at the robot, and it counts if the day begins within a day: {', '.join(early)}."] if early else []
        out += [KEEPS] if plan["standing"] else [GATE] if any(one["done"] is False for one in mine) else []
        return "\n".join(out if BEGIN in "\n".join(out) else out + [BEGINS])
    again = [one for one in plan["steps"] if one["again"] and one["id"] != (next_ or {}).get("id")]
    out += [""] + [f"Open again: {one['title']}. {one['how']}" for one in again[:3]] if again else []
    if plan["cut"]:
        out += ["", f"Drop first, in this order: {'; '.join(plan['cut'])}.", NEVER]
    if stage == "running":
        out += ["", *[f"Real work should wait. {why}" for why in plan["why not"] if why not in plan["notes"]][:3],
                "May it run with nobody beside it?", *plan["alone"], "", *ANOTHER]
    elif plan["ready"]:
        out += ["", "Nothing stands in the way of real work, with somebody beside it."] if every["work"]["done"] is False else []
    else:
        left = [_low(one["title"]) for one in plan["steps"] if one["id"] in NEEDS["work"] and one["done"] is False]
        out += ["", ("Start no new unit yet." if plan["under way"] else "Real work may not begin yet.")
                + (f" Still to do: {', '.join(left)}." if left else "")]
    return "\n".join(out)


# ------------------------------------------------------------------------------------------------ what people say

def _person(by):
    by = words(by, 60) if isinstance(by, str) else ""
    if not common.is_person(by):
        raise ValueError("This rests on a person's word. Give that person's first and last name: by=\"FIRST LAST\"")
    return by


def start(root, now, by, goes_on=None):
    """The day at the site begins. `by` is the person who is there. Returns the plan.

    Everything of the day is then shown afresh: what passed at home or at another site says nothing about this one. With goes_on,
    that person says that the robot has stood where it was since the last unfinished day and that nobody touched it. Then what was
    shown on that day still counts, and only the clock begins again. When the site's setting "standing" says that the robot already
    stood in its place, what was shown there in the 24 hours before counts too.
    """
    by, see = _person(by), Seen(root, now, again=True)
    if see.stage == "day":
        raise ValueError(f"The day began at {clock(see.started)} and is under way. It goes on.")
    if see.goes_on and goes_on is None:
        raise ValueError(f"The day that began {_day(see.left)} was not finished. Is it the same place, and has nobody touched the robot since? Then it "
                         f"goes on: {BEGIN} goes_on=true. If not, a new day begins, and what was shown then may have to be shown again: {BEGIN} goes_on=false")
    goes_on = goes_on is True
    if goes_on and not see.goes_on:
        raise ValueError(f"There is no unfinished day here that began in the last {STOOD.days} days, so nothing can go on. Begin a new one: {BEGIN}")
    if see.stage == "running":                               # a new day after a handover: nothing that was said before it was about this one
        see.stage, see.begun, see.since, see.standing = "before", None, now - KEPT, see.asked is True
        see.ended, see.finished = see.finished, None
    without = [step["title"] for step in STEPS if step["stage"] == "before" and step["id"] not in STILL and _known(see, step)["done"] is False]
    common.append(Path(root) / "watch" / "oneday.jsonl",
                  {"at": stamp(now), "event": "start", "by": by, "goes_on": goes_on, "standing": see.standing, "without": without})
    return plan(root, now)


def tick_off(root, now, step, by, note="", passed=None):
    """A person says that a step is done, or with passed=False that it is not right. Returns the plan.

    A step that keeps people safe needs one of the two said outright: a failed test must never be written down as passed by default.

    Only for what no file can show: everything else is refused, with what would show it. It needs the name of the person whose
    word it is. Station refuses the usual names of agents, but it cannot check a name. Whoever calls this answers for having asked
    that person, and an agent never gives a name for something that nobody has told it.
    """
    if passed is not None and not isinstance(passed, bool):
        raise ValueError("Say with true or false whether it passed.")
    if step not in BY_ID:
        raise ValueError(f"There is no step {words(step, 40)}. There are: {', '.join(BY_ID)}.")
    one, by, note, see = BY_ID[step], _person(by), words(note or ""), _look(root, now)
    state = see.states[step]
    if one["stage"] == "day" and see.stage == "before" and not (step == "stop" and see.standing):
        raise ValueError(f"The day at the site has not begun. When somebody stands at the robot, begin it: {BEGIN}." + (
            f" If the robot already stands where it will work, say that first: {STANDING}" if see.asked is None else ""))
    if step == "handover" and see.finished:
        raise ValueError("The cell was handed over. What is not right about it now is trouble to report, or a new day to begin.")
    ahead = see.stage == "running" and one["stage"] == "before" and step not in KNOWN       # for the next place
    if not state["hand"] and not ahead:
        raise ValueError(f"{one['title']} is not needed here. {state['how']}" if state["done"] == "not needed" else
                         f"Nobody can tick this off: the station's own files show it. It is done when {one['done']}. So far: {state['how']}")
    if passed is not False:
        first = [BY_ID[name] for name in NEEDS[step] if see.states[name]["done"] is False]
        if step == "stop" and see.states["power"]["done"] is not False:
            first = []                                       # the button can be tested whenever the robot has power
        if first:
            begin = first[0]
            how = f"When a person says that it is done: {_hint(begin)}" if see.states[begin["id"]]["hand"] else f"It is done when {begin['done']}."
            raise ValueError(f"First: {', '.join(need['title'] for need in first)}. Begin with: {begin['title']}. {how}")
        if passed is None and one["never"]:
            raise ValueError("This keeps people safe, so say how it went: passed=true when it was right, passed=false when it was not. "
                             f"So: {_hint(one)}")
        if one["note"] and not note:
            raise ValueError(f"Write down {one['note']}. So: {_hint(one)}")
        trouble = _trouble(root, now)[0] if step == "handover" else []
        if trouble:
            raise ValueError(f"It cannot be handed over while there is trouble: {'; '.join(trouble[:3])}. What is missing: trouble. "
                             "When that takes too long today, leave the cell stopped and go on tomorrow.")
    passed = passed is not False
    if step == "stop":
        rounds.by_hand(root, now, "stop button", rounds.PASSED if passed else rounds.FAILED, by, note)
    said = {"at": stamp(now), "event": "said", "step": step, "by": by, "note": note, "passed": passed, "job": see.job}
    if see.stage == "running" and state["again"] and state["at"]:        # said again after a change, so it is about this place and not the next one
        said["here"] = True
    common.append(Path(root) / "watch" / "oneday.jsonl", said)           # the stop button too: a day on which it was tested was no mistake
    if step == "handover" and passed:
        _clear(root)
    return plan(root, now)


def _clear(root):
    """Take out of the site's settings what was true for this day only. Left there, it would be believed at the next site."""
    path = Path(root) / "watch" / "site.json"
    try:
        site = common.read(path, {}) or {}
        if {"stop_by", "standing"} & set(site):
            common.write(path, {key: value for key, value in site.items() if key not in ("stop_by", "standing")})
    except (OSError, ValueError, TypeError):                 # the handover itself is written down, and `doctor` says what is wrong with the file
        pass
