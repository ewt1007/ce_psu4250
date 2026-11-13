import unittest
from datetime import datetime, timedelta, timezone

from src.clock import (
    Clock,
    FixedClock,
    format_clock_time,
    format_date_words,
    greeting,
    resolve_timezone,
    seconds_progress,
    sleep_delay,
)

EST = timezone(timedelta(hours=-5), "EST")


class ClockFormattingTests(unittest.TestCase):
    def test_time_formats_as_24_hour(self):
        moment = datetime(2026, 11, 13, 14, 5, 9, tzinfo=EST)
        self.assertEqual(format_clock_time(moment), "14:05")
        self.assertEqual(format_clock_time(moment, include_seconds=True), "14:05:09")

    def test_date_formats_as_words_without_timezone_or_suffix(self):
        moment = datetime(2026, 11, 13, 14, 5, 9, tzinfo=EST)
        self.assertEqual(format_date_words(moment), "Friday, November 13, 2026")

    def test_seconds_progress(self):
        moment = datetime(2026, 11, 13, 14, 5, 30, 500000, tzinfo=EST)
        self.assertAlmostEqual(seconds_progress(moment), 30.5 / 60)

    def test_sleep_delay_aligns_to_next_second(self):
        moment = datetime(2026, 11, 13, 14, 5, 9, 250000, tzinfo=EST)
        self.assertAlmostEqual(sleep_delay(moment), 0.75)

    def test_sleep_delay_aligns_to_next_minute_without_seconds(self):
        moment = datetime(2026, 11, 13, 14, 5, 59, 500000, tzinfo=EST)
        self.assertAlmostEqual(sleep_delay(moment, show_seconds=False), 0.5)

    def test_greeting_changes_with_time_of_day(self):
        self.assertEqual(greeting(datetime(2026, 11, 13, 7, 0, tzinfo=EST)), "GOOD MORNING")
        self.assertEqual(greeting(datetime(2026, 11, 13, 13, 0, tzinfo=EST)), "GOOD AFTERNOON")
        self.assertEqual(greeting(datetime(2026, 11, 13, 19, 0, tzinfo=EST)), "GOOD EVENING")
        self.assertEqual(greeting(datetime(2026, 11, 13, 23, 0, tzinfo=EST)), "GOOD NIGHT")

    def test_timezone_resolution(self):
        self.assertIsNotNone(resolve_timezone("UTC"))
        self.assertIsNone(resolve_timezone("local"))
        with self.assertRaises(ValueError):
            resolve_timezone("Mars/Olympus_Mons")

    def test_fixed_clock_and_real_clock(self):
        moment = datetime(2026, 11, 13, 14, 5, 9, tzinfo=EST)
        self.assertEqual(FixedClock(moment).now(), moment)
        self.assertIsNotNone(Clock(EST).now())


if __name__ == "__main__":
    unittest.main()
