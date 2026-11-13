"""Clock display helpers.

The board keeps its system clock synchronised over NTP.  This module turns the
system time into the pieces the screen needs: a local timezone, formatted time
and date strings, and a sleep interval that keeps updates aligned to the next
second (or minute).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, tzinfo
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def resolve_timezone(name: Optional[str]) -> Optional[tzinfo]:
    """Resolve an IANA timezone name, or ``None`` for the system local time."""
    if name is None or not name.strip() or name.strip().lower() == "local":
        return None
    try:
        return ZoneInfo(name.strip())
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError(f"Unknown timezone: {name}") from error


@dataclass
class Clock:
    """A source of the current local time."""

    timezone: Optional[tzinfo] = None

    def now(self) -> datetime:
        if self.timezone is None:
            return datetime.now().astimezone()
        return datetime.now(self.timezone)


@dataclass
class FixedClock:
    """A clock fixed at one instant, used for previews and tests."""

    current: datetime

    def now(self) -> datetime:
        return self.current


def format_clock_time(moment: datetime, include_seconds: bool = False) -> str:
    """Format a 24-hour time as ``HH:MM`` (or ``HH:MM:SS``)."""
    return moment.strftime("%H:%M:%S" if include_seconds else "%H:%M")


def format_date_words(moment: datetime) -> str:
    """Format the date as words, for example ``Friday, November 13, 2026``."""
    return f"{moment.strftime('%A, %B')} {moment.day}, {moment.year}"


def seconds_progress(moment: datetime) -> float:
    """Return how far through the current minute we are, from 0 to 1."""
    return (moment.second + moment.microsecond / 1_000_000) / 60.0


def greeting(moment: datetime) -> str:
    """Return a time-of-day greeting."""
    hour = moment.hour
    if 5 <= hour < 12:
        return "GOOD MORNING"
    if 12 <= hour < 17:
        return "GOOD AFTERNOON"
    if 17 <= hour < 22:
        return "GOOD EVENING"
    return "GOOD NIGHT"


def sleep_delay(moment: datetime, show_seconds: bool = True) -> float:
    """Return the delay until the next whole second or minute."""
    if show_seconds:
        delay = 1.0 - moment.microsecond / 1_000_000
    else:
        delay = 60.0 - moment.second - moment.microsecond / 1_000_000
    return max(0.05, delay)
