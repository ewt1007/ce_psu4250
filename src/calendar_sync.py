"""Synchronize calendar events from a Google Calendar iCal feed.

Google Calendar exposes a read-only "Secret address in iCal format" for each
calendar.  That works well for a headless clock: no browser OAuth flow, no
third-party packages, and the feed can be fetched with ``urllib``.

The parser handles timed events, common recurrence rules, exceptions,
RDATE/EXDATE, and a small local cache so the clock keeps working offline.
All-day events are ignored because they have no meaningful alarm time.
"""

from __future__ import annotations

import calendar
import json
import logging
import re
import threading
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Iterable, Optional

from .events import Event
from .settings import CalendarSetting

LOG = logging.getLogger(__name__)

DEFAULT_REFRESH_MINUTES = 15
DEFAULT_WINDOW_DAYS = 7
DEFAULT_TIMEOUT_SECONDS = 15
DEFAULT_INITIAL_RETRY_SECONDS = 10
DEFAULT_MAX_INITIAL_RETRY_SECONDS = 60
_MAX_PERIODS = 10000
_UTC = timezone.utc

_DAY_INDEX = {
    "MO": 0,
    "TU": 1,
    "WE": 2,
    "TH": 3,
    "FR": 4,
    "SA": 5,
    "SU": 6,
}
_BYDAY_PATTERN = re.compile(r"([+-]?\d+)?(MO|TU|WE|TH|FR|SA|SU)")


@dataclass(frozen=True)
class _Component:
    uid: str
    summary: str
    start: datetime
    end: datetime
    rrule: Optional[str]
    exdates: tuple[datetime, ...]
    rdates: tuple[datetime, ...]
    recurrence_id: Optional[datetime]


def _unfold_lines(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.splitlines():
        if raw.startswith((" ", "\t")) and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    return lines


def _parse_line(line: str) -> Optional[tuple[str, dict[str, str], str]]:
    head, separator, value = line.partition(":")
    if not separator:
        return None
    parts = head.split(";")
    name = parts[0].strip().upper()
    if not name:
        return None
    params: dict[str, str] = {}
    for part in parts[1:]:
        key, equals, parameter = part.partition("=")
        if equals:
            params[key.strip().upper()] = parameter.strip().strip('"')
    return name, params, value


def _unescape(value: str) -> str:
    return (
        value.replace("\\N", " ")
        .replace("\\n", " ")
        .replace("\\,", ",")
        .replace("\\;", ";")
        .replace("\\\\", "\\")
        .strip()
    )


def _parse_duration(value: str) -> Optional[timedelta]:
    match = re.fullmatch(
        r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?",
        value.strip().upper(),
    )
    if match is None:
        return None
    days, hours, minutes, seconds = (
        int(part or 0) for part in match.groups()
    )
    return timedelta(
        days=days, hours=hours, minutes=minutes, seconds=seconds
    )


def _parse_datetime(
    value: str,
    params: dict[str, str],
    local_tz,
    tz_cache: dict[str, object],
) -> Optional[datetime]:
    if params.get("VALUE", "").upper() == "DATE":
        return None
    if len(value) == 8 and "T" not in value:
        return None

    tz = local_tz
    if value.endswith("Z"):
        tz = timezone.utc
        value = value[:-1]
    else:
        tzid = params.get("TZID")
        if tzid:
            cached = tz_cache.get(tzid)
            if cached is None:
                try:
                    from zoneinfo import ZoneInfo

                    cached = ZoneInfo(tzid)
                except Exception:
                    LOG.warning("Unknown calendar timezone %s; using local", tzid)
                    cached = local_tz
                tz_cache[tzid] = cached
            tz = cached

    for pattern in ("%Y%m%dT%H%M%S", "%Y%m%dT%H%M"):
        try:
            return datetime.strptime(value, pattern).replace(tzinfo=tz)
        except ValueError:
            continue
    return None


def _parse_datetime_list(
    value: str,
    params: dict[str, str],
    local_tz,
    tz_cache: dict[str, object],
) -> tuple[datetime, ...]:
    parsed: list[datetime] = []
    for item in value.split(","):
        moment = _parse_datetime(
            item.strip(), params, local_tz, tz_cache
        )
        if moment is not None:
            parsed.append(moment)
    return tuple(parsed)


def _parse_until(value: str, start_tz) -> Optional[datetime]:
    value = value.strip()
    if value.endswith("Z"):
        try:
            return datetime.strptime(
                value[:-1], "%Y%m%dT%H%M%S"
            ).replace(tzinfo=timezone.utc).astimezone(start_tz)
        except ValueError:
            return None
    if len(value) == 8 and "T" not in value:
        try:
            day = datetime.strptime(value, "%Y%m%d").date()
        except ValueError:
            return None
        return datetime.combine(day, time(23, 59, 59), tzinfo=start_tz)
    for pattern in ("%Y%m%dT%H%M%S", "%Y%m%dT%H%M"):
        try:
            return datetime.strptime(value, pattern).replace(
                tzinfo=start_tz
            )
        except ValueError:
            continue
    return None


def _parse_rrule(value: str) -> dict[str, str]:
    rule: dict[str, str] = {}
    for part in value.split(";"):
        key, equals, item = part.partition("=")
        if equals:
            rule[key.strip().upper()] = item.strip().upper()
    return rule


def _month_days(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def _nth_weekday(
    year: int, month: int, weekday: int, ordinal: int
) -> Optional[date]:
    if ordinal == 0:
        return None
    if ordinal > 0:
        first = date(year, month, 1)
        offset = (weekday - first.weekday()) % 7
        day = 1 + offset + (ordinal - 1) * 7
        if day <= _month_days(year, month):
            return date(year, month, day)
        return None
    last_day = _month_days(year, month)
    last = date(year, month, last_day)
    offset = (last.weekday() - weekday) % 7
    day = last_day - offset - (abs(ordinal) - 1) * 7
    if day >= 1:
        return date(year, month, day)
    return None


def _parse_byday(
    value: Optional[str],
) -> tuple[tuple[Optional[int], int], ...]:
    if not value:
        return ()
    result = []
    for item in value.split(","):
        match = _BYDAY_PATTERN.fullmatch(item.strip().upper())
        if match:
            result.append(
                (
                    int(match.group(1)) if match.group(1) else None,
                    _DAY_INDEX[match.group(2)],
                )
            )
    return tuple(result)


def _parse_int_list(value: Optional[str]) -> tuple[int, ...]:
    if not value:
        return ()
    result = []
    for item in value.split(","):
        try:
            result.append(int(item))
        except ValueError:
            pass
    return tuple(result)


def _period_candidates(
    frequency: str,
    index: int,
    interval: int,
    start: datetime,
    byday: tuple[tuple[Optional[int], int], ...],
    bymonthday: tuple[int, ...],
    bymonth: tuple[int, ...],
    wkst: int,
) -> list[date]:
    start_date = start.date()
    if frequency == "DAILY":
        return [start_date + timedelta(days=index * interval)]

    if frequency == "WEEKLY":
        anchor = start_date - timedelta(
            days=(start_date.weekday() - wkst) % 7
        )
        week_start = anchor + timedelta(weeks=index * interval)
        weekdays = [weekday for _ordinal, weekday in byday]
        if not weekdays:
            weekdays = [start.weekday()]
        return [
            week_start + timedelta(days=(weekday - wkst) % 7)
            for weekday in weekdays
        ]

    if frequency == "MONTHLY":
        month_index = (
            start.year * 12 + start.month - 1 + index * interval
        )
        year, month_zero = divmod(month_index, 12)
        month = month_zero + 1
        if bymonth and month not in bymonth:
            return []
        candidates: list[date] = []
        if bymonthday:
            total = _month_days(year, month)
            for value in bymonthday:
                day = value if value > 0 else total + value + 1
                if 1 <= day <= total:
                    candidates.append(date(year, month, day))
        elif byday:
            for ordinal, weekday in byday:
                if ordinal is not None:
                    day = _nth_weekday(year, month, weekday, ordinal)
                    if day is not None:
                        candidates.append(day)
                else:
                    for day_num in range(1, _month_days(year, month) + 1):
                        candidate = date(year, month, day_num)
                        if candidate.weekday() == weekday:
                            candidates.append(candidate)
        elif start.day <= _month_days(year, month):
            candidates.append(date(year, month, start.day))
        return candidates

    if frequency == "YEARLY":
        year = start.year + index * interval
        months = bymonth or (start.month,)
        candidates = []
        for month in months:
            if bymonthday:
                total = _month_days(year, month)
                for value in bymonthday:
                    day = value if value > 0 else total + value + 1
                    if 1 <= day <= total:
                        candidates.append(date(year, month, day))
            elif byday:
                for ordinal, weekday in byday:
                    if ordinal is not None:
                        day = _nth_weekday(year, month, weekday, ordinal)
                        if day is not None:
                            candidates.append(day)
                    else:
                        for day_num in range(
                            1, _month_days(year, month) + 1
                        ):
                            candidate = date(year, month, day_num)
                            if candidate.weekday() == weekday:
                                candidates.append(candidate)
            elif start.day <= _month_days(year, month):
                candidates.append(date(year, month, start.day))
        return candidates

    return []


def _expand_component(
    component: _Component,
    local_tz,
    window_start: datetime,
    window_end: datetime,
    overridden: set[datetime],
) -> list[tuple[datetime, datetime]]:
    rule = (
        _parse_rrule(component.rrule) if component.rrule else {}
    )
    duration = component.end - component.start
    occurrences: list[tuple[datetime, datetime]] = []

    def add_occurrence(occ_start: datetime) -> bool:
        if occ_start in component.exdates or occ_start in overridden:
            return False
        occ_end = occ_start + duration
        if occ_start < window_end and occ_end > window_start:
            occurrences.append((occ_start, occ_end))
        return True

    if not rule:
        add_occurrence(component.start)
    else:
        frequency = rule.get("FREQ", "")
        try:
            interval = max(1, int(rule.get("INTERVAL", "1")))
        except ValueError:
            interval = 1
        count_limit = None
        if "COUNT" in rule:
            try:
                count_limit = max(0, int(rule["COUNT"]))
            except ValueError:
                count_limit = None
        until = (
            _parse_until(rule["UNTIL"], component.start.tzinfo)
            if "UNTIL" in rule
            else None
        )
        byday = _parse_byday(rule.get("BYDAY"))
        bymonthday = _parse_int_list(rule.get("BYMONTHDAY"))
        bymonth = _parse_int_list(rule.get("BYMONTH"))
        bysetpos = _parse_int_list(rule.get("BYSETPOS"))
        wkst = _DAY_INDEX.get(rule.get("WKST", "MO"), 0)
        counted = 0
        seen: set[datetime] = set()

        for index in range(_MAX_PERIODS):
            candidates = _period_candidates(
                frequency,
                index,
                interval,
                component.start,
                byday,
                bymonthday,
                bymonth,
                wkst,
            )
            if not candidates:
                if frequency in ("MONTHLY", "YEARLY"):
                    month_index = (
                        component.start.year * 12
                        + component.start.month
                        - 1
                        + index * interval
                    )
                    year, _month_zero = divmod(month_index, 12)
                    period_date = date(year, 1, 1)
                else:
                    period_date = component.start.date() + timedelta(
                        days=index * interval
                    )
                if period_date > window_end.date() + timedelta(days=1):
                    break
                if until and period_date > until.date():
                    break
                continue

            candidates = sorted(
                {
                    candidate
                    for candidate in candidates
                    if candidate >= component.start.date()
                }
            )
            if bymonth:
                candidates = [
                    candidate
                    for candidate in candidates
                    if candidate.month in bymonth
                ]
            if bymonthday:
                candidates = [
                    candidate
                    for candidate in candidates
                    if candidate.day
                    in {
                        value
                        if value > 0
                        else _month_days(candidate.year, candidate.month)
                        + value
                        + 1
                        for value in bymonthday
                    }
                ]
            if frequency == "DAILY" and byday:
                weekdays = {weekday for _ordinal, weekday in byday}
                candidates = [
                    candidate
                    for candidate in candidates
                    if candidate.weekday() in weekdays
                ]
            if bysetpos:
                selected = []
                for position in bysetpos:
                    try:
                        selected.append(candidates[position - 1] if position > 0 else candidates[position])
                    except IndexError:
                        pass
                candidates = selected

            if not candidates:
                if min(
                    component.start.date() + timedelta(days=index * interval),
                    window_end.date(),
                ) > window_end.date() and index > 0:
                    break
                continue

            if candidates[0] > window_end.date() and index > 0:
                break
            if until and candidates[0] > until.date():
                break

            for candidate in candidates:
                occ_start = datetime.combine(
                    candidate, component.start.timetz()
                )
                if occ_start < component.start:
                    continue
                if until and occ_start > until:
                    break
                if occ_start in seen:
                    continue
                seen.add(occ_start)
                if count_limit is not None and counted >= count_limit:
                    return occurrences
                counted += 1
                add_occurrence(occ_start)
            if count_limit is not None and counted >= count_limit:
                break

    for extra in component.rdates:
        add_occurrence(extra)

    return occurrences


def _parse_components(
    text: str, local_tz
) -> list[_Component]:
    lines = _unfold_lines(text)
    components: list[_Component] = []
    current: Optional[dict[str, list[tuple[dict[str, str], str]]]] = None
    tz_cache: dict[str, object] = {}

    for line in lines:
        stripped = line.strip()
        if stripped == "BEGIN:VEVENT":
            current = {}
            continue
        if stripped == "END:VEVENT":
            if current is None:
                continue
            values = current

            def first(name: str) -> Optional[tuple[dict[str, str], str]]:
                items = values.get(name)
                return items[0] if items else None

            start_item = first("DTSTART")
            if start_item is None:
                current = None
                continue
            start = _parse_datetime(
                start_item[1], start_item[0], local_tz, tz_cache
            )
            if start is None:
                current = None
                continue

            end = None
            end_item = first("DTEND")
            if end_item is not None:
                end = _parse_datetime(
                    end_item[1], end_item[0], local_tz, tz_cache
                )
            if end is None:
                duration_item = first("DURATION")
                duration = (
                    _parse_duration(duration_item[1])
                    if duration_item is not None
                    else None
                )
                end = start + (duration or timedelta(hours=1))
            if end <= start:
                end = start + timedelta(hours=1)

            status = first("STATUS")
            if status is not None and status[1].strip().upper() == "CANCELLED":
                current = None
                continue

            summary_item = first("SUMMARY")
            summary = (
                _unescape(summary_item[1])
                if summary_item is not None
                else "EVENT"
            ) or "EVENT"
            uid_item = first("UID")
            uid = uid_item[1].strip() if uid_item is not None else ""
            rrule_item = first("RRULE")
            recurrence_item = first("RECURRENCE-ID")

            exdates: list[datetime] = []
            for params, value in values.get("EXDATE", []):
                exdates.extend(
                    _parse_datetime_list(value, params, local_tz, tz_cache)
                )
            rdates: list[datetime] = []
            for params, value in values.get("RDATE", []):
                rdates.extend(
                    _parse_datetime_list(value, params, local_tz, tz_cache)
                )

            components.append(
                _Component(
                    uid=uid,
                    summary=summary,
                    start=start,
                    end=end,
                    rrule=rrule_item[1] if rrule_item is not None else None,
                    exdates=tuple(exdates),
                    rdates=tuple(rdates),
                    recurrence_id=(
                        _parse_datetime(
                            recurrence_item[1],
                            recurrence_item[0],
                            local_tz,
                            tz_cache,
                        )
                        if recurrence_item is not None
                        else None
                    ),
                )
            )
            current = None
            continue

        if current is None:
            continue
        parsed = _parse_line(line)
        if parsed is None:
            continue
        name, params, value = parsed
        current.setdefault(name, []).append((params, value))

    return components


def parse_calendar_ics(
    text: str,
    local_tz,
    now: datetime,
    window_days: int = DEFAULT_WINDOW_DAYS,
    event_type: Optional[str] = None,
) -> tuple[Event, ...]:
    """Parse iCalendar text and return expanding events in the local window."""
    window_start = now - timedelta(days=1)
    window_end = now + timedelta(days=window_days)
    components = _parse_components(text, local_tz)

    overridden: dict[str, set[datetime]] = {}
    for component in components:
        if component.recurrence_id is None:
            continue
        key = component.uid or component.summary
        overridden.setdefault(key, set()).add(
            component.recurrence_id.astimezone(component.start.tzinfo)
        )

    events: dict[tuple[str, datetime, datetime], Event] = {}
    for component in components:
        key = component.uid or component.summary
        skip = overridden.get(key, set())
        occurrences = _expand_component(
            component, local_tz, window_start, window_end, skip
        )
        for occurrence_start, occurrence_end in occurrences:
            local_start = occurrence_start.astimezone(local_tz)
            local_end = occurrence_end.astimezone(local_tz)
            event = Event(
                name=component.summary,
                start=local_start,
                end=local_end,
                event_type=event_type,
            )
            events[event.key] = event

    return tuple(
        sorted(
            events.values(),
            key=lambda event: (event.start, event.end, event.name),
        )
    )


def fetch_calendar_events(
    url: str,
    local_tz,
    now: datetime,
    window_days: int = DEFAULT_WINDOW_DAYS,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    event_type: Optional[str] = None,
) -> tuple[Event, ...]:
    """Fetch a Google Calendar iCal feed and parse the visible events."""
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "oz64-clock/1.0"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()
    text = raw.decode("utf-8", errors="replace")
    if "BEGIN:VCALENDAR" not in text:
        raise ValueError("Calendar response is not an iCalendar document")
    return parse_calendar_ics(
        text,
        local_tz,
        now,
        window_days,
        event_type=event_type,
    )


def load_calendar_cache(path: str | Path) -> Optional[tuple[Event, ...]]:
    """Load the last successful calendar sync, or ``None`` if absent."""
    cache_path = Path(path)
    if not cache_path.exists():
        return None
    try:
        payload = json.loads(cache_path.read_text())
        items = payload["events"]
        events = []
        for item in items:
            start = datetime.fromisoformat(item["start"])
            end = datetime.fromisoformat(item["end"])
            if start.tzinfo is None or end.tzinfo is None:
                raise ValueError("cached event is missing a timezone")
            event_type = item.get("event_type")
            if not isinstance(event_type, str) or not event_type:
                raise ValueError("cached event is missing its calendar type")
            events.append(
                Event(
                    item["name"],
                    start,
                    end,
                    event_type=event_type,
                )
            )
        return tuple(events)
    except (OSError, ValueError, KeyError, TypeError) as error:
        LOG.warning("Could not load calendar cache: %s", error)
        return None


def save_calendar_cache(
    path: str | Path, events: Iterable[Event]
) -> None:
    """Atomically save the last successful calendar sync."""
    cache_path = Path(path)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "synced_at": datetime.now(timezone.utc).isoformat(),
        "events": [
            {
                "name": event.name,
                "start": event.start.isoformat(),
                "end": event.end.isoformat(),
                "event_type": event.event_type,
            }
            for event in events
        ],
    }
    temporary = cache_path.with_name(cache_path.name + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n")
    temporary.replace(cache_path)


class CalendarSync:
    """Refresh a Google Calendar iCal feed in a background thread."""

    def __init__(
        self,
        sources: Iterable[CalendarSetting],
        timezone,
        cache_path: str | Path,
        refresh_seconds: int = DEFAULT_REFRESH_MINUTES * 60,
        timeout: int = DEFAULT_TIMEOUT_SECONDS,
        initial_retry_seconds: int = DEFAULT_INITIAL_RETRY_SECONDS,
        max_initial_retry_seconds: int = DEFAULT_MAX_INITIAL_RETRY_SECONDS,
    ):
        self.sources = tuple(sources)
        self.timezone = timezone
        self.cache_path = Path(cache_path)
        self.refresh_seconds = max(60, refresh_seconds)
        self.timeout = timeout
        self.initial_retry_seconds = max(1, initial_retry_seconds)
        self.max_initial_retry_seconds = max(
            self.initial_retry_seconds, max_initial_retry_seconds
        )
        self.cached_events = load_calendar_cache(self.cache_path)
        self.events: tuple[Event, ...] = self.cached_events or ()
        self.last_synced_at: Optional[datetime] = None
        if self.cached_events is not None:
            try:
                self.last_synced_at = datetime.fromtimestamp(
                    self.cache_path.stat().st_mtime, _UTC
                )
            except OSError:
                self.last_synced_at = None
        self.last_error = ""
        self._pending: Optional[tuple[Event, ...]] = None
        self._lock = threading.Lock()
        self._refresh_lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def set_sources(self, sources: Iterable[CalendarSetting]) -> None:
        """Replace the calendar feeds used by the next refresh."""
        with self._lock:
            self.sources = tuple(sources)

    def request_refresh(self) -> None:
        """Wake the background thread so it refreshes before the interval."""
        self._wake.set()

    def refresh_once(self) -> Optional[tuple[Event, ...]]:
        with self._refresh_lock:
            with self._lock:
                sources = self.sources
            now = datetime.now(self.timezone)
            events: dict[tuple[str, datetime, datetime], Event] = {}
            try:
                for source in sources:
                    url = source.resolved_url()
                    if not url:
                        raise ValueError(
                            f"Calendar '{source.name}' has no resolved URL"
                        )
                    source_events = fetch_calendar_events(
                        url,
                        self.timezone,
                        now,
                        timeout=self.timeout,
                        event_type=source.event_type,
                    )
                    for event in source_events:
                        # A shared event can appear in multiple calendars.
                        # Keep the first configured source so its type wins.
                        events.setdefault(
                            (event.name, event.start, event.end), event
                        )
            except Exception as error:
                # Avoid logging the secret feed URL that may be embedded in
                # an HTTPError message.
                LOG.warning(
                    "Calendar sync failed (%s)", type(error).__name__
                )
                self.last_error = type(error).__name__
                return None

            merged = tuple(
                sorted(
                    events.values(),
                    key=lambda event: (event.start, event.end, event.name),
                )
            )
            save_calendar_cache(self.cache_path, merged)
            with self._lock:
                self.events = merged
                self._pending = merged
            self.last_synced_at = datetime.now(_UTC)
            self.last_error = ""
            LOG.info("Calendar sync loaded %d events", len(merged))
            return merged

    def take_update(self) -> Optional[tuple[Event, ...]]:
        with self._lock:
            update = self._pending
            self._pending = None
            return update

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="calendar-sync", daemon=True
        )
        self._thread.start()

    def _wait(self, seconds: float) -> None:
        """Sleep until the timeout or a web request asks for a refresh."""
        if self._stop.is_set():
            return
        self._wake.wait(timeout=seconds)
        self._wake.clear()

    def _run(self) -> None:
        # The first sync after boot is the most important one.  If the
        # network is not ready yet, retry with a short backoff instead of
        # waiting the full refresh interval before trying again.
        initial_sync = True
        retry_seconds = self.initial_retry_seconds
        while not self._stop.is_set():
            if self.refresh_once() is not None:
                initial_sync = False
                retry_seconds = self.initial_retry_seconds
                self._wait(self.refresh_seconds)
                continue

            if initial_sync:
                self._wait(retry_seconds)
                retry_seconds = min(
                    retry_seconds * 2, self.max_initial_retry_seconds
                )
            else:
                self._wait(self.refresh_seconds)

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2)
        self._thread = None
