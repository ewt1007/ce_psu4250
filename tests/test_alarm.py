import unittest
from datetime import datetime, time, timedelta, timezone

from src.alarm import AlarmController, AlarmState
from src.scheduler import ScheduledAlarm
from src.settings import Settings, DefaultAlarmSetting

EST = timezone(timedelta(hours=-5), "EST")


class RecordingSound:
    def __init__(self):
        self.started = 0
        self.stopped = 0
        self.closed = False
        self.sounds = []

    def start(self, sound=None):
        self.started += 1
        self.sounds.append(sound)

    def stop(self):
        self.stopped += 1

    def close(self):
        self.closed = True


def make_controller(
    moment=datetime(2026, 11, 14, 7, 59, 59, tzinfo=EST),
    *,
    snooze_minutes=9,
):
    settings = Settings(timezone="EST", snooze_minutes=snooze_minutes)
    sound = RecordingSound()
    controller = AlarmController(settings, sound=sound, now=moment)
    return controller, sound


def event_alarm(moment, label="CLASS"):
    return ScheduledAlarm(at=moment, label=label)


class EventAlarmTriggerTests(unittest.TestCase):
    def test_event_alarm_rings_when_its_time_is_crossed(self):
        controller, sound = make_controller()
        alarm = event_alarm(datetime(2026, 11, 14, 8, 0, tzinfo=EST))
        controller.set_event_alarms((alarm,))
        controller.update(datetime(2026, 11, 14, 8, 0, 0, tzinfo=EST))

        self.assertEqual(controller.state, AlarmState.RINGING)
        self.assertEqual(controller.active_alarm, alarm)
        self.assertEqual(sound.started, 1)

    def test_event_alarm_uses_its_configured_sound(self):
        controller, sound = make_controller()
        alarm = ScheduledAlarm(
            at=datetime(2026, 11, 14, 8, 0, tzinfo=EST),
            label="CLASS",
            sound="chime",
        )
        controller.set_event_alarms((alarm,))
        controller.update(datetime(2026, 11, 14, 8, 0, tzinfo=EST))

        self.assertEqual(sound.sounds, ["chime"])

    def test_event_alarm_does_not_ring_retroactively_at_startup(self):
        controller, sound = make_controller(
            datetime(2026, 11, 14, 8, 1, 0, tzinfo=EST)
        )
        alarm = event_alarm(datetime(2026, 11, 14, 8, 0, tzinfo=EST))
        controller.set_event_alarms((alarm,))
        controller.update(datetime(2026, 11, 14, 8, 2, 0, tzinfo=EST))

        self.assertEqual(controller.state, AlarmState.IDLE)
        self.assertEqual(sound.started, 0)

    def test_missed_event_alarm_rings_when_clock_wakes_up_late(self):
        controller, sound = make_controller()
        alarm = event_alarm(datetime(2026, 11, 14, 8, 0, tzinfo=EST))
        controller.set_event_alarms((alarm,))
        controller.update(datetime(2026, 11, 14, 8, 30, 0, tzinfo=EST))

        self.assertEqual(controller.state, AlarmState.RINGING)
        self.assertEqual(sound.started, 1)

    def test_earliest_crossed_event_alarm_wins(self):
        controller, _sound = make_controller(
            datetime(2026, 11, 14, 8, 0, 0, tzinfo=EST)
        )
        first = event_alarm(
            datetime(2026, 11, 14, 8, 1, tzinfo=EST), "STUDY"
        )
        second = event_alarm(
            datetime(2026, 11, 14, 8, 2, tzinfo=EST), "CLASS"
        )
        controller.set_event_alarms((second, first))
        controller.update(datetime(2026, 11, 14, 8, 3, tzinfo=EST))

        self.assertEqual(controller.active_alarm, first)

    def test_no_event_alarms_leaves_the_controller_idle(self):
        controller, sound = make_controller()
        controller.update(datetime(2026, 11, 14, 8, 0, tzinfo=EST))
        self.assertEqual(controller.state, AlarmState.IDLE)
        self.assertEqual(sound.started, 0)


class SnoozeAndDismissTests(unittest.TestCase):
    def test_snooze_stops_sound_and_rings_again(self):
        controller, sound = make_controller()
        alarm = event_alarm(datetime(2026, 11, 14, 8, 0, tzinfo=EST))
        controller.set_event_alarms((alarm,))
        controller.update(datetime(2026, 11, 14, 8, 0, 0, tzinfo=EST))
        self.assertTrue(
            controller.snooze(datetime(2026, 11, 14, 8, 0, 5, tzinfo=EST))
        )
        self.assertEqual(controller.state, AlarmState.SNOOZED)
        self.assertEqual(controller.active_alarm, alarm)
        self.assertEqual(
            controller.snooze_until,
            datetime(2026, 11, 14, 8, 9, 5, tzinfo=EST),
        )
        self.assertGreaterEqual(sound.stopped, 1)

        controller.update(datetime(2026, 11, 14, 8, 9, 4, tzinfo=EST))
        self.assertEqual(controller.state, AlarmState.SNOOZED)
        controller.update(datetime(2026, 11, 14, 8, 9, 5, tzinfo=EST))
        self.assertEqual(controller.state, AlarmState.RINGING)
        self.assertEqual(sound.started, 2)

    def test_snooze_without_ringing_is_rejected(self):
        controller, _sound = make_controller()
        self.assertFalse(
            controller.snooze(datetime(2026, 11, 14, 7, 0, 0, tzinfo=EST))
        )
        self.assertEqual(controller.state, AlarmState.IDLE)

    def test_dismiss_stops_ringing_and_clears_the_event(self):
        controller, sound = make_controller()
        alarm = event_alarm(datetime(2026, 11, 14, 8, 0, tzinfo=EST))
        controller.set_event_alarms((alarm,))
        controller.update(datetime(2026, 11, 14, 8, 0, 0, tzinfo=EST))
        moment = datetime(2026, 11, 14, 8, 0, 10, tzinfo=EST)
        self.assertTrue(controller.dismiss(moment))

        self.assertEqual(controller.state, AlarmState.IDLE)
        self.assertIsNone(controller.active_alarm)
        self.assertEqual(controller.last_dismissed, moment)
        self.assertGreaterEqual(sound.stopped, 1)

    def test_snoozed_alarm_cannot_be_snoozed_again(self):
        controller, _sound = make_controller()
        alarm = event_alarm(datetime(2026, 11, 14, 8, 0, tzinfo=EST))
        controller.set_event_alarms((alarm,))
        controller.update(datetime(2026, 11, 14, 8, 0, 0, tzinfo=EST))
        controller.snooze(datetime(2026, 11, 14, 8, 0, 5, tzinfo=EST))
        until = controller.snooze_until

        self.assertFalse(
            controller.snooze(datetime(2026, 11, 14, 8, 1, 0, tzinfo=EST))
        )
        self.assertEqual(controller.snooze_until, until)
        self.assertEqual(controller.state, AlarmState.SNOOZED)

    def test_dismiss_cancels_a_pending_snooze(self):
        controller, _sound = make_controller()
        alarm = event_alarm(datetime(2026, 11, 14, 8, 0, tzinfo=EST))
        controller.set_event_alarms((alarm,))
        controller.update(datetime(2026, 11, 14, 8, 0, 0, tzinfo=EST))
        controller.snooze(datetime(2026, 11, 14, 8, 0, 5, tzinfo=EST))
        self.assertTrue(
            controller.dismiss(datetime(2026, 11, 14, 8, 1, 0, tzinfo=EST))
        )
        self.assertIsNone(controller.snooze_until)
        self.assertEqual(controller.state, AlarmState.IDLE)

    def test_snooze_survives_an_empty_alarm_refresh(self):
        controller, _sound = make_controller()
        alarm = event_alarm(datetime(2026, 11, 14, 8, 0, tzinfo=EST))
        controller.set_event_alarms((alarm,))
        controller.update(datetime(2026, 11, 14, 8, 0, 0, tzinfo=EST))
        controller.snooze(datetime(2026, 11, 14, 8, 0, 5, tzinfo=EST))

        controller.set_event_alarms(())
        controller.update(datetime(2026, 11, 14, 8, 9, 5, tzinfo=EST))
        self.assertEqual(controller.state, AlarmState.RINGING)


class DefaultAlarmTests(unittest.TestCase):
    def make_default_controller(self, moment):
        settings = Settings(
            timezone="EST",
            default_alarm=DefaultAlarmSetting(
                at=time(8, 0), enabled=True
            ),
        )
        sound = RecordingSound()
        controller = AlarmController(settings, sound=sound, now=moment)
        return controller, sound

    def test_default_alarm_rings_when_its_time_is_crossed(self):
        controller, sound = self.make_default_controller(
            datetime(2026, 11, 14, 7, 59, 59, tzinfo=EST)
        )
        controller.update(datetime(2026, 11, 14, 8, 0, tzinfo=EST))

        self.assertEqual(controller.state, AlarmState.RINGING)
        self.assertEqual(controller.active_alarm.label, "DEFAULT ALARM")
        self.assertTrue(controller.active_alarm.is_default)
        self.assertEqual(sound.started, 1)
        self.assertEqual(sound.sounds, ["beep"])

    def test_default_alarm_is_the_earliest_candidate(self):
        controller, _sound = self.make_default_controller(
            datetime(2026, 11, 14, 7, 0, tzinfo=EST)
        )
        event = event_alarm(datetime(2026, 11, 14, 9, 0, tzinfo=EST))
        controller.set_event_alarms((event,))

        self.assertEqual(
            controller.next_alarm(datetime(2026, 11, 14, 7, 0, tzinfo=EST)).at,
            datetime(2026, 11, 14, 8, 0, tzinfo=EST),
        )

    def test_setting_and_disabling_the_default_alarm(self):
        controller, _sound = self.make_default_controller(
            datetime(2026, 11, 14, 7, 0, tzinfo=EST)
        )
        controller.set_default_alarm(
            at=time(6, 30),
            enabled=False,
            now=datetime(2026, 11, 14, 7, 0, tzinfo=EST),
        )

        self.assertEqual(controller.default_alarm.at, time(6, 30))
        self.assertFalse(controller.default_alarm.enabled)
        self.assertIsNone(
            controller.next_alarm(datetime(2026, 11, 14, 7, 0, tzinfo=EST))
        )


class AlarmModeTests(unittest.TestCase):
    def test_alarm_mode_off_prevents_event_alarms_from_ringing(self):
        controller, sound = make_controller()
        alarm = event_alarm(datetime(2026, 11, 14, 8, 0, tzinfo=EST))
        controller.set_event_alarms((alarm,))
        controller.set_enabled(False, datetime(2026, 11, 14, 7, 59, 59, tzinfo=EST))
        controller.update(datetime(2026, 11, 14, 8, 0, tzinfo=EST))

        self.assertEqual(controller.state, AlarmState.IDLE)
        self.assertEqual(sound.started, 0)

    def test_disabling_alarm_mode_cancels_ringing_and_snooze(self):
        controller, sound = make_controller()
        alarm = event_alarm(datetime(2026, 11, 14, 8, 0, tzinfo=EST))
        controller.set_event_alarms((alarm,))
        controller.update(datetime(2026, 11, 14, 8, 0, tzinfo=EST))
        self.assertEqual(controller.state, AlarmState.RINGING)

        controller.set_enabled(False, datetime(2026, 11, 14, 8, 0, 5, tzinfo=EST))
        self.assertEqual(controller.state, AlarmState.IDLE)
        self.assertIsNone(controller.snooze_until)
        self.assertIsNone(controller.active_alarm)
        self.assertGreaterEqual(sound.stopped, 1)

    def test_reenabling_keeps_the_same_event_alarm_list(self):
        controller, _sound = make_controller(
            datetime(2026, 11, 14, 7, 0, tzinfo=EST)
        )
        alarm = event_alarm(datetime(2026, 11, 14, 8, 0, tzinfo=EST))
        controller.set_event_alarms((alarm,))
        controller.set_enabled(False, datetime(2026, 11, 14, 7, 0, tzinfo=EST))
        self.assertIsNone(
            controller.next_alarm(datetime(2026, 11, 14, 7, 0, tzinfo=EST))
        )

        controller.set_enabled(True, datetime(2026, 11, 14, 7, 1, tzinfo=EST))
        self.assertEqual(controller.event_alarms, (alarm,))
        self.assertEqual(
            controller.next_alarm(datetime(2026, 11, 14, 7, 1, tzinfo=EST)),
            alarm,
        )


class NextAlarmTests(unittest.TestCase):
    def test_next_alarm_ignores_past_alarms_and_picks_the_earliest(self):
        controller, _sound = make_controller(
            datetime(2026, 11, 14, 7, 0, tzinfo=EST)
        )
        past = event_alarm(datetime(2026, 11, 14, 6, 0, tzinfo=EST))
        first = event_alarm(datetime(2026, 11, 14, 8, 0, tzinfo=EST))
        second = event_alarm(
            datetime(2026, 11, 14, 9, 0, tzinfo=EST), "GYM"
        )
        controller.set_event_alarms((second, past, first))

        self.assertEqual(
            controller.next_alarm(datetime(2026, 11, 14, 7, 0, tzinfo=EST)),
            first,
        )

    def test_next_wake_prefers_the_snooze_time(self):
        controller, _sound = make_controller(
            datetime(2026, 11, 14, 7, 59, 59, tzinfo=EST)
        )
        controller.set_event_alarms(
            (event_alarm(datetime(2026, 11, 14, 8, 0, tzinfo=EST)),)
        )
        controller.update(datetime(2026, 11, 14, 8, 0, 0, tzinfo=EST))
        controller.snooze(datetime(2026, 11, 14, 8, 0, 5, tzinfo=EST))
        self.assertEqual(
            controller.next_wake(datetime(2026, 11, 14, 8, 1, tzinfo=EST)),
            datetime(2026, 11, 14, 8, 9, 5, tzinfo=EST),
        )

    def test_next_wake_returns_the_next_event_alarm(self):
        controller, _sound = make_controller(
            datetime(2026, 11, 14, 7, 45, tzinfo=EST)
        )
        controller.set_event_alarms(
            (event_alarm(datetime(2026, 11, 14, 8, 0, tzinfo=EST)),)
        )
        self.assertEqual(
            controller.next_wake(datetime(2026, 11, 14, 7, 45, tzinfo=EST)),
            datetime(2026, 11, 14, 8, 0, tzinfo=EST),
        )

    def test_force_ring_uses_the_next_event(self):
        controller, _sound = make_controller(
            datetime(2026, 11, 14, 7, 0, tzinfo=EST)
        )
        alarm = event_alarm(datetime(2026, 11, 14, 8, 0, tzinfo=EST))
        controller.set_event_alarms((alarm,))
        controller.force_ring(datetime(2026, 11, 14, 7, 0, tzinfo=EST))

        self.assertEqual(controller.state, AlarmState.RINGING)
        self.assertEqual(controller.active_alarm, alarm)

    def test_force_ring_without_events_uses_a_test_alarm(self):
        controller, sound = make_controller()
        controller.force_ring(datetime(2026, 11, 14, 7, 0, tzinfo=EST))

        self.assertEqual(controller.state, AlarmState.RINGING)
        self.assertEqual(controller.active_alarm.label, "TEST ALARM")
        self.assertEqual(sound.started, 1)


if __name__ == "__main__":
    unittest.main()
