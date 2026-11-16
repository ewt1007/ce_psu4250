import unittest
from datetime import datetime, timedelta, timezone

from src.event_filter import (
    auto_alarm_keys,
    event_alarm_is_enabled,
    event_alarm_setting,
)
from src.events import Event
from src.settings import EventAlarmSetting, Settings

EST = timezone(timedelta(hours=-5), "EST")
NOW = datetime(2026, 11, 13, 14, 5, 9, tzinfo=EST)


def at(hour, minute=0, day_offset=0):
    return datetime.combine(
        NOW.date() + timedelta(days=day_offset),
        datetime.min.time(),
        tzinfo=EST,
    ).replace(hour=hour, minute=minute)


class EventFilterTests(unittest.TestCase):
    def test_rule_matching_is_case_insensitive(self):
        settings = Settings(
            event_alarms=(EventAlarmSetting("CLASS", minutes_before=45),)
        )
        event = Event("Class", at(9), at(10))
        rule = event_alarm_setting(settings, event)
        self.assertIsNotNone(rule)
        self.assertEqual(rule.name, "CLASS")
        self.assertEqual(rule.minutes_before, 45)

    def test_unknown_event_type_has_no_rule(self):
        settings = Settings(
            event_alarms=(EventAlarmSetting("CLASS", minutes_before=45),)
        )
        self.assertIsNone(
            event_alarm_setting(settings, Event("LUNCH", at(12), at(13)))
        )

    def test_only_the_first_matching_event_of_a_day_is_automatic(self):
        settings = Settings(
            event_alarms=(
                EventAlarmSetting("CLASS", minutes_before=45),
                EventAlarmSetting("GYM", minutes_before=30),
            )
        )
        first_class = Event("CLASS", at(9), at(10))
        later_class = Event("CLASS", at(14), at(15))
        gym = Event("GYM", at(18, 30), at(19, 30))
        keys = auto_alarm_keys((later_class, gym, first_class), settings)
        self.assertEqual(keys, {first_class.key})

    def test_a_past_first_event_still_owns_the_automatic_slot(self):
        settings = Settings(
            event_alarms=(
                EventAlarmSetting("CLASS", minutes_before=45),
                EventAlarmSetting("GYM", minutes_before=30),
            )
        )
        morning_class = Event("CLASS", at(9), at(10))
        evening_gym = Event("GYM", at(18, 30), at(19, 30))
        keys = auto_alarm_keys((morning_class, evening_gym), settings)
        self.assertEqual(keys, {morning_class.key})

    def test_auto_alarm_can_be_disabled_for_a_type(self):
        settings = Settings(
            event_alarms=(
                EventAlarmSetting(
                    "CLASS", minutes_before=45, auto_alarm=False
                ),
            )
        )
        self.assertEqual(
            auto_alarm_keys((Event("CLASS", at(9), at(10)),), settings),
            set(),
        )

    def test_manual_override_wins_over_the_automatic_choice(self):
        event = Event("CLASS", at(9), at(10))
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
