"""Match calendar events to their configured alarm rules.

The user configures a list of event types in ``settings.event_alarms``.  Each
rule supplies a wake-up buffer and says whether that type may create the
automatic alarm for a day.  Only the first matching event of a day is selected
automatically; later events of the same or another type do not create a second
automatic alarm.
"""

from __future__ import annotations

from datetime import date
from typing import AbstractSet, Iterable, Optional

from .events import Event
from .settings import EventAlarmSetting, Settings


def event_alarm_setting(
    settings: Settings, event: Event
) -> Optional[EventAlarmSetting]:
    """Return the configured rule for ``event``, matching the name exactly.

    Event type matching is case-insensitive, so ``"Class"`` in the calendar
    matches a ``"CLASS"`` rule.
    """
    name = event.name.strip().upper()
    for rule in settings.event_alarms:
        if rule.name.strip().upper() == name:
            return rule
    return None


def auto_alarm_keys(
    events: Iterable[Event], settings: Settings
) -> set[str]:
    """Return the event keys that own an automatic alarm for their day.

    The earliest event of each calendar day whose type has ``auto_alarm=True``
    wins.  Ties are broken by end time and then name so the choice is stable.
    """
    first_by_day: dict[date, Event] = {}
    for event in events:
        rule = event_alarm_setting(settings, event)
        if rule is None or not rule.auto_alarm:
            continue

        day = event.start.date()
        current = first_by_day.get(day)
        if current is None or (event.start, event.end, event.name) < (
            current.start,
            current.end,
            current.name,
        ):
            first_by_day[day] = event

    return {event.key for event in first_by_day.values()}


def event_alarm_is_enabled(
    event: Event, automatic_keys: AbstractSet[str]
) -> bool:
    """Apply the manual override, falling back to the automatic choice."""
    if event.alarm_enabled is not None:
        return event.alarm_enabled
    return event.key in automatic_keys
