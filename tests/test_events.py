import unittest
from datetime import datetime, timedelta, timezone

from src.events import Event, events_in_window, find_event

EST = timezone(timedelta(hours=-5), "EST")
NOW = datetime(2026, 11, 13, 14, 5, 9, tzinfo=EST)


class EventTests(unittest.TestCase):
    def test_event_key_is_stable_and_alarm_can_be_changed(self):
        event = Event(
            "Algorithms",
            NOW + timedelta(hours=1),
            NOW + timedelta(hours=2),
            event_type="class",
        )
        self.assertEqual(event.key, event.key)
        self.assertIn("class", event.key)
        self.assertIsNone(event.alarm_enabled)
        self.assertTrue(event.with_alarm(True).alarm_enabled)
        self.assertIsNone(event.alarm_enabled)

    def test_window_includes_ongoing_events_and_sorts_by_start(self):
        events = (
            Event(
                "PAST",
                NOW - timedelta(hours=3),
                NOW - timedelta(hours=2),
                event_type="class",
            ),
            Event(
                "ONGOING",
                NOW - timedelta(minutes=10),
                NOW + timedelta(minutes=20),
                event_type="class",
            ),
            Event(
                "NEXT",
                NOW + timedelta(hours=1),
                NOW + timedelta(hours=2),
                event_type="study",
            ),
            Event(
                "LATER",
                NOW + timedelta(hours=23),
                NOW + timedelta(hours=24, minutes=1),
                event_type="study",
            ),
            Event(
                "BEYOND",
                NOW + timedelta(hours=25),
                NOW + timedelta(hours=26),
                event_type="study",
            ),
        )
        window = events_in_window(events, NOW)
        self.assertEqual(
            [event.name for event in window],
            ["ONGOING", "NEXT", "LATER"],
        )

    def test_find_event_returns_the_matching_event(self):
        first = Event(
            "Algorithms",
            NOW + timedelta(hours=1),
            NOW + timedelta(hours=2),
            event_type="class",
        )
        second = Event(
            "Calculus",
            NOW + timedelta(hours=3),
            NOW + timedelta(hours=4),
            event_type="class",
        )
        self.assertEqual(find_event((first, second), second.key), second)
        self.assertIsNone(find_event((first, second), "missing"))


if __name__ == "__main__":
    unittest.main()
