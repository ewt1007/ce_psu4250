import unittest
from datetime import datetime, time, timedelta, timezone

from src.events import Event
from src.scheduler import (
    event_alarm_time,
    scheduled_event_alarms,
    scheduled_default_alarm,
)
from src.settings import EventAlarmSetting, Settings, DefaultAlarmSetting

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
        event = Event("CLASS", at(9), at(10))
        self.assertEqual(event_alarm_time(event, 45), at(8, 15))
        self.assertEqual(event_alarm_time(event, 0), at(9))

    def test_first_matching_event_gets_the_automatic_alarm(self):
        settings = Settings(
            event_alarms=(
                EventAlarmSetting(
                    "CLASS", minutes_before=45, sound="bell"
                ),
            )
        )
        event = Event("CLASS", at(9), at(10))
        alarms = scheduled_event_alarms((event,), settings, MORNING)

        self.assertEqual(len(alarms), 1)
        self.assertEqual(alarms[0].at, at(8, 15))
        self.assertEqual(alarms[0].label, "CLASS")
        self.assertEqual(alarms[0].sound, "bell")
        self.assertEqual(alarms[0].event_start, at(9))
        self.assertEqual(alarms[0].event_end, at(10))

    def test_later_matching_events_do_not_get_automatic_alarms(self):
        settings = Settings(
            event_alarms=(
                EventAlarmSetting("CLASS", minutes_before=45),
                EventAlarmSetting("GYM", minutes_before=30),
            )
        )
        events = (
            Event("CLASS", at(9), at(10)),
            Event("CLASS", at(14), at(15)),
            Event("GYM", at(18, 30), at(19, 30)),
        )
        alarms = scheduled_event_alarms(events, settings, MORNING)
        self.assertEqual([alarm.label for alarm in alarms], ["CLASS"])
        self.assertEqual(alarms[0].at, at(8, 15))

    def test_manual_override_adds_a_later_event_alarm(self):
        settings = Settings(
            event_alarms=(
                EventAlarmSetting("CLASS", minutes_before=45),
            )
        )
        first = Event("CLASS", at(9), at(10))
        later = Event("CLASS", at(14), at(15), alarm_enabled=True)
        alarms = scheduled_event_alarms((first, later), settings, MORNING)
        self.assertEqual([alarm.at for alarm in alarms], [at(8, 15), at(13, 15)])

    def test_manual_override_can_suppress_the_automatic_alarm(self):
        settings = Settings(
            event_alarms=(EventAlarmSetting("CLASS", minutes_before=45),)
        )
        event = Event("CLASS", at(9), at(10), alarm_enabled=False)
        self.assertEqual(
            scheduled_event_alarms((event,), settings, MORNING), ()
        )

    def test_unconfigured_event_uses_no_buffer_when_switched_on(self):
        event = Event("LUNCH", at(12, 30), at(13, 30), alarm_enabled=True)
        alarms = scheduled_event_alarms((event,), Settings(), MORNING)
        self.assertEqual(len(alarms), 1)
        self.assertEqual(alarms[0].at, at(12, 30))
        self.assertEqual(alarms[0].label, "LUNCH")

    def test_future_only_omits_alarms_that_have_already_passed(self):
        settings = Settings(
            event_alarms=(EventAlarmSetting("CLASS", minutes_before=45),)
        )
        event = Event("CLASS", at(9), at(10))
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
            event_alarms=(
                EventAlarmSetting("CLASS", minutes_before=45),
                EventAlarmSetting("LUNCH", minutes_before=10),
            )
        )
        events = (
            Event("CLASS", at(9), at(10)),
            Event("LUNCH", at(12, 30), at(13, 30), alarm_enabled=True),
        )
        alarms = scheduled_event_alarms(events, settings, MORNING)
        self.assertEqual([alarm.at for alarm in alarms], [at(8, 15), at(12, 20)])

    def test_events_outside_the_next_24_hours_are_ignored(self):
        settings = Settings(
            event_alarms=(EventAlarmSetting("CLASS", minutes_before=45),)
        )
        event = Event("CLASS", at(20, day_offset=1), at(21, day_offset=1))
        self.assertEqual(
            scheduled_event_alarms((event,), settings, MORNING), ()
        )


if __name__ == "__main__":
    unittest.main()
