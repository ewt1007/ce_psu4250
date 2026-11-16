"""Calculate event wake-up times and build the upcoming alarm list."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterable, Optional

from .event_filter import (
    auto_alarm_keys,
    event_alarm_is_enabled,
    event_alarm_setting,
)
from .events import Event, events_in_window
from .settings import Settings


@dataclass(frozen=True)
class ScheduledAlarm:
    """One event alarm the clock can ring.

    The event's start and end are carried with the alarm so the display can
    show the event time without a second lookup.
    """

    at: datetime
    label: str
    event_key: Optional[str] = None
    event_start: Optional[datetime] = None
    event_end: Optional[datetime] = None


def event_alarm_time(event: Event, minutes_before: int) -> datetime:
    """Return the alarm time for an event with the given wake-up buffer."""
    return event.start - timedelta(minutes=minutes_before)


def scheduled_event_alarms(
    events: Iterable[Event],
    settings: Settings,
    now: datetime,
    *,
    future_only: bool = False,
) -> tuple[ScheduledAlarm, ...]:
    """Return the effective event alarms for events in the next 24 hours.

    Automatic alarms are only created for the first matching event of each
    day.  A manual ``alarm_enabled`` value on an event overrides that choice.
    With ``future_only`` the result omits alarms whose time has already
    passed; the alarm controller asks for the full list so it can still notice
    an alarm crossed between two updates.
    """
    events = tuple(events)
    automatic_keys = auto_alarm_keys(events, settings)
    alarms: list[ScheduledAlarm] = []

    for event in events_in_window(events, now):
        if not event_alarm_is_enabled(event, automatic_keys):
            continue

        rule = event_alarm_setting(settings, event)
        minutes_before = rule.minutes_before if rule is not None else 0
        at = event_alarm_time(event, minutes_before)
        if future_only and at <= now:
            continue

        label = event.name.strip().upper() or "EVENT"
        alarms.append(
            ScheduledAlarm(
                at=at,
                label=label,
                event_key=event.key,
                event_start=event.start,
                event_end=event.end,
            )
        )

    alarms.sort(
        key=lambda alarm: (
            alarm.at,
            alarm.event_start or alarm.at,
            alarm.label,
        )
    )
    return tuple(alarms)
