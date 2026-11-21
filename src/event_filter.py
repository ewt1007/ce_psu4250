"""Match calendar events to their calendar's alarm rule.

Every event comes from a configured calendar.  The calendar name is the event
type, and that calendar supplies the wake-up buffer, automatic-alarm flag, and
sound.  Only the first auto-alarm event of a day is selected automatically.
"""

from __future__ import annotations

from datetime import date
from typing import AbstractSet, Iterable, Optional

from .events import Event
from .settings import CalendarSetting, Settings


def calendar_alarm_setting(
    settings: Settings, event: Event
) -> Optional[CalendarSetting]:
    """Return the configured calendar rule for ``event``."""
    name = (event.event_type or "").strip().lower()
    if not name:
        return None
    for calendar in settings.calendars:
        if calendar.event_type == name:
            return calendar
    return None


def auto_alarm_keys(
    events: Iterable[Event], settings: Settings
) -> set[str]:
    """Return the event keys that own an automatic alarm for their day.

    The earliest event of each calendar day whose calendar has
    ``auto_alarm=True`` wins.  Ties are broken by end time and then name.
    """
    first_by_day: dict[date, Event] = {}
    for event in events:
        rule = calendar_alarm_setting(settings, event)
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
