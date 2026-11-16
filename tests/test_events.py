import unittest
from datetime import datetime, timedelta, timezone

from src.events import (
    Event,
    events_in_window,
    example_events,
    find_event,
)

EST = timezone(timedelta(hours=-5), "EST")
NOW = datetime(2026, 11, 13, 14, 5, 9, tzinfo=EST)


class EventTests(unittest.TestCase):
    def test_event_key_is_stable_and_alarm_can_be_changed(self):
        event = Event(
            "STUDY",
            NOW + timedelta(hours=1),
            NOW + timedelta(hours=2),
        )
        self.assertEqual(event.key, event.key)
        self.assertFalse(event.alarm_enabled)
        self.assertTrue(event.with_alarm(True).alarm_enabled)
        self.assertFalse(event.alarm_enabled)

    def test_window_includes_ongoing_events_and_sorts_by_start(self):
        events = (
            Event(
                "PAST",
                NOW - timedelta(hours=3),
                NOW - timedelta(hours=2),
            ),
            Event(
                "ONGOING",
                NOW - timedelta(minutes=10),
                NOW + timedelta(minutes=20),
            ),
            Event(
                "NEXT",
                NOW + timedelta(hours=1),
                NOW + timedelta(hours=2),
            ),
            Event(
                "LATER",
                NOW + timedelta(hours=23),
                NOW + timedelta(hours=24, minutes=1),
            ),
            Event(
                "BEYOND",
                NOW + timedelta(hours=25),
                NOW + timedelta(hours=26),
            ),
        )
        window = events_in_window(events, NOW)
        self.assertEqual(
            [event.name for event in window],
            ["ONGOING", "NEXT", "LATER"],
        )

    def test_example_events_cover_the_next_24_hours(self):
        window = events_in_window(example_events(NOW), NOW)
        self.assertEqual(
            [event.name for event in window],
            [
                "CLASS",
                "STUDY",
                "PRACTICE",
                "DINNER",
                "CLASS",
                "LUNCH",
                "CLASS",
            ],
        )
        for event in window:
            self.assertGreater(event.end, NOW)
            self.assertLess(event.start, NOW + timedelta(hours=24))
            self.assertEqual(event.start.tzinfo, NOW.tzinfo)

    def test_find_event_returns_the_matching_event(self):
        first = Event(
            "CLASS",
            NOW + timedelta(hours=1),
            NOW + timedelta(hours=2),
        )
        second = Event(
            "GYM",
            NOW + timedelta(hours=3),
            NOW + timedelta(hours=4),
        )
        self.assertEqual(find_event((first, second), second.key), second)
        self.assertIsNone(find_event((first, second), "missing"))


if __name__ == "__main__":
    unittest.main()
