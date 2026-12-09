import unittest
from datetime import datetime, timedelta, timezone

from src.event_filter import (
    auto_alarm_keys,
    calendar_alarm_setting,
    event_alarm_is_enabled,
)
from src.events import Event
from src.settings import CalendarSetting, Settings

EST = timezone(timedelta(hours=-5), "EST")
NOW = datetime(2026, 11, 13, 14, 5, 9, tzinfo=EST)


def at(hour, minute=0, day_offset=0):
    return datetime.combine(
        NOW.date() + timedelta(days=day_offset),
        datetime.min.time(),
        tzinfo=EST,
    ).replace(hour=hour, minute=minute)


class EventFilterTests(unittest.TestCase):
    def test_calendar_name_matching_is_case_insensitive(self):
        settings = Settings(
            calendars=(
                CalendarSetting("Class", minutes_before=45),
            )
        )
        event = Event(
            "Algorithms",
            at(9),
            at(10),
            event_type="CLASS",
        )
        rule = calendar_alarm_setting(settings, event)
        self.assertIsNotNone(rule)
        self.assertEqual(rule.name, "Class")
        self.assertEqual(rule.minutes_before, 45)

    def test_unknown_calendar_has_no_rule(self):
        settings = Settings(
            calendars=(CalendarSetting("Class", minutes_before=45),)
        )
        self.assertIsNone(
            calendar_alarm_setting(
                settings,
                Event(
                    "Lunch",
                    at(12),
                    at(13),
                    event_type="lunch",
                ),
            )
        )

    def test_event_without_a_calendar_has_no_rule(self):
        settings = Settings(
            calendars=(CalendarSetting("Class", minutes_before=45),)
        )
        self.assertIsNone(
            calendar_alarm_setting(
                settings, Event("Algorithms", at(9), at(10))
            )
        )

    def test_only_the_first_matching_event_of_a_day_is_automatic(self):
        settings = Settings(
            calendars=(
                CalendarSetting("Class", minutes_before=45),
                CalendarSetting("Gym", minutes_before=30),
            )
        )
        first_class = Event(
            "Algorithms", at(9), at(10), event_type="class"
        )
        later_class = Event(
            "Compilers", at(14), at(15), event_type="class"
        )
        gym = Event("Workout", at(18, 30), at(19, 30), event_type="gym")
        keys = auto_alarm_keys((later_class, gym, first_class), settings)
        self.assertEqual(keys, {first_class.key})

    def test_afternoon_events_are_not_automatic(self):
        settings = Settings(
            calendars=(CalendarSetting("Class", minutes_before=45),)
        )
        event = Event(
            "Algorithms", at(14), at(15), event_type="class"
        )
        self.assertEqual(auto_alarm_keys((event,), settings), set())

    def test_noon_is_not_automatic(self):
        settings = Settings(
            calendars=(CalendarSetting("Class", minutes_before=45),)
        )
        event = Event("Lunch", at(12), at(13), event_type="class")
        self.assertEqual(auto_alarm_keys((event,), settings), set())

    def test_only_morning_events_are_automatic(self):
        settings = Settings(
            calendars=(CalendarSetting("Class", minutes_before=45),)
        )
        afternoon = Event(
            "Algorithms", at(14), at(15), event_type="class"
        )
        tomorrow_morning = Event(
            "Compilers",
            at(9, day_offset=1),
            at(10, day_offset=1),
            event_type="class",
        )
        keys = auto_alarm_keys(
            (afternoon, tomorrow_morning), settings
        )
        self.assertEqual(keys, {tomorrow_morning.key})

    def test_a_past_first_event_still_owns_the_automatic_slot(self):
        settings = Settings(
            calendars=(
                CalendarSetting("Class", minutes_before=45),
                CalendarSetting("Gym", minutes_before=30),
            )
        )
        morning_class = Event(
            "Algorithms", at(9), at(10), event_type="class"
        )
        evening_gym = Event(
            "Workout", at(18, 30), at(19, 30), event_type="gym"
        )
        keys = auto_alarm_keys((morning_class, evening_gym), settings)
        self.assertEqual(keys, {morning_class.key})

    def test_auto_alarm_can_be_disabled_for_a_calendar(self):
        settings = Settings(
            calendars=(
                CalendarSetting(
                    "Class", minutes_before=45, auto_alarm=False
                ),
            )
        )
        self.assertEqual(
            auto_alarm_keys(
                (
                    Event(
                        "Algorithms",
                        at(9),
                        at(10),
                        event_type="class",
                    ),
                ),
                settings,
            ),
            set(),
        )

    def test_manual_override_wins_over_the_automatic_choice(self):
        event = Event(
            "Algorithms", at(9), at(10), event_type="class"
        )
        automatic = {event.key}
        self.assertTrue(event_alarm_is_enabled(event, automatic))
        self.assertTrue(
            event_alarm_is_enabled(event.with_alarm(True), set())
        )
        self.assertFalse(
            event_alarm_is_enabled(event.with_alarm(False), automatic)
        )


if __name__ == "__main__":
    unittest.main()
