import unittest
from datetime import datetime, time, timedelta, timezone

from src.events import Event
from src.scheduler import (
    event_alarm_time,
    scheduled_default_alarm,
    scheduled_event_alarms,
)
from src.settings import CalendarSetting, DefaultAlarmSetting, Settings

EST = timezone(timedelta(hours=-5), "EST")
MORNING = datetime(2026, 11, 13, 7, 0, 0, tzinfo=EST)


def at(hour, minute=0, day_offset=0):
    return datetime.combine(
        MORNING.date() + timedelta(days=day_offset),
        datetime.min.time(),
        tzinfo=EST,
    ).replace(hour=hour, minute=minute)


class DefaultAlarmTests(unittest.TestCase):
    def test_default_alarm_uses_the_next_occurrence(self):
        settings = Settings(
            default_alarm=DefaultAlarmSetting(
                at=time(8, 30), enabled=True, sound="chime"
            )
        )
        alarm = scheduled_default_alarm(settings, MORNING)
        self.assertIsNotNone(alarm)
        self.assertEqual(alarm.at, at(8, 30))
        self.assertEqual(alarm.label, "DEFAULT ALARM")
        self.assertEqual(alarm.sound, "chime")
        self.assertTrue(alarm.is_default)

    def test_passed_default_alarm_uses_tomorrow(self):
        settings = Settings(
            default_alarm=DefaultAlarmSetting(
                at=time(6, 0), enabled=True
            )
        )
        alarm = scheduled_default_alarm(settings, MORNING)
        self.assertEqual(alarm.at, at(6, day_offset=1))

    def test_disabled_default_alarm_is_not_scheduled(self):
        settings = Settings(
            default_alarm=DefaultAlarmSetting(
                at=time(8, 30), enabled=False
            )
        )
        self.assertIsNone(scheduled_default_alarm(settings, MORNING))


class SchedulerTests(unittest.TestCase):
    def test_alarm_time_subtracts_the_buffer(self):
        event = Event(
            "Algorithms", at(9), at(10), event_type="class"
        )
        self.assertEqual(event_alarm_time(event, 45), at(8, 15))
        self.assertEqual(event_alarm_time(event, 0), at(9))

    def test_first_matching_event_gets_the_automatic_alarm(self):
        settings = Settings(
            calendars=(
                CalendarSetting(
                    "Class", minutes_before=45, sound="bell"
                ),
            )
        )
        event = Event(
            "Algorithms", at(9), at(10), event_type="class"
        )
        alarms = scheduled_event_alarms((event,), settings, MORNING)

        self.assertEqual(len(alarms), 1)
        self.assertEqual(alarms[0].at, at(8, 15))
        self.assertEqual(alarms[0].label, "ALGORITHMS")
        self.assertEqual(alarms[0].sound, "bell")
        self.assertEqual(alarms[0].event_start, at(9))
        self.assertEqual(alarms[0].event_end, at(10))

    def test_later_matching_events_do_not_get_automatic_alarms(self):
        settings = Settings(
            calendars=(
                CalendarSetting("Class", minutes_before=45),
                CalendarSetting("Gym", minutes_before=30),
            )
        )
        events = (
            Event("Algorithms", at(9), at(10), event_type="class"),
            Event("Compilers", at(14), at(15), event_type="class"),
            Event("Workout", at(18, 30), at(19, 30), event_type="gym"),
        )
        alarms = scheduled_event_alarms(events, settings, MORNING)
        self.assertEqual(
            [alarm.label for alarm in alarms], ["ALGORITHMS"]
        )
        self.assertEqual(alarms[0].at, at(8, 15))

    def test_afternoon_event_does_not_get_an_automatic_alarm(self):
        settings = Settings(
            calendars=(CalendarSetting("Class", minutes_before=45),)
        )
        event = Event(
            "Compilers", at(14), at(15), event_type="class"
        )
        self.assertEqual(
            scheduled_event_alarms((event,), settings, MORNING), ()
        )

    def test_afternoon_event_can_be_enabled_manually(self):
        settings = Settings(
            calendars=(CalendarSetting("Class", minutes_before=45),)
        )
        event = Event(
            "Compilers",
            at(14),
            at(15),
            alarm_enabled=True,
            event_type="class",
        )
        alarms = scheduled_event_alarms((event,), settings, MORNING)
        self.assertEqual(len(alarms), 1)
        self.assertEqual(alarms[0].at, at(13, 15))

    def test_manual_override_adds_a_later_event_alarm(self):
        settings = Settings(
            calendars=(CalendarSetting("Class", minutes_before=45),)
        )
        first = Event(
            "Algorithms", at(9), at(10), event_type="class"
        )
        later = Event(
            "Compilers",
            at(14),
            at(15),
            alarm_enabled=True,
            event_type="class",
        )
        alarms = scheduled_event_alarms((first, later), settings, MORNING)
        self.assertEqual(
            [alarm.at for alarm in alarms], [at(8, 15), at(13, 15)]
        )

    def test_manual_override_can_suppress_the_automatic_alarm(self):
        settings = Settings(
            calendars=(CalendarSetting("Class", minutes_before=45),)
        )
        event = Event(
            "Algorithms",
            at(9),
            at(10),
            alarm_enabled=False,
            event_type="class",
        )
        self.assertEqual(
            scheduled_event_alarms((event,), settings, MORNING), ()
        )

    def test_event_without_a_configured_calendar_is_ignored(self):
        event = Event(
            "Lunch",
            at(12, 30),
            at(13, 30),
            alarm_enabled=True,
            event_type="lunch",
        )
        alarms = scheduled_event_alarms((event,), Settings(), MORNING)
        self.assertEqual(alarms, ())

    def test_future_only_omits_alarms_that_have_already_passed(self):
        settings = Settings(
            calendars=(CalendarSetting("Class", minutes_before=45),)
        )
        event = Event(
            "Algorithms", at(9), at(10), event_type="class"
        )
        self.assertEqual(
            scheduled_event_alarms(
                (event,), settings, at(9), future_only=True
            ),
            (),
        )
        self.assertEqual(
            len(scheduled_event_alarms((event,), settings, at(9))), 1
        )

    def test_alarms_are_sorted_by_alarm_time(self):
        settings = Settings(
            calendars=(
                CalendarSetting("Class", minutes_before=45),
                CalendarSetting("Lunch", minutes_before=10),
            )
        )
        events = (
            Event("Algorithms", at(9), at(10), event_type="class"),
            Event(
                "Food",
                at(12, 30),
                at(13, 30),
                alarm_enabled=True,
                event_type="lunch",
            ),
        )
        alarms = scheduled_event_alarms(events, settings, MORNING)
        self.assertEqual(
            [alarm.at for alarm in alarms], [at(8, 15), at(12, 20)]
        )

    def test_events_outside_the_next_24_hours_are_ignored(self):
        settings = Settings(
            calendars=(CalendarSetting("Class", minutes_before=45),)
        )
        event = Event(
            "Algorithms",
            at(20, day_offset=1),
            at(21, day_offset=1),
            event_type="class",
        )
        self.assertEqual(
            scheduled_event_alarms((event,), settings, MORNING), ()
        )


if __name__ == "__main__":
    unittest.main()
