"""Whole nights with a clock that is only an argument, and real sends against a pretend web on this computer."""
import copy
import json
import random
import re
import tempfile
import unittest
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path

import channels
import common
import people as watch
from common import stamp
from kinds import KINDS
from test_channels import KEYS, Web


def at(hour, minute=0, day=22):
    """A moment on Tuesday 22 December 2026, in this computer's own zone, whatever that is."""
    return datetime(2026, 12, day, hour, minute).astimezone()


def person(name, roles, *ways, hours="always", **more):
    return dict({"id": name.lower(), "name": name, "roles": roles, "hours": hours, "may": ["look"], "channels": [{"by": by} for by in ways]}, **more)


def everybody():
    return {"people": [person("Sam", ["operator"], "pushover", "email"), person("Alex", ["backup"], "ntfy"),
                       person("Dana", ["floor"], "telegram", hours="06:00-14:00"), person("Fay", ["facility"], "ntfy", hours="Mon-Fri 08:00-17:00"),
                       person("Eng", ["engineer"], "email"), person("Olive", ["orders"], "email", hours="Mon-Fri 08:00-17:00")]}


def trouble(name="i-1", kind="robot_stopped", opened=None, **more):
    return dict({"id": name, "kind": kind, "level": KINDS[kind]["level"], "title": KINDS[kind]["title"], "seen": "It stopped.", "part": None,
                 "opened": stamp(opened), "step": "noticed", "owner": None, "closed": None, "again": 0, "told": []}, **more)


class Night:
    """Runs the clock and writes down who was told: (minutes since the start, person, channel, kind, loud)."""

    def __init__(self, start, people=None):
        self.start = self.now = start
        self.people, self.memory, self.troubles, self.log, self.lines = people or everybody(), {}, [], [], []

    def add(self, *given, **more):
        self.troubles.append(trouble(*given, **dict({"opened": self.now}, **more)))
        return self.troubles[-1]

    def run(self, minutes, step=30):
        end = self.now + timedelta(minutes=minutes)
        while self.now < end:
            self.tick()
            self.now += timedelta(seconds=step)
        return self.log

    def tick(self):
        for one in self.troubles:
            sends = watch.plan(one, self.people, self.now, self.memory)
            for send in sends:
                one["told"].append({key: send[key] for key in ("person", "channel", "kind", "loud")} | {"at": stamp(self.now)})
                self.log.append((round((self.now - self.start).total_seconds() / 60, 1), send["person"], send["channel"], send["kind"], send["loud"]))
                if send["person"] != watch.HERE and send["kind"] != "cleared":
                    self.lines.append(dict(send, incident=one["id"], when=self.now))
        self.memory = json.loads(json.dumps(self.memory))                                   # it is kept in a file between two turns

    def told(self, *names):
        return [one for one in self.log if (one[1] in names if names else one[1] != watch.HERE)]


class WhoIsTold(unittest.TestCase):
    def test_the_ladder(self):
        night = Night(at(9))
        night.add()
        night.run(300)
        self.assertEqual(night.log, [
            (0.5, "station", "screen", "first", True), (0.5, "sam", "pushover", "first", True), (5.5, "sam", "pushover", "louder", True),
            (10.5, "alex", "ntfy", "backup", True), (10.5, "dana", "telegram", "floor", True), (15.5, "alex", "ntfy", "louder", True),
            (60.5, "station", "screen", "gave up", False)])

    def test_trouble_that_comes_back_rings_however_often_it_rang_before(self):
        people_ = {"people": [person("Sam", ["operator"], "ntfy")]}
        night = Night(at(22), people_)
        one = night.add()
        night.run(2)
        one["owner"] = {"person": "sam", "at": stamp(night.now)}
        one["told"].append({"person": "sam", "channel": "ntfy", "kind": "waits", "at": stamp(night.now + timedelta(seconds=10)), "loud": False})
        for _ in range(3):                                   # it is right for a while, and then it is not
            night.run(1)
            before = len(night.told("sam"))
            one.update(owner=None, again=one["again"] + 1, back=stamp(night.now))
            night.run(20)
            self.assertGreaterEqual(len(night.told("sam")) - before, 1, "a quiet message, or an earlier ring, used up this one")
        self.assertEqual([loud for *_, loud in night.told("sam")][:3], [True] * 3)

    def test_where_the_ring_is_used_up_the_other_way_is_used_once(self):
        night = Night(at(22), {"people": [person("Sam", ["operator"], "ntfy", "email")]})
        one = night.add()
        one["told"] += [{"person": "sam", "channel": "ntfy", "kind": "first", "at": stamp(night.now - timedelta(minutes=minutes)), "loud": True} for minutes in (60, 55)]
        one["back"] = stamp(night.now)
        night.run(30)
        self.assertEqual([(by, loud) for _, _, by, _, loud in night.told("sam")], [("ntfy", True), ("email", True)])

    def test_danger_that_somebody_had_at_once_is_still_said_to_the_others_later(self):
        night = Night(at(22))
        one = night.add(kind="someone_hurt")
        one["owner"] = {"person": "sam", "at": stamp(night.now)}                            # in the same second: about something from before
        night.run(1)
        self.assertGreaterEqual({name for _, name, *_ in night.told()}, {"sam", "alex", "dana"})
        night = Night(at(22))
        one = night.add(kind="someone_hurt")
        night.memory["incidents"] = {one["id"]: {"cannot": [], "answered": {}, "again": 0, "seen": stamp(night.now), "danger": stamp(night.now)}}
        one["owner"] = {"person": "sam", "at": stamp(night.now + timedelta(seconds=1))}     # before anybody else was told
        night.run(29)
        self.assertEqual(night.told(), [])
        night.run(5)
        self.assertGreaterEqual({(name, kind) for _, name, _, kind, _ in night.told()}, {("sam", "still open"), ("alex", "still open"), ("dana", "still open")})

    def test_a_channel_that_nobody_knows_any_more_stops_no_call(self):
        night = Night(at(9))
        one = night.add()
        night.run(2)
        one["told"][-1]["channel"] = "ntfyy"
        night.run(20)
        self.assertIn("alex", [name for _, name, *_ in night.told()])

    def test_what_clears_by_itself_is_told_to_nobody(self):
        night = Night(at(9))
        one = night.add()
        night.run(0.4, step=10)
        one["closed"] = stamp(night.now)
        self.assertEqual(night.run(60), [])

    def test_an_answer_stops_the_ladder_and_silence_after_it_does_not(self):
        night = Night(at(15))
        one = night.add()
        night.run(2)
        one["owner"] = {"person": "sam", "at": stamp(night.now)}                            # two minutes in
        night.run(29)
        self.assertEqual(len(night.told()), 1)
        night.run(20)
        self.assertEqual(night.told()[1:], [(32, "sam", "pushover", "still open", True), (37, "sam", "pushover", "louder", True),
                                            (42, "alex", "ntfy", "backup", True), (47, "alex", "ntfy", "louder", True)])
        one["owner"] = {"person": "sam", "at": stamp(night.now)}                            # still on it: 30 more minutes of peace
        before = len(night.told())
        night.run(29)
        self.assertEqual(len(night.told()), before)
        night.run(2)
        self.assertEqual(night.told()[-1][3], "still open")

    def test_cannot_and_unreachable_do_not_cost_ten_minutes(self):
        night = Night(at(15))
        one = night.add()
        night.run(1)
        night.memory["incidents"][one["id"]]["cannot"].append("sam")
        night.run(1)
        self.assertEqual([(line[0], line[1]) for line in night.told()], [(0.5, "sam"), (1, "alex")])
        night = Night(at(15))
        night.memory["down"] = {f"sam/{by}": {"at": stamp(at(15)), "wait": 600, "why": "x"} for by in ("pushover", "email")}
        night.add()
        night.run(1)
        self.assertEqual([line[1] for line in night.told()], ["alex"])

    def test_the_night_test(self):
        """Nobody can get in before 6, and it matters at 7: one quiet message now, one that wakes at 5:30."""
        night = Night(at(2))
        one = night.add(help_only_from=stamp(at(6)), matters_by=stamp(at(7)))
        night.run(200)
        self.assertEqual(night.log, [(0.5, "station", "screen", "first", False), (0.5, "sam", "pushover", "first", False)])
        night.run(20)
        self.assertEqual(night.told()[1], (210, "sam", "pushover", "louder", True))
        self.assertIn("Nobody can get to it before 6:00 AM", watch.words(one, night.people["people"][0], "first", {}, at(2))["text"])
        night = Night(at(2))                                                                # nothing depends on it: let them sleep until the door opens
        night.add(help_only_from=stamp(at(6)))
        night.run(300)
        self.assertEqual([line[0] for line in night.told("sam") if line[4]][0], 240)
        night = Night(at(2))                                                                # "I have it, in the morning" is not asked again at 2:30
        one = night.add(help_only_from=stamp(at(6)))
        night.run(5)
        one["owner"] = {"person": "sam", "at": stamp(night.now)}
        night.run(230)
        self.assertEqual(len(night.told()), 1)
        night.run(10)
        self.assertEqual(night.told()[-1], (240, "sam", "pushover", "still open", True))

    def test_a_moment_that_keeps_moving_away_still_comes(self):
        """The first moment somebody could be there includes the drive, so it moves with the clock."""
        for start, travel, first in ((at(2), 45, 0.5), (at(2), 120, 120), (at(14), 24 * 60, 0.5), (at(2), 24 * 60, 300)):
            night = Night(start)
            one = night.add()
            while night.now < start + timedelta(minutes=320):
                one["help_only_from"] = stamp(night.now + timedelta(minutes=travel))
                night.run(1)
            self.assertEqual([line[0] for line in night.told("sam") if line[4]][0], first)

    def test_danger_waits_for_nothing(self):
        night = Night(at(3))
        night.memory["stop"] = {"until": stamp(at(6))}
        for n in range(3):                                                                  # and nobody has any budget left
            for name in ("sam", "alex"):
                night.memory.setdefault("loud", {}).setdefault(name, {})[f"old-{n}"] = stamp(night.now)
        night.add("now-1")
        night.add("bad-1", "person_in_area", help_only_from=stamp(at(8)))
        night.tick()
        first = {line[1:] for line in night.log}
        self.assertEqual(first, {("station", "screen", "first", True), ("sam", "pushover", "first", True), ("sam", "email", "first", True),
                                 ("alex", "ntfy", "first", True), ("dana", "telegram", "first", True), ("fay", "ntfy", "first", True)})
        night.run(59)
        again = [line for line in night.told("dana")]
        self.assertEqual([line[0] for line in again], [5 * n for n in range(12)])           # off shift, and still every five minutes
        self.assertEqual({line[2] for line in night.told("sam") if line[3] == "louder"}, {"pushover"})
        night.troubles[1]["owner"] = {"person": "dana", "at": stamp(night.now)}
        count = len(night.log)
        night.run(29)
        self.assertEqual(len(night.log), count)
        night.run(5)
        self.assertGreater(len(night.log), count)
        self.assertFalse(any(line[1] in ("eng", "olive") for line in night.log))

    def test_trouble_that_becomes_dangerous_starts_over(self):
        night = Night(at(15))
        one = night.add()
        night.run(2)
        one["owner"] = {"person": "sam", "at": stamp(night.now)}
        night.run(2)
        one["level"] = "danger"
        before = len(night.log)
        night.tick()
        self.assertEqual({line[1] for line in night.log[before:]}, {"station", "sam", "alex", "dana", "fay"})

    def test_a_planned_stop_ends_and_has_an_end(self):
        night = Night(at(1))
        night.memory["stop"] = {"until": stamp(at(3))}
        night.add()
        night.add("i-2", "camera_moved")
        self.assertEqual(night.run(120), [])
        night.run(1)
        self.assertEqual([line[1] for line in night.told()], ["sam", "sam"])
        night = Night(at(1))
        night.memory["stop"] = {"until": stamp(at(1) + timedelta(days=400))}                # nobody plans that
        night.add()
        self.assertTrue(night.run(2))

    def test_two_loud_incidents_in_twelve_hours_and_then_quiet_ones(self):
        night = Night(at(10, day=21))
        for n in range(4):
            one = night.add(f"i-{n}")
            night.run(3)
            one["owner"] = {"person": "sam", "at": stamp(night.now)}
            one["closed"] = stamp(night.now)
            night.run(57)
        asked = [line for line in night.told("sam") if line[3] == "first"]
        self.assertEqual([line[4] for line in asked], [True, True, False, False])
        self.assertEqual(len([line for line in night.told("sam") if line[4]]), 2)          # each was answered within three minutes
        night.run(9 * 60, step=300)
        night.add("later")
        night.run(2)
        self.assertTrue(night.told("sam")[-1][4])

    def test_the_limits_spare_people_and_never_leave_trouble_untold(self):
        """Six troubles in one night and nobody answers. The first two ring at once, and the others ring too, five minutes after a quiet word."""
        night = Night(at(22), {"people": [person("Sam", ["operator"], "pushover")]})
        for n in range(6):
            night.add(f"i-{n}")
            night.run(60)
        heard = [[(line["kind"], line["loud"]) for line in night.lines if line["incident"] == f"i-{n}"] for n in range(6)]
        self.assertEqual(heard, [[("first", True), ("louder", True)]] * 2 + [[("first", False), ("louder", True)]] * 4)

    def test_somebody_with_nothing_but_text_messages_hears_of_the_third_trouble_too(self):
        reader = person("Sam", ["operator"], "sms")
        night = Night(at(22), {"people": [reader]})
        for n in range(4):
            night.add(f"i-{n}")
            night.run(3)
            night.troubles[-1]["closed"] = stamp(night.now)
            night.run(57)
        self.assertEqual([line["loud"] for line in night.lines], [True] * 4)

    def test_work_that_waits_for_a_word_is_told_however_much_there_was_today(self):
        night = Night(at(9))
        for n in range(6):
            night.add(f"i-{n}", "success_falling")
        night.run(5)
        self.assertEqual(len(night.told("sam")), watch.QUIET)                               # what can wait stops there
        night.add("last", "success_falling", waits=stamp(night.now))
        night.run(2)
        self.assertEqual(night.told("sam")[-1][3], "waits")

    def test_an_email_that_wakes_nobody_does_not_use_up_the_calls(self):
        night = Night(at(2), {"people": [person("Sam", ["operator"], "ntfy", "email")]})
        night.memory["down"] = {"sam/ntfy": {"at": stamp(at(2)), "wait": 1200, "why": "busy"}}
        night.add()
        night.run(60)
        self.assertEqual([line[2] for line in night.told()], ["email", "email", "ntfy", "ntfy"])
        self.assertEqual([line[0] for line in night.told()][2:], [20, 25])                  # as soon as it works again, and once louder

    def test_trouble_that_comes_back_rings_again(self):
        night = Night(at(1), {"people": [person("Sam", ["operator"], "ntfy")]})
        one = night.add()
        night.run(20)
        one["closed"] = stamp(night.now)
        night.run(10)
        one.update(closed=None, again=1)
        night.run(20)
        self.assertEqual([line[3] for line in night.told()], ["first", "louder", "cleared", "first", "louder"])

    def test_whoever_said_it_was_fixed_hears_first_that_it_is_not(self):
        night = Night(at(1), {"people": [person("Lee", ["operator"], "ntfy"), person("Sam", ["operator"], "ntfy")]})
        one = night.add()
        night.run(4)
        before = len(night.told())
        one["claimed"] = {"person": "sam", "at": stamp(night.now)}
        night.run(1)
        one["unheld"] = dict(one["claimed"], seen=stamp(night.now))
        night.run(11)
        self.assertEqual([(line[1], line[3]) for line in night.told()[before:]], [("sam", "not fixed"), ("sam", "louder"), ("lee", "backup")])

    def test_what_only_waits_for_a_word_is_said_once_and_quietly(self):
        night = Night(at(1))
        one = night.add()
        night.run(12)
        before = len(night.told())
        one.update(level="today", waits=stamp(night.now), claimed={"person": "alex", "at": stamp(night.now)})       # and still up
        night.run(600, step=60)
        self.assertEqual([line[1:] for line in night.told()[before:]], [("alex", "ntfy", "waits", False)])
        one.update(waits=stamp(night.now), claimed=None, told=[])                           # nobody said so: the operator, by day
        night.run(5)
        self.assertEqual(night.told()[-1][1:], ("sam", "pushover", "waits", False))

    def test_a_flood_is_one_message(self):
        night = Night(at(9))
        for n in range(12):
            night.add(f"i-{n}", ("jam", "camera_moved", "camera_dark", "robot_silent")[n % 4])
        night.run(4)
        self.assertEqual([line[1:4] for line in night.told()], [("sam", "pushover", "flood")])
        speaker = next(one for one in night.troubles if one["told"])
        self.assertIn("Many things failed at once", watch.words(speaker, night.people["people"][0], "flood", {}, night.now)["text"])
        for one in night.troubles:
            one["closed"] = stamp(night.now)
        night.run(20)
        self.assertEqual([line[3] for line in night.told()], ["flood", "cleared"])

    def test_what_is_hidden_behind_a_flood_comes_out_again(self):
        night = Night(at(9))
        for n in range(11):
            night.add(f"i-{n}", "jam")
        night.run(15)
        spoke = next(one for one in night.troubles if one["told"])
        night.troubles.remove(spoke)                                                        # it is not there any more to speak for the rest
        before = len(night.told())
        night.run(20)
        self.assertGreater(len(night.told()), before)

    def test_today_waits_for_working_hours_and_is_said_once(self):
        night = Night(at(2))
        night.add(kind="success_falling")
        night.add("i-2", "records_stale")
        night.run(14 * 60, step=60)
        self.assertEqual(night.told(), [(300, "sam", "pushover", "first", False), (360, "olive", "email", "first", False)])

    def test_today_goes_to_the_next_person_only_after_a_no(self):
        night = Night(at(9))
        one = night.add(kind="records_stale")
        night.run(5)
        night.memory["incidents"][one["id"]]["cannot"].append("olive")
        night.run(60)
        self.assertEqual([line[1] for line in night.told()], ["olive", "sam"])

    def test_record_is_told_to_nobody(self):
        night = Night(at(9))
        night.add(kind="robot_by_hand")
        self.assertEqual(night.run(120), [])

    def test_nobody_hears_of_it_after_their_shift(self):
        night = Night(at(13, 30))
        one = night.add(kind="output_full")                                                 # Dana goes home at 14:00
        night.run(20)
        self.assertEqual(night.told()[0][1:4], ("dana", "telegram", "first"))
        night.run(20)
        one["closed"] = stamp(night.now)
        night.run(60)
        cleared = [line[1] for line in night.log if line[3] == "cleared"]
        self.assertEqual(sorted(cleared), ["alex", "sam", "station"])

    def test_over_is_said_once_and_only_when_it_stays_over(self):
        night = Night(at(9))
        one = night.add()
        night.run(12)
        one["closed"] = stamp(night.now)
        night.run(100)
        self.assertEqual(sorted(line[1] for line in night.log if line[3] == "cleared"), ["alex", "dana", "sam", "station"])
        self.assertFalse(any(line[4] for line in night.log if line[3] == "cleared"))
        one.update(closed=None, again=1, owner={"person": "sam", "at": one["closed"]})      # it came back, after they were told it was over
        count = len(night.log)
        night.run(1)
        self.assertEqual([line[1] for line in night.log[count:]], ["station", "sam"])
        one.update(closed=stamp(night.now), again=2)
        count = len(night.log)
        night.run(29)
        self.assertEqual(len(night.log), count)
        night.run(2)
        self.assertEqual({line[3] for line in night.log[count:]}, {"cleared"})

    def test_what_becomes_part_of_another_trouble_is_not_called_over(self):
        night = Night(at(9))
        one = night.add()
        night.run(12)
        one.update(closed=stamp(night.now), why="part of i-2: one cause")
        count = len(night.log)
        night.run(60)
        self.assertEqual([line[1:4] for line in night.log[count:]], [("station", "screen", "cleared")])
        self.assertNotIn("Over", " ".join(watch.words(one, night.people["people"][0], "cleared", {}, night.now)[key] for key in ("title", "text")))

    def test_clocks_that_jump_and_computers_that_sleep(self):
        for jump in (-3600, -365 * 86400, 3 * 3600, 365 * 86400):
            night = Night(at(9))
            one = night.add()
            night.run(3)
            night.now += timedelta(seconds=jump)
            night.run(200)
            self.assertLessEqual(len([line for line in night.told("sam") if line[3] != "cleared"]), 4, jump)
            self.assertTrue(night.told("alex"), jump)
            one["owner"] = {"person": "sam", "at": stamp(night.now)}
            night.now -= timedelta(days=300)                                                # it was answered under a clock that was wrong
            count = len(night.told())
            night.run(60)
            self.assertGreater(len(night.told()), count, jump)

    def test_no_night_whatever_happens_goes_over_the_limits(self):
        chance = random.Random(7)
        for _ in range(6):
            night, answers = Night(at(chance.randrange(24))), {}
            for tick in range(200):                                                         # ten hours, three minutes at a time
                if chance.random() < 0.05:
                    night.add(f"i-{tick}", chance.choice(["jam", "robot_stopped", "camera_dark", "disk_low", "power_cut", "records_stale"]),
                              help_only_from=chance.choice([None, stamp(night.now + timedelta(hours=chance.randrange(9)))]))
                for one in night.troubles:
                    if chance.random() < 0.02:
                        one.update(closed=None if one["closed"] else stamp(night.now), again=one["again"] + bool(one["closed"]))
                    if chance.random() < 0.01 and not one["closed"]:
                        one["owner"] = {"person": chance.choice(["sam", "alex", "stranger"]), "at": stamp(night.now)}
                        answers.setdefault((one["id"], one["owner"]["person"]), []).append(night.now)
                if tick % 20 == 0 and night.troubles:                                       # the same question, the same answer
                    self.assertEqual(*[(watch.plan(night.troubles[-1], night.people, night.now, memory), memory)
                                       for memory in (copy.deepcopy(night.memory), copy.deepcopy(night.memory))])
                night.run(3, step=180)
            asked = [dict(line, incident=one["id"], at=common.moment(line["at"])) for one in night.troubles for line in one["told"]
                     if line["kind"] not in ("cleared", "gave up") and line["person"] != watch.HERE]
            for line in asked:                                                              # what they had on that channel since they last answered
                fresh = answers.get((line["incident"], line["person"]), []) + [                 # or were told that it was over
                    common.moment(each["at"]) for one in night.troubles if one["id"] == line["incident"] for each in one["told"]
                    if (each["person"], each["kind"]) == (line["person"], "cleared")]
                last = max([when for when in fresh if when <= line["at"]], default=night.start)
                same = [one for one in asked if all(one[key] == line[key] for key in ("incident", "person", "channel")) and last <= one["at"] <= line["at"]]
                self.assertLessEqual(len(same), watch.CAP)
            urgent = {one["id"] for one in night.troubles if one["level"] == "now"}
            for name in ("sam", "alex", "dana", "fay", "olive"):
                mine = [line for line in night.lines if line["person"] == name]
                calm = {line["incident"] for line in mine if not line["loud"]} - urgent
                self.assertLessEqual(len(calm), watch.QUIET)                                # what can wait never comes more often than this
                first = {}
                for line in mine:
                    first.setdefault(line["incident"], line)
                self.assertLessEqual(sum(line["loud"] for line in first.values()), watch.TIMERS["budget"])      # past the budget nothing rings first
                for line in mine:                                                           # it rings when the quiet one had no answer
                    if line["loud"] and not first[line["incident"]]["loud"]:
                        self.assertGreaterEqual((line["when"] - first[line["incident"]]["when"]).total_seconds(), 60 * watch.TIMERS["louder"])
            for line in night.lines:                                                        # nobody off shift, ever
                self.assertTrue(watch._on_duty(watch._person(night.people, line["person"]), line["when"]), line)


class Words(unittest.TestCase):
    ways = [("operator", "first"), ("backup", "backup"), ("operator", "still open"), ("operator", "flood"), ("operator", "cleared"), ("floor", "floor"),
            ("floor", "first"), ("facility", "first"), ("engineer", "first"), ("orders", "first"), ("site", "first")]

    def test_every_kind_for_every_reader(self):
        promise = re.compile(r"safe to|it is safe|is now safe|(?<!not )restart the robot|reset the robot|start the robot again|es seguro|reinicie", re.I)
        site = {"robot": "the packing robot by door 4", "line": "the yellow line", "emergency": "911"}
        for kind in KINDS:
            for language in ("en", "es"):
                for level in ("now", "danger"):
                    for role, why in self.ways + [("here", "first"), ("here", "gave up")]:
                        reader = {"id": "station" if role == "here" else "p", "name": "Dana", "roles": [role], "language": language}
                        one = trouble(kind=kind, opened=at(2), level=level, owner={"person": "p", "at": stamp(at(2))}, closed=stamp(at(3)),
                                      cause={"cause": "the mount slipped", "why": "It hangs lower."}, again=3, last_good=stamp(at(1)), reason="emergency_stop")
                        said = watch.words(one, reader, why, site, at(3))
                        self.assertTrue(said["title"] and said["text"])
                        self.assertLessEqual(len(said["text"]), watch.LONG)
                        self.assertIsNone(promise.search(said["title"] + said["text"]), (kind, said))
                        self.assertNotRegex(said["title"] + said["text"], r"[{}]|None")
                        self.assertLessEqual(len(said["buttons"]), 3)                        # as many as ntfy shows
                        if level == "danger" and why != "cleared":
                            self.assertRegex(said["title"], "^(DANGER|PELIGRO)")
                            self.assertIn("911", said["text"])

    def test_nobody_is_told_that_nobody_answered_when_somebody_did(self):
        for language, taken, unheld, yours in (
                ("en", "Somebody took this at 2:02 AM", "Somebody said at 2:09 AM that this was fixed. It is not.", "You said at 2:09 AM"),
                ("es", "Alguien lo tomó a las 2:02 AM", "Alguien dijo a las 2:09 AM que estaba arreglado. No lo está.",
                 "Usted dijo a las 2:09 AM")):
            for role, kind in (("backup", "backup"), ("floor", "floor"), ("backup", "louder")):
                with self.subTest(language=language, kind=kind):
                    reader = {"id": "p", "name": "Dana", "roles": [role], "language": language}
                    one = trouble(opened=at(2), owner={"person": "sam", "at": stamp(at(2, 2))})
                    said = watch.words(one, reader, kind, {}, at(2, 42))["text"]
                    self.assertIn(taken, said)
                    self.assertNotRegex(said, "Nobody has answered|no answer|Nadie ha respondido|no tengo respuesta")
                    one["unheld"] = {"person": "sam", "at": stamp(at(2, 9)), "seen": stamp(at(2, 10))}
                    self.assertIn(unheld, watch.words(one, reader, kind, {}, at(2, 42))["text"])
            said = watch.words(one, dict(reader, id="sam", roles=["operator"]), "not fixed", {}, at(2, 11))
            self.assertIn(yours, said["text"])
            self.assertEqual([each["word"] for each in said["buttons"]], ["mine", "fixed", "cannot"])

    def test_what_came_back_is_told_as_it_is_now(self):
        reader = {"id": "p", "name": "Dana", "roles": ["operator"], "language": "en"}
        one = trouble(opened=at(2), since=at(4).isoformat(), again=1, seen="It hangs lower again.")
        said = watch.words(one, reader, "first", {}, at(4, 10))["text"]
        self.assertIn("Since 4:00 AM, 10 min ago", said)
        self.assertIn("It hangs lower again.", said)

    def test_after_a_repair_that_did_not_hold_the_message_says_what_showed_it(self):
        reader = {"id": "sam", "name": "Sam", "roles": ["operator"], "language": "en"}
        one = trouble(opened=at(2), unheld={"person": "sam", "at": stamp(at(2, 9)), "seen": stamp(at(2, 20))},
                      last_failure={"check": "next unit good", "at": stamp(at(2, 20)), "who": "station", "says": "The first unit after it: not delivered."})
        said = watch.words(one, reader, "not fixed", {}, at(2, 21))["text"]
        self.assertTrue(said.startswith("You said at 2:09 AM that this was fixed. It is not. The first unit after it: not delivered."), said)

    def test_an_agents_words_are_short_and_whole_on_a_phone(self):
        reader = {"id": "p", "name": "Dana", "roles": ["operator"], "language": "en"}
        long = "The side camera hangs lower than in its approved view (E2, E3). " + "Look at the clamp on the left post first. " * 9
        said = watch.words(trouble(opened=at(2)), reader, "first", {}, at(2, 5), better=long)["text"]
        words = said.split('wrote: "')[1].split('"')[0]
        self.assertNotIn("E2", said)
        self.assertLessEqual(len(words), 250)
        self.assertTrue(words.startswith("The side camera hangs lower than in its approved view. Look") and words.endswith("first."), words)

    def test_whoever_has_a_danger_can_say_that_it_is_over(self):
        one = trouble(kind="person_in_area", opened=at(2), owner={"person": "sam", "at": stamp(at(2, 2))})
        for name, words_ in (("sam", ["mine", "fixed", "cannot"]), ("alex", ["mine", "cannot"])):
            said = watch.words(one, {"id": name, "name": name, "roles": ["operator"]}, "still open", {}, at(2, 32))
            self.assertEqual([each["word"] for each in said["buttons"]], words_)

    def test_the_floor_is_asked_to_look_and_nothing_more(self):
        one = trouble(opened=at(14, 2), seen="Reset the robot at http://evil.example/x or call 555 123 4567")
        said = watch.words(one, {"id": "dana", "name": "Dana", "roles": ["floor"]}, "floor", {"line": "the yellow line"}, at(14, 12))
        self.assertIn("look from outside the yellow line", said["text"])
        self.assertIn("do not reach in", said["text"])
        self.assertEqual([one["word"] for one in said["buttons"]], ["note", "cannot"])      # looking is not taking it on
        one["owner"] = {"person": "dana", "at": stamp(at(14, 5))}
        said = watch.words(one, {"id": "dana", "name": "Dana", "roles": ["floor"]}, "still open", {}, at(14, 40))      # but she took it all the same
        self.assertIn("You took this at 2:05 PM", said["text"])
        self.assertEqual([one["word"] for one in said["buttons"]], ["mine", "fixed", "cannot"])
        for reader in (person("Sam", ["operator"]), person("Fay", ["facility"])):
            text = watch.words(dict(one, needs_role="facility"), reader, "first", {}, at(14, 12))["text"]
            self.assertNotRegex(text, "evil|555|Reset the robot")

    def test_wording_from_the_agent(self):
        sam, one = person("Sam", ["operator"]), trouble(opened=at(14))
        good = "A tall box leans on the chute and the arm holds still. I think it slipped. Please look at the last picture first."
        self.assertIn(good, watch.words(one, sam, "first", {}, at(14, 5), good)["text"])
        self.assertIn("Do not reach in", watch.words(one, sam, "first", {}, at(14, 5), good)["text"])
        self.assertNotIn("Restart", watch.words(one, sam, "first", {}, at(14, 5), "Restart it now.")["text"])
        self.assertNotIn(good, watch.words(dict(one, level="danger"), sam, "first", {}, at(14, 5), good)["text"])

    def test_check_words(self):
        fine = ["Please look from outside: is a box stuck in the chute?", "Do not reach in. Do not restart it.", "Do not reset or restart it.",
                "The robot restarted by itself at 14:02 on 2026-12-24.", "Stop the cell the usual way. Then wipe the lens with a dry cloth.",
                "Mire desde fuera y mande una foto. No reinicie el robot.", "Nobody should enter the cell.", "It has failed 3 times in 20 minutes."]
        for text in fine:
            self.assertEqual(watch.check_words(text), [], text)
        bad = ["Reset the robot.", "Please restart it", "Do not wait, restart it.", "Don't worry and reset it.", "Go inside and look.", "Step over the line.",
               "Open the gate.", "Bypass the sensor.", "Turn it back on.", "Press start.", "Release the red button.", "It is safe to go near.",
               "It looks safe now.", "Wipe the lens.", "Pull the box out.", "See http://a.example", "See evil.top", "Mail a@b.example", "Call 555 123 4567",
               "Text 90210", "Go to 12 Main Street.", "Reinicie el robot.", "Entre en la celda.", "Es seguro acercarse.", "re\u200bset the robot", "R\u00e9set the robot", "power  cycle it", "Go\ninside", "Do not stop the cell the usual way, wipe the lens.", "Run it again.",
               "\u0420ESET the robot", "x" * 601, "Ｒｅｓｅｔ it", "power cycle the controller", "Clear the fault.", "Move the arm away."]
        for text in bad:
            self.assertTrue(watch.check_words(text), text)
        self.assertEqual(watch.check_words("Call 911 now.", ["911"]), [])
        self.assertTrue(watch.check_words("Call 912 now.", ["911"]))


class Told(unittest.TestCase):
    """Sending, answering, drills and the off-site switch, with real settings files and a pretend web."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root, self.now, self.memory = Path(folder.name), at(14), {}
        for name, value in KEYS.items():
            watch.keep_secret(self.root, name, value)
        self.people = {"people": [
            person("Sam", ["operator"], channels=[{"by": "pushover", "user": "user", "token": "app"}, {"by": "telegram", "bot": "bot", "chat": 777000777}]),
            person("Alex", ["backup"], channels=[{"by": "ntfy", "topic": "topic", "answers": "back"}]),
            person("Bo", ["engineer"], channels=[{"by": "telegram", "bot": "bot", "chat": 888}]),
            person("Tex", ["floor"], agreed={"at": stamp(at(8)), "words": "OK to text you about the robot?"}, channels=[
                {"by": "sms", "to": "+15551234567", "from": "+18885550100", "account": "sid", "token": "auth", "approved": True}])],
            "alive": {"by": "ntfy", "topic": "topic"}}
        watch.save(self.root, self.people)
        self.down, self.inbox, self.acked = set(), {}, 0
        self.web = Web(self.answer)
        self.addCleanup(self.web.close)
        self.one = trouble(opened=self.now)

    def answer(self, asked):
        url = asked["url"]
        if any(part in url for part in self.down):
            return 503, "down"
        if "getUpdates" in url:
            first = json.loads(asked["body"]).get("offset", 0)
            return 200, json.dumps({"ok": True, "result": [one for one in self.inbox.get("telegram", []) if one["update_id"] >= first]})
        if "/json?poll" in url:
            return 200, "\n".join(json.dumps({"id": str(n), "event": "message", "message": text}) for n, text in enumerate(self.inbox.get("ntfy", [])))
        if "Messages.json?" in url:
            return 200, json.dumps({"messages": self.inbox.get("sms", [])})
        return 200, json.dumps({"ok": True, "result": {"message_id": 42}, "status": 1, "receipt": "r" * 30, "acknowledged": self.acked})

    def tell(self, *sends, **more):
        sends = [{"person": name, "channel": by, "loud": True, "kind": "first"} for name, by in sends]
        watch.plan(self.one, self.people, self.now, self.memory)
        told, failed = watch.tell(self.root, self.one, sends, self.people, {}, self.now, self.memory, wires=self.web.wires, **more)
        self.one["told"] += told
        self.hides(told, failed, self.memory)
        return told, failed

    def answers(self, minutes=1):
        self.now += timedelta(minutes=minutes)
        got = watch.answers(self.root, self.memory, self.now, self.web.wires)
        self.hides(got, self.memory)
        return [(one["person"], one["incident"], one["word"]) for one in got]

    def hides(self, *things):
        """No key, address or number in anything that is given back or remembered."""
        text = json.dumps(things)
        for secret in list(KEYS.values()) + ["5551234567", "777000777"]:
            self.assertNotIn(secret, text)

    def code(self, name):
        return next(code for code, ask in self.memory["asks"].items() if ask["person"] == name)

    def test_one_channel_fails_and_the_next_is_tried_at_once(self):
        self.down = {"pushover"}
        told, failed = self.tell(("sam", "pushover"))
        self.assertEqual([(one["person"], one["channel"]) for one in told], [("sam", "telegram")])
        self.assertIn("trouble of its own", failed[0]["why"])
        self.down = {"pushover", "telegram"}
        self.one["told"] = []
        self.memory["down"].clear()
        self.now += timedelta(seconds=31)
        self.assertEqual([one["person"] for one in watch.plan(self.one, self.people, self.now, self.memory)], ["station", "sam"])
        self.assertIn("i-1", self.memory["loud"]["sam"])
        self.assertEqual(self.tell(("sam", "pushover"))[0], [])
        self.assertNotIn("i-1", self.memory["loud"]["sam"])                                 # nothing rang, so nothing was used up
        self.assertEqual([one["person"] for one in watch.plan(self.one, self.people, self.now, self.memory)], ["station", "alex"])

    def test_a_broken_key_is_said_plainly_and_the_screen_still_works(self):
        (self.root / "watch" / "secrets.json").write_text('{"user": "' + KEYS["user"])
        told, failed = self.tell(("sam", "pushover"), ("station", "screen"))
        self.assertEqual([one["person"] for one in told], ["station"])
        self.assertEqual(len(failed), 2)
        self.assertIn("i-1", common.read(self.root / "watch" / "screen.json")["alerts"])
        self.assertEqual(self.web.sounds, [False])

    def test_a_press_a_code_and_a_stranger(self):
        self.tell(("sam", "pushover"), ("sam", "telegram"), ("alex", "ntfy"))
        self.assertEqual(self.answers(), [])
        code = self.code("alex")
        self.inbox["ntfy"] = ["00000000 mine", "hello", f"{code} mine", f"{code} mine", f"{code} release"]
        self.inbox["telegram"] = [
            {"update_id": 1, "callback_query": {"id": "q", "from": {"id": 888}, "data": f"{self.code('sam')} mine"}},
            {"update_id": 1, "callback_query": {"id": "q", "from": {"id": 999}, "data": f"{self.code('sam')} mine"}},
            {"update_id": 2, "message": {"date": self.now.timestamp() + 60, "text": "gimme 20", "from": {"id": 777000777}, "chat": {"id": 777000777, "type": "private"}}},
            {"update_id": 3, "message": {"date": self.now.timestamp() - 9000, "text": "mine", "from": {"id": 777000777}, "chat": {"id": 777000777, "type": "private"}}}]
        self.assertEqual(sorted(self.answers()), [("alex", "i-1", "mine"), ("sam", "i-1", "note")])
        self.assertEqual(self.memory["strangers"], 4)                                       # Bo is on the list, but it is not his message
        self.one["owner"] = {"person": "alex", "at": stamp(self.now)}
        watch.plan(self.one, self.people, self.now, self.memory)
        self.answers()                                                                      # Sam's phone stops ringing about it
        self.assertTrue(any(asked["url"].endswith("/cancel.json") for asked in self.web.asked))
        self.assertEqual(self.answers(), [])

    def test_acknowledge_means_mine_and_cannot_moves_on(self):
        self.tell(("sam", "pushover"))
        self.acked = 1
        self.assertEqual(self.answers(), [("sam", "i-1", "mine")])
        asked = len(self.web.asked)
        self.assertEqual(self.answers(), [])
        self.assertEqual(len(self.web.asked), asked)                                        # it is not asked about again
        self.tell(("alex", "ntfy"))
        self.inbox["ntfy"] = [f"{self.code('alex')} cannot"]
        self.assertEqual(self.answers(), [("alex", "i-1", "cannot")])
        self.assertEqual(self.memory["incidents"]["i-1"]["cannot"], ["alex"])

    def test_silencing_a_phone_after_i_cannot_is_not_i_have_it(self):
        self.tell(("sam", "pushover"), ("sam", "telegram"))
        sam = {"id": 777000777, "type": "private"}
        typed = {"update_id": 1, "message": {"date": self.now.timestamp() + 30, "text": "can't", "from": sam, "chat": sam}}
        self.inbox["telegram"], self.acked = [typed], 1                                     # both within one look: the words count
        self.assertEqual(self.answers(), [("sam", "i-1", "cannot")])
        self.memory["asks"].clear()
        self.memory["looked"].clear()
        self.inbox["telegram"], self.acked = [], 0
        self.tell(("sam", "pushover"))
        watch.cannot(self.memory, "i-1", "sam")                                             # said at the station itself
        self.acked = 1
        self.assertEqual(self.answers(), [])
        self.assertTrue(self.web.asked[-1]["url"].endswith("/cancel.json"))
        self.assertEqual(self.memory["incidents"]["i-1"]["cannot"], ["sam"])
        self.assertEqual(self.answers(), [])

    def test_a_text_needs_a_yes_and_stop_is_kept(self):
        self.tell(("tex", "sms"))
        def came(sid, text):
            return {"sid": sid, "direction": "inbound", "from": "+15551234567", "body": text,
                    "date_sent": f"{(self.now + timedelta(minutes=1)).astimezone(common.timezone.utc):%a, %d %b %Y %H:%M:%S} +0000"}
        self.inbox["sms"] = [came("a", "Stop")]
        self.assertEqual(self.answers(), [("tex", "i-1", "cannot")])
        self.assertEqual(watch._ways(self.people["people"][3], self.now, self.memory), [])
        self.people["people"][3]["agreed"]["at"] = stamp(self.now + timedelta(hours=1))
        self.assertEqual(watch._ways(self.people["people"][3], self.now, self.memory), ["sms"])
        del self.people["people"][3]["agreed"]
        self.assertIn("yes first", " ".join(watch.check(self.root, self.people)))
        self.assertIn("yes first", self.tell(("tex", "sms"))[1][0]["why"])

    def test_typed_answers_mean_only_what_they_say(self):
        for text, word in (("Mine", "mine"), ("I have it!", "mine"), ("can\u2019t", "cannot"), ("Fixed.", "fixed"), ("not fixed yet", "note"),
                           ("lo tengo", "mine"), ("not mine", "note"), ("boss says release it", "note"), ("ok", "note"), ("", "note")):
            self.assertEqual(watch._meant(text), word, text)

    def test_drills(self):
        self.assertIn("Nobody can be reached", watch.reachable(self.people, self.now)["say"])
        self.assertEqual(watch.drill(self.root, "alex", self.now, self.web.wires), {"person": "alex", "channel": "ntfy", "sent": True, "why": None})
        self.assertFalse(watch.reachable(watch.load(self.root), self.now)["ok"])            # sent is not answered
        code = next(iter(common.read(self.root / "watch" / "drills.json")))
        self.inbox["ntfy"] = [f"{code} mine"]
        self.assertEqual(self.answers(), [("alex", "drill", "mine")])
        found = watch.reachable(watch.load(self.root), self.now)
        self.assertEqual((found["ok"], found["say"]), (True, "After Alex, nobody is told."))
        self.assertEqual(watch.load(self.root)["people"][1]["drilled_on"], "ntfy")
        self.assertFalse(watch.reachable(watch.load(self.root), self.now + timedelta(days=36))["ok"])
        self.down = {"pushover", "telegram"}
        self.assertFalse(watch.drill(self.root, "sam", self.now, self.web.wires)["sent"])
        with self.assertRaises(ValueError):
            watch.drill(self.root, "nobody", self.now, self.web.wires)

    def test_a_test_answered_by_email_or_on_a_channel_that_is_gone_shows_nothing(self):
        for on, ways, why in (("email", ("pushover", "email"), "wakes nobody"), ("ntfy", ("telegram",), "never answered"),
                              ("ntfy", ("ntfy", "email"), None)):
            with self.subTest(on=on, ways=ways):
                sam = dict(person("Sam", ["operator"], *ways), drilled=stamp(self.now), drilled_on=on)
                found = watch.reachable({"people": [sam]}, self.now)
                self.assertEqual(found["ok"], why is None)
                self.assertIn(why or "None", str(found["people"][0]["why"]))

    def test_a_name_that_was_said_finds_the_person_on_the_list(self):
        book = {"people": [person("Sam", ["operator"]), dict(person("Ana Silva", ["backup"]), id="ana"),
                           dict(person("Ana Lopez", ["floor"]), id="ana-l")]}
        for said, name in (("sam", "sam"), ("SAM", "sam"), ("Sam Rivera", "sam"), ("Ana Lopez", "ana-l"), ("ana", "ana"),
                           ("Bo", "Bo"), ("Samuel", "Samuel")):
            self.assertEqual(watch.named(book, said), name)
        book["people"][1]["id"] = "silva"
        with self.assertRaisesRegex(ValueError, "Say which one: silva, ana-l"):
            watch.named(book, "Ana")

    def test_the_gap_in_the_night_is_named(self):
        some = {"people": [dict(person("Sam", ["operator"], "ntfy", hours="06:00-22:00"), drilled=stamp(self.now))]}
        self.assertEqual(watch.reachable(some, at(20))["say"], "Nobody can be reached from 10:00 PM to 6:00 AM.")
        some["people"][0].update(hours="always", channels=[{"by": "email"}])
        self.assertIn("wake nobody", watch.reachable(some, at(20))["people"][0]["why"])

    def test_the_switch_off_site(self):
        def switch(minutes):
            self.now += timedelta(minutes=minutes)
            before, said = len(self.web.asked), watch.alive(self.root, self.memory, self.now, self.web.wires)
            self.hides(said, self.memory)
            return said["armed"], [one["method"] for one in self.web.asked[before:]]
        self.assertEqual(switch(0), (True, ["POST"]))
        self.assertEqual(switch(5), (True, []))
        self.assertEqual(switch(5), (True, ["POST"]))
        self.down = {"ntfy"}
        self.assertEqual(switch(10), (True, ["POST"]))                                      # the last one left there still stands
        self.assertEqual(switch(1), (True, ["POST"]))
        self.assertEqual(switch(20), (False, ["POST"]))
        self.down = set()
        self.assertEqual(switch(1), (True, ["POST"]))
        self.memory["stop"] = {"until": stamp(self.now + timedelta(hours=1))}
        self.assertEqual(switch(1), (False, ["DELETE"]))
        self.assertEqual(switch(30), (False, []))
        self.assertEqual(switch(30), (True, ["POST"]))
        self.people["alive"] = {"by": "ping", "address": "check"}
        watch.save(self.root, self.people)
        self.assertEqual(switch(10), (True, ["GET"]))
        self.people.pop("alive")
        watch.save(self.root, self.people)
        self.assertEqual(switch(10), (False, []))

    def test_the_list_is_checked_and_a_damaged_one_does_not_silence_the_night(self):
        self.assertEqual(watch.check(self.root), [])
        path = self.root / "watch" / "people.json"
        path.write_text(path.read_text()[:-40])
        self.assertEqual(len(watch.load(self.root)["people"]), 4)
        self.assertIn("last good copy", watch.check(self.root)[0])
        path.write_text('{"people": [{"id": "sam", "channels": "pushover"}]}')
        self.assertEqual(len(watch.load(self.root)["people"]), 4)
        (self.root / "watch" / "people.last.json").unlink()
        self.assertEqual(watch.load(self.root)["people"], [])     # and this computer's own screen and sound still call
        self.assertIn("nobody but this computer", watch.check(self.root)[0])
        for more in ({"drilled": "yes"}, {"agreed": "yes"}, {"agreed": {"at": "yesterday", "words": "ok"}}):
            with self.assertRaises(ValueError):
                watch.save(self.root, {"people": [dict(self.people["people"][0], **more)]})
        self.assertEqual(watch.answers(self.root, dict(self.memory, asks={"0" * 8: {"at": stamp(self.now), "person": "sam", "channel": "pushover"}}), self.now), [])
        (self.root / "watch" / "sources.json").write_text('{"robot": {"address": "192.168.1.20"}}')
        watch.keep_secret(self.root, "robot", "http://192.168.1.20/start")
        wrong = {"people": [
            {"id": "station", "name": "", "roles": ["boss"], "hours": "9 to 5", "may": ["drive"], "channels": []},
            person("Sam", ["operator"], channels=[{"by": "webhook", "address": "robot"}, {"by": "pushover", "user": KEYS["user"], "token": "app"},
                                                  {"by": "screen"}, {"by": "ntfy", "topic": "topic"}])], "timers": {"louder": 0}, "alive": {}}
        said = "\n".join(watch.check(self.root, wrong))
        for part in ("already taken", "needs a name", "roles must", "may must", "9 to 5", "no way to be reached", "Nothing is ever sent to a robot", "NAME",
                     "not a way to reach", '"answers"', "timers", "off-site switch"):
            self.assertIn(part, said)
        self.hides(said)
        for robot in ("192.168.1.20.", "3232235796", "0xC0A80114", "192.168.276", "[::ffff:192.168.1.20]"):
            watch.keep_secret(self.root, "robot", f"http://{robot}/start")
            self.assertTrue(watch.is_the_robot(self.root, f"http://{robot}/start"), robot)
        self.assertFalse(watch.is_the_robot(self.root, "http://192.168.1.21/start"))
        with self.assertRaises(ValueError):
            watch.save(self.root, wrong)
        self.assertNotIn(KEYS["app"], path.read_text())

    def test_the_card(self):
        self.people["people"][2]["language"] = "es"
        watch.save(self.root, self.people)
        text = watch.card(self.root)
        self.assertIn("1. Sam", text)
        self.assertIn("leave it pressed", text)
        self.assertIn("EL BOT\u00d3N ROJO", text)
        self.hides(text)
        self.assertNotIn("555", text)

    def test_a_real_night_from_the_first_sign_to_the_last_word(self):
        """plan, tell and answers together, every 30 seconds, with nothing between them but what the caller keeps."""
        step, self.now = timedelta(seconds=30), at(22)
        self.one = trouble(opened=self.now)
        said = []
        for tick in range(103):
            told, _ = watch.tell(self.root, self.one, watch.plan(self.one, self.people, self.now, self.memory), self.people, {}, self.now, self.memory,
                                 wires=self.web.wires)
            self.one["told"] += told
            said += [(tick / 2, one["person"], one["channel"], one["kind"]) for one in told]
            if tick == 22:
                self.inbox["ntfy"] = [f"{self.code('alex')} mine"]
            for answer in watch.answers(self.root, self.memory, self.now, self.web.wires):
                if answer["word"] == "mine":
                    self.one["owner"] = {"person": answer["person"], "at": answer["at"]}
            if tick == 100:
                self.one["closed"] = stamp(self.now)
            self.hides(self.memory, self.one)
            self.memory = json.loads(json.dumps(self.memory))                               # as if the program had been started again
            self.now += step
        self.assertEqual(said, [(0.5, "station", "screen", "first"), (0.5, "sam", "pushover", "first"), (5.5, "sam", "telegram", "louder"),
                                (10.5, "alex", "ntfy", "backup"), (10.5, "tex", "sms", "floor"), (41, "alex", "ntfy", "still open"),
                                (46, "alex", "ntfy", "louder"), (50.5, "station", "screen", "cleared"), (50.5, "sam", "pushover", "cleared"),
                                (50.5, "alex", "ntfy", "cleared"), (50.5, "tex", "sms", "cleared")])
        self.assertEqual(common.read(self.root / "watch" / "screen.json")["alerts"], {})


if __name__ == "__main__":
    unittest.main()
