"""Calendar events and the next-24-hours window used by schedule mode.

Every event is produced by a configured calendar and carries that calendar's
name in :attr:`Event.event_type`.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Iterable, Optional


@dataclass(frozen=True)
class Event:
    """One calendar event, with an optional manual alarm override.

    ``alarm_enabled`` is a three-state value: ``None`` means "use the event
    type's automatic rule", ``True`` forces an alarm for this event, and
    ``False`` suppresses an alarm that would otherwise be automatic.

    ``event_type`` is the configured calendar type used for alarm rules (for
    example ``CLASS``).  The displayed event keeps its real title in ``name``.
    """

    name: str
    start: datetime
    end: datetime
    alarm_enabled: Optional[bool] = None
    event_type: Optional[str] = None

    @property
    def key(self) -> str:
        """A stable identity for replacing this event in a list."""
        kind = self.event_type or ""
        return (
            f"{self.start.isoformat()}|{self.end.isoformat()}|"
            f"{kind}|{self.name}"
        )

    def with_alarm(self, enabled: Optional[bool]) -> "Event":
        return replace(self, alarm_enabled=enabled)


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
