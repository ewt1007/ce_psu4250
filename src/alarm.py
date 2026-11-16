"""Event alarm scheduling and snooze/dismiss controls."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from enum import Enum
from typing import Iterable, Optional, Protocol

from .scheduler import ScheduledAlarm
from .settings import Settings

LOG = logging.getLogger(__name__)


class AlarmState(str, Enum):
    IDLE = "idle"
    RINGING = "ringing"
    SNOOZED = "snoozed"


class AlarmSound(Protocol):
    """A looping alarm sound."""

    def start(self) -> None:
        ...

    def stop(self) -> None:
        ...

    def close(self) -> None:
        ...


class NullAlarmSound:
    """Silent alarm used for tests and ``--no-sound``."""

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass

    def close(self) -> None:
        pass


class AlarmController:
    """Own the event alarm state machine.

    The controller is independent of the display.  It watches event alarm
    times, starts and stops sound, and handles snooze and dismiss.  There is no
    repeating daily alarm; every alarm comes from the calendar.
    """

    def __init__(
        self,
        settings: Settings,
        sound: Optional[AlarmSound] = None,
        now: Optional[datetime] = None,
    ):
        self.settings = settings
        self.sound = sound or NullAlarmSound()
        self.enabled = True
        self.state = AlarmState.IDLE
        self.snooze_until: Optional[datetime] = None
        self.ringing_since: Optional[datetime] = None
        self.last_dismissed: Optional[datetime] = None
        self.event_alarms: tuple[ScheduledAlarm, ...] = ()
        self.active_alarm: Optional[ScheduledAlarm] = None
        self._last_update = now

    def set_event_alarms(self, alarms: Iterable[ScheduledAlarm]) -> None:
        """Replace the event alarms the controller should consider."""
        self.event_alarms = tuple(alarms)

    def set_enabled(
        self, enabled: bool, now: Optional[datetime] = None
    ) -> bool:
        """Turn alarm mode on or off without changing the event alarms."""
        self.enabled = bool(enabled)
        if not self.enabled:
            self._stop_sound()
            self.state = AlarmState.IDLE
            self.snooze_until = None
            self.active_alarm = None
        if now is not None:
            self._last_update = now
        LOG.info("Alarm mode %s", "enabled" if self.enabled else "disabled")
        return self.enabled

    def next_alarm(self, now: datetime) -> Optional[ScheduledAlarm]:
        """Return the earliest event alarm after ``now``."""
        if not self.enabled:
            return None
        candidates = [
            alarm for alarm in self.event_alarms if alarm.at > now
        ]
        if not candidates:
            return None
        return min(candidates, key=lambda alarm: alarm.at)

    def next_wake(self, now: datetime) -> Optional[datetime]:
        """Return the next time the clock will make noise."""
        if not self.enabled:
            return None
        if self.state == AlarmState.SNOOZED and self.snooze_until is not None:
            return self.snooze_until
        if self.state == AlarmState.RINGING:
            return now
        alarm = self.next_alarm(now)
        return alarm.at if alarm is not None else None

    def update(self, now: datetime) -> None:
        """Advance the state machine to ``now``."""
        if not self.enabled:
            if (
                self.state != AlarmState.IDLE
                or self.active_alarm is not None
                or self.snooze_until is not None
            ):
                self._stop_sound()
                self.state = AlarmState.IDLE
                self.snooze_until = None
                self.active_alarm = None
            self._last_update = now
            return

        if self.state == AlarmState.RINGING:
            self._last_update = now
            return

        if self.state == AlarmState.SNOOZED:
            if self.snooze_until is not None and now >= self.snooze_until:
                alarm = self.active_alarm or ScheduledAlarm(
                    at=self.snooze_until,
                    label="ALARM",
                )
                self._ring(now, alarm)
            self._last_update = now
            return

        self.active_alarm = None
        if self._last_update is not None:
            crossed = [
                alarm
                for alarm in self.event_alarms
                if self._last_update < alarm.at <= now
            ]
            if crossed:
                self._ring(
                    now, min(crossed, key=lambda alarm: alarm.at)
                )

        self._last_update = now

    def _ring(self, now: datetime, alarm: ScheduledAlarm) -> None:
        LOG.info("Alarm ringing: %s", alarm.label)
        self.active_alarm = alarm
        self.state = AlarmState.RINGING
        self.ringing_since = now
        self.snooze_until = None
        self.sound.start()

    def _stop_sound(self) -> None:
        try:
            self.sound.stop()
        except Exception:  # Sound must never crash the clock loop.
            LOG.exception("Could not stop alarm sound")

    def dismiss(self, now: Optional[datetime] = None) -> bool:
        """Stop the current alarm or cancel a pending snooze."""
        was_active = self.state in (AlarmState.RINGING, AlarmState.SNOOZED)
        self._stop_sound()
        self.state = AlarmState.IDLE
        self.snooze_until = None
        self.active_alarm = None
        self.last_dismissed = now
        if was_active and now is not None:
            self._last_update = now
        return was_active

    def snooze(self, now: datetime) -> bool:
        """Silence the alarm and ring again after ``snooze_minutes``."""
        if not self.enabled or self.state != AlarmState.RINGING:
            return False
        self._stop_sound()
        self.snooze_until = now + timedelta(minutes=self.settings.snooze_minutes)
        self.state = AlarmState.SNOOZED
        self._last_update = now
        LOG.info("Alarm snoozed until %s", self.snooze_until.strftime("%H:%M"))
        return True

    def force_ring(
        self, now: datetime, alarm: Optional[ScheduledAlarm] = None
    ) -> None:
        """Start ringing immediately; used by the ``--test-alarm`` option.

        The next scheduled event is used when there is one, so the ringing
        screen still shows realistic event details.  With no upcoming event,
        a synthetic test alarm is rung instead.
        """
        if alarm is None:
            alarm = self.next_alarm(now)
        if alarm is None:
            alarm = ScheduledAlarm(at=now, label="TEST ALARM")
        self._ring(now, alarm)
        self._last_update = now

    def close(self) -> None:
        self._stop_sound()
        try:
            self.sound.close()
        except Exception:
            LOG.exception("Could not close alarm sound")
