"""Calendar events and the next-24-hours window used by schedule mode."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta
from typing import Iterable, Optional


@dataclass(frozen=True)
class Event:
    """One calendar event, with an optional manual alarm override.

    ``alarm_enabled`` is a three-state value: ``None`` means "use the event
    type's automatic rule", ``True`` forces an alarm for this event, and
    ``False`` suppresses an alarm that would otherwise be automatic.
    """

    name: str
    start: datetime
    end: datetime
    alarm_enabled: Optional[bool] = None

    @property
    def key(self) -> str:
        """A stable identity for replacing this event in a list."""
        return f"{self.start.isoformat()}|{self.end.isoformat()}|{self.name}"

    def with_alarm(self, enabled: Optional[bool]) -> "Event":
        return replace(self, alarm_enabled=enabled)


# The example calendar is a repeating weekday-style schedule.  It is used until
# Google Calendar synchronization supplies real events.
EXAMPLE_EVENTS = (
    ("CLASS", "10:10", "11:00"),
    ("LUNCH", "11:15", "12:00"),
    ("CLASS", "13:25", "14:15"),
    ("STUDY", "14:30", "16:00"),
    ("PRACTICE", "16:15", "18:15"),
    ("DINNER", "18:30", "19:30")
)


def _parse_example_time(value: str) -> time:
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


def example_events(now: datetime) -> tuple[Event, ...]:
    """Build today's and tomorrow's example events for the given moment.

    Two days are generated so the next-24-hours window is never empty just
    because the clock is running late in the day.
    """
    events: list[Event] = []
    for day_offset in (0, 1):
        day = now.date() + timedelta(days=day_offset)
        for name, start_text, end_text in EXAMPLE_EVENTS:
            start = datetime.combine(
                day, _parse_example_time(start_text), tzinfo=now.tzinfo
            )
            end = datetime.combine(
                day, _parse_example_time(end_text), tzinfo=now.tzinfo
            )
            events.append(Event(name=name, start=start, end=end))
    return tuple(events)


def events_in_window(
    events: Iterable[Event], now: datetime, hours: int = 24
) -> tuple[Event, ...]:
    """Return events that overlap the next ``hours`` hours, sorted by start.

    An event that is already in progress is included; the first item is
    therefore the event the user should be looking at right now.
    """
    window_end = now + timedelta(hours=hours)
    selected = [
        event
        for event in events
        if event.end > now and event.start < window_end
    ]
    selected.sort(key=lambda event: (event.start, event.end, event.name))
    return tuple(selected)


def find_event(events: Iterable[Event], key: str) -> Optional[Event]:
    """Find an event by :attr:`Event.key`."""
    for event in events:
        if event.key == key:
            return event
    return None
