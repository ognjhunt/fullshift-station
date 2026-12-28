"""Times, hours and files: the small things everything else stands on."""
import os
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import common
from common import during, moment, opens, stamp, stretch


def at(day, hour, minute=0):
    """A moment in December 2026, by the clock on this computer's own wall. The 24th is a Thursday."""
    return datetime(2026, 12, day, hour, minute).astimezone(timezone.utc)


class BundledReader(unittest.TestCase):
    def test_compile_once_per_version_with_fresh_state_and_only_bundled_code(self):
        from concurrent.futures import ThreadPoolExecutor
        with tempfile.TemporaryDirectory() as folder:
            roots = [Path(folder) / str(i) for i in range(8)]
            for root in roots:
                root.mkdir()
                (root / "fullshift").write_text('raise RuntimeError("data is not code")')
            common._reader_code.cache_clear()
            first = common.reader(roots[0])
            first.UNREADABLE.append("one bad record")
            with ThreadPoolExecutor(max_workers=4) as pool:
                readers = list(pool.map(common.reader, roots))
            self.assertEqual(common._reader_code.cache_info().misses, 1)
            for root, reader in zip(roots, readers):
                self.assertEqual(reader.HOME, root)
                self.assertEqual(reader.UNREADABLE, [])
                self.assertEqual(reader.page.__globals__["RECORDS"], root / "records")
                self.assertIsNot(reader.page.__globals__, first.page.__globals__)


class Times(unittest.TestCase):
    def test_a_time_is_read_whatever_wrote_it(self):
        for text, right in (("2026-12-24T09:00:00Z", "2026-12-24T09:00:00+00:00"), ("2026-12-24T09:00:00.1234567Z", "2026-12-24T09:00:00+00:00"),
                            (" 2026-12-24 09:00:00,5+02:00", "2026-12-24T07:00:00+00:00"), ("2026-12-24T09:00:00.1-05:00", "2026-12-24T14:00:00+00:00")):
            with self.subTest(text):
                self.assertEqual(stamp(moment(text)), right)

    def test_a_time_without_a_zone_is_the_time_on_the_wall_here(self):
        self.assertEqual(moment("2026-12-24T22:15:00"), at(24, 22, 15))

    def test_a_day_alone_or_nonsense_is_no_time(self):
        for text in ("2026-12-24", "", None, 5, "yesterday evening"):
            with self.subTest(text), self.assertRaises(ValueError):
                moment(text)

    def test_no_time_at_all_is_not_zero_seconds_ago(self):
        self.assertIsNone(common.since(None, at(24, 9)))
        self.assertEqual(common.since(stamp(at(24, 9)), at(24, 10)), 3600)

    def test_a_length_of_time_in_words(self):
        self.assertEqual([common.spoken(seconds) for seconds in (-3, 89, 29 * 60 + 59, 7500, 7200, 3 * 86400)],
                         ["0 s", "89 s", "29 min", "2 h 5 min", "2 h", "3 days"])

    def test_the_clock_as_people_read_it(self):
        self.assertEqual([common.clock(at(24, hour, 5)) for hour in (0, 9, 12, 23)], ["12:05 AM", "9:05 AM", "12:05 PM", "11:05 PM"])


class Hours(unittest.TestCase):
    def test_a_night_belongs_to_the_day_it_began(self):
        nights = "Mon-Fri 22:00-06:00"
        self.assertTrue(during(nights, at(26, 5)))                                  # Saturday morning is still Friday's night
        self.assertEqual(stretch(nights, at(26, 5)), (at(25, 22), at(26, 6)))
        self.assertFalse(during(nights, at(26, 6)))
        self.assertFalse(during(nights, at(26, 23)))
        self.assertFalse(during(nights, at(21, 5)))                                 # Monday morning would be Sunday's

    def test_days_may_go_around_the_weekend(self):
        self.assertTrue(during("fri-mon 08:00-09:00", at(27, 8, 30)))
        self.assertFalse(during("fri-mon 08:00-09:00", at(23, 8, 30)))

    def test_the_next_opening_is_found_days_ahead(self):
        self.assertEqual(opens("Mon-Fri 08:00-18:00", at(25, 19)), at(28, 8))
        self.assertEqual(opens("Thu 08:00-09:00", at(24, 10)), at(31, 8))            # a whole week later
        self.assertEqual(opens("always", at(25, 19)), at(25, 19))

    def test_what_is_not_hours_is_refused_with_an_example(self):
        for text in ("", None, "8-18", "Foo 08:00-09:00", "25:00-26:00", "08:00", "Mon-Fri 08:00-18:00;"):
            with self.subTest(text), self.assertRaisesRegex(ValueError, "Mon-Fri 08:00-18:00"):
                common.hours(text)

    def test_every_way_of_asking_gives_the_same_answer(self):
        """The hours decide when anybody is called, so "is it open", "since when" and "when next" can never disagree."""
        for text in ("always", "22:00-06:00", "Mon-Fri 08:00-18:00, Sat 09:00-12:00", "Sun 23:30-00:15", "Mon-Fri 06:00-06:00"):
            for step in range(7 * 24 * 4):
                now = at(21, 0) + timedelta(minutes=15 * step)
                here, inside, coming = f"{text}, {now.astimezone():%a %H:%M}", stretch(text, now), opens(text, now)
                self.assertEqual(during(text, now), inside is not None, here)
                self.assertTrue(inside is None or inside[0] <= now < inside[1], here)
                self.assertTrue(coming == now if inside else coming > now and stretch(text, coming)[0] == coming, here)

    @unittest.skipUnless(hasattr(time, "tzset"), "this system cannot change its time zone for one test")
    def test_a_night_with_a_change_of_clocks_is_an_hour_longer_or_shorter(self):
        before = os.environ.get("TZ")
        self.addCleanup(time.tzset)
        self.addCleanup(lambda: os.environ.pop("TZ") if before is None else os.environ.update(TZ=before))
        os.environ["TZ"] = "America/Denver"
        time.tzset()
        for month, day, hours in ((3, 7, 7), (10, 31, 9), (12, 24, 8)):
            start, end = stretch("22:00-06:00", datetime(2026, month, day, 23).astimezone(timezone.utc))
            self.assertEqual(end - start, timedelta(hours=hours))


class Files(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.root = Path(place.name)

    def test_a_line_cut_short_by_a_power_cut_costs_only_itself(self):
        path = self.root / "a" / "log.jsonl"
        common.append(path, {"n": 1})
        with path.open("ab") as file:
            file.write(b'{"n": 2, "seen": "the la')
        common.append(path, {"n": 3})
        self.assertEqual(common.lines(path), [{"n": 1}, {"n": 3}])
        self.assertEqual(common.lines(self.root / "none.jsonl"), [])

    def test_a_file_is_replaced_whole_or_not_at_all(self):
        path = self.root / "watch" / "now.json"
        common.write(path, {"caf\u00e9": 1})
        with patch("common.os.replace", side_effect=PermissionError("somebody is reading it")), self.assertRaises(PermissionError):
            common.write(path, {"caf\u00e9": 2})                                     # Windows does this; the next turn tries again
        self.assertEqual(common.read(path), {"caf\u00e9": 1})
        self.assertEqual([one.name for one in path.parent.iterdir()], ["now.json"])   # and leaves nothing behind, every ten seconds

    def test_a_missing_file_is_the_default_and_a_damaged_one_says_its_name(self):
        self.assertEqual(common.read(self.root / "site.json", {}), {})
        for damage in (b'{"hours": "alw', b"\x00\x00\x00", b"\xff\xfe\x00", b""):
            (self.root / "site.json").write_bytes(damage)
            with self.subTest(damage), self.assertRaisesRegex(ValueError, "site.json"):
                common.read(self.root / "site.json", {})

    def test_a_file_saved_by_notepad_is_read(self):
        (self.root / "site.json").write_bytes(b'\xef\xbb\xbf{"hours": "always"}')
        self.assertEqual(common.read(self.root / "site.json"), {"hours": "always"})

    def test_words_from_outside_are_one_short_printable_line(self):
        self.assertEqual(common.words("a\tb\r\n\x1b[31mc\u202e  d"), "a b [31mc d")
        self.assertEqual(len(common.words("long " * 100)), 300)
        self.assertEqual(common.words(None), "None")

    def test_what_can_be_somebodys_name(self):
        for by in ("Ana Silva", "Li", "Will Person", "Ela", "Nadia"):
            self.assertTrue(common.is_person(by), by)
        for by in ("--by", "-Ana", "FIRST LAST", "THEIR-NAME", "WHO", "el operador", "la persona", "Nadie", "agente", "asistente",
                   "Claude", "", None):
            self.assertFalse(common.is_person(by), by)

    def test_a_file_from_powershell_can_be_read(self):
        for coding in ("utf-8", "utf-8-sig", "utf-16"):
            self.assertEqual(common.typed('{"name": "Jos\u00e9"}'.encode(coding)), '{"name": "Jos\u00e9"}')

    def test_only_one_program_at_a_time_changes_the_settings(self):
        with tempfile.TemporaryDirectory() as root:
            with common.changing(root), common.changing(root):                       # one inside the other is one program
                with self.assertRaises(BlockingIOError):
                    common.locked(Path(root) / "watch" / "settings.lock")
            common.locked(Path(root) / "watch" / "settings.lock").close()
            other = common.locked(Path(root) / "watch" / "settings.lock")
            with self.assertRaisesRegex(ValueError, "Another program"), common.changing(root, wait=0.1):
                self.fail("two at once")
            other.close()
            with common.changing(root):
                pass

    def test_a_name_can_never_lead_out_of_its_folder(self):
        self.assertEqual(common.plain_id("20261224-0214-jam-2"), "20261224-0214-jam-2")
        for name in ("..", "../x", "a/b", "a\\b", "", "-x", "a b", "x" * 61, None, "a\n"):
            with self.subTest(name), self.assertRaises(ValueError):
                common.plain_id(name)

    def test_a_network_that_cannot_say_who_a_name_is_holds_nobody_up_for_long(self):
        never = threading.Event()
        self.addCleanup(never.set)
        with patch("socket.getaddrinfo", lambda *_: never.wait() and []):
            began = time.monotonic()
            self.assertEqual(common._looked_up("gone.local", wait=0.05), [])
            self.assertLess(time.monotonic() - began, 2)
        with patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("192.168.1.20", 0))]):
            self.assertEqual(common.addresses("arm.local", True), {"arm.local", "192.168.1.20"})
        self.assertEqual(common.addresses("arm.local"), {"arm.local"})


if __name__ == "__main__":
    unittest.main()
