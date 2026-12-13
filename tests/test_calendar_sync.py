import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from src.calendar_sync import (
    CalendarSync,
    load_calendar_cache,
    parse_calendar_ics,
    save_calendar_cache,
)
from src.events import Event
from src.settings import CalendarSetting

NY = ZoneInfo("America/New_York")
NOW = datetime(2026, 11, 21, 8, 0, tzinfo=NY)


def ics(*events: str) -> str:
    return "\r\n".join(
        ["BEGIN:VCALENDAR", "VERSION:2.0", *events, "END:VCALENDAR", ""]
    )


def vevent(*lines: str) -> str:
    return "\r\n".join(["BEGIN:VEVENT", *lines, "END:VEVENT"])


class CalendarParserTests(unittest.TestCase):
    def test_parses_a_timed_event(self):
        text = ics(
            vevent(
                "UID:class-1",
                "SUMMARY:Class",
                "DTSTART;TZID=America/New_York:20261121T101000",
                "DTEND;TZID=America/New_York:20261121T110000",
            )
        )
        events = parse_calendar_ics(
            text, NY, NOW, event_type="CLASS"
        )

        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].name, "Class")
        self.assertEqual(events[0].event_type, "CLASS")
        self.assertEqual(events[0].start, datetime(2026, 11, 21, 10, 10, tzinfo=NY))
        self.assertEqual(events[0].end, datetime(2026, 11, 21, 11, 0, tzinfo=NY))

    def test_utc_event_is_converted_to_local_time(self):
        text = ics(
            vevent(
                "UID:utc-1",
                "SUMMARY:Standup",
                "DTSTART:20261121T150000Z",
                "DTEND:20261121T160000Z",
            )
        )
        events = parse_calendar_ics(text, NY, NOW)

        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].start, datetime(2026, 11, 21, 10, 0, tzinfo=NY))
        self.assertEqual(events[0].end, datetime(2026, 11, 21, 11, 0, tzinfo=NY))

    def test_all_day_events_are_ignored(self):
        text = ics(
            vevent(
                "UID:all-day",
                "SUMMARY:Holiday",
                "DTSTART;VALUE=DATE:20261121",
                "DTEND;VALUE=DATE:20261122",
            )
        )
        self.assertEqual(parse_calendar_ics(text, NY, NOW), ())

    def test_weekly_recurrence_expands_into_the_window(self):
        text = ics(
            vevent(
                "UID:weekly",
                "SUMMARY:Class",
                "DTSTART;TZID=America/New_York:20261116T091000",
                "DTEND;TZID=America/New_York:20261116T100000",
                "RRULE:FREQ=WEEKLY;BYDAY=MO,WE;COUNT=12",
            )
        )
        events = parse_calendar_ics(text, NY, NOW)

        self.assertEqual(
            [event.start for event in events],
            [
                datetime(2026, 11, 23, 9, 10, tzinfo=NY),
                datetime(2026, 11, 25, 9, 10, tzinfo=NY),
            ],
        )

    def test_daily_byday_filters_the_generated_days(self):
        text = ics(
            vevent(
                "UID:daily",
                "SUMMARY:Workout",
                "DTSTART;TZID=America/New_York:20261116T070000",
                "DTEND;TZID=America/New_York:20261116T080000",
                "RRULE:FREQ=DAILY;BYDAY=MO,WE;COUNT=12",
            )
        )
        events = parse_calendar_ics(text, NY, NOW)
        self.assertEqual(
            [event.start for event in events],
            [
                datetime(2026, 11, 23, 7, 0, tzinfo=NY),
                datetime(2026, 11, 25, 7, 0, tzinfo=NY),
            ],
        )

    def test_monthly_bymonthday_expands(self):
        text = ics(
            vevent(
                "UID:monthly",
                "SUMMARY:Meeting",
                "DTSTART;TZID=America/New_York:20261021T120000",
                "DTEND;TZID=America/New_York:20261021T130000",
                "RRULE:FREQ=MONTHLY;BYMONTHDAY=21;COUNT=3",
            )
        )
        events = parse_calendar_ics(
            text, NY, datetime(2026, 11, 21, 8, 0, tzinfo=NY)
        )
        self.assertEqual(
            [event.start for event in events],
            [datetime(2026, 11, 21, 12, 0, tzinfo=NY)],
        )

    def test_folded_summary_is_rejoined(self):
        text = ics(
            vevent(
                "UID:folded",
                "SUMMARY:Long event",
                " name",
                "DTSTART;TZID=America/New_York:20261121T101000",
                "DTEND;TZID=America/New_York:20261121T110000",
            )
        )
        events = parse_calendar_ics(text, NY, NOW)
        self.assertEqual(events[0].name, "Long eventname")

    def test_exdate_removes_an_occurrence(self):
        text = ics(
            vevent(
                "UID:weekly",
                "SUMMARY:Class",
                "DTSTART;TZID=America/New_York:20261116T091000",
                "DTEND;TZID=America/New_York:20261116T100000",
                "RRULE:FREQ=WEEKLY;BYDAY=MO,WE;COUNT=12",
                "EXDATE;TZID=America/New_York:20261123T091000",
            )
        )
        events = parse_calendar_ics(text, NY, NOW)
        self.assertEqual(
            [event.start for event in events],
            [datetime(2026, 11, 25, 9, 10, tzinfo=NY)],
        )

    def test_recurrence_id_override_replaces_the_original_slot(self):
        text = ics(
            vevent(
                "UID:weekly",
                "SUMMARY:Class",
                "DTSTART;TZID=America/New_York:20261102T090000",
                "DTEND;TZID=America/New_York:20261102T100000",
                "RRULE:FREQ=WEEKLY;BYDAY=MO;COUNT=4",
            ),
            vevent(
                "UID:weekly",
                "RECURRENCE-ID;TZID=America/New_York:20261109T090000",
                "SUMMARY:Class moved",
                "DTSTART;TZID=America/New_York:20261110T140000",
                "DTEND;TZID=America/New_York:20261110T150000",
            ),
        )
        events = parse_calendar_ics(
            text, NY, datetime(2026, 11, 9, 8, 0, tzinfo=NY)
        )

        self.assertEqual(
            [event.start for event in events],
            [datetime(2026, 11, 10, 14, 0, tzinfo=NY)],
        )
        self.assertEqual(events[0].name, "Class moved")

    def test_rdate_adds_an_extra_occurrence(self):
        text = ics(
            vevent(
                "UID:weekly",
                "SUMMARY:Class",
                "DTSTART;TZID=America/New_York:20261116T091000",
                "DTEND;TZID=America/New_York:20261116T100000",
                "RRULE:FREQ=WEEKLY;BYDAY=MO;COUNT=2",
                "RDATE;TZID=America/New_York:20261124T140000",
            )
        )
        events = parse_calendar_ics(text, NY, NOW)
        self.assertIn(
            datetime(2026, 11, 24, 14, 0, tzinfo=NY),
            [event.start for event in events],
        )


class CalendarCacheTests(unittest.TestCase):
    def test_cache_round_trip(self):
        events = (
            Event(
                "Algorithms",
                datetime(2026, 11, 21, 10, 0, tzinfo=NY),
                datetime(2026, 11, 21, 11, 0, tzinfo=NY),
                event_type="CLASS",
            ),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "calendar.json"
            save_calendar_cache(path, events)
            loaded = load_calendar_cache(path)
        self.assertEqual(loaded, events)

    def test_missing_cache_returns_none(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertIsNone(
                load_calendar_cache(Path(directory) / "missing.json")
            )

    def test_existing_cache_populates_last_synced_at(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "calendar.json"
            save_calendar_cache(path, ())
            sync = CalendarSync((), NY, path)
            self.assertIsNotNone(sync.last_synced_at)
            self.assertEqual(sync.last_error, "")

    def test_sync_merges_multiple_calendar_sources(self):
        class_events = (
            Event(
                "Algorithms",
                datetime(2026, 11, 21, 10, 0, tzinfo=NY),
                datetime(2026, 11, 21, 11, 0, tzinfo=NY),
                event_type="CLASS",
            ),
        )
        work_events = (
            Event(
                "Shift",
                datetime(2026, 11, 21, 15, 0, tzinfo=NY),
                datetime(2026, 11, 21, 18, 0, tzinfo=NY),
                event_type="WORK",
            ),
        )
        sources = (
            CalendarSetting(
                name="Class",
                url="https://example.com/class.ics",
            ),
            CalendarSetting(
                name="Work",
                url="https://example.com/work.ics",
            ),
        )
        with tempfile.TemporaryDirectory() as directory:
            sync = CalendarSync(
                sources,
                NY,
                Path(directory) / "calendar.json",
            )
            with mock.patch(
                "src.calendar_sync.fetch_calendar_events",
                side_effect=[class_events, work_events],
            ) as fetch:
                events = sync.refresh_once()
        self.assertEqual(
            fetch.call_args_list[0].kwargs["event_type"], "class"
        )
        self.assertEqual(
            fetch.call_args_list[1].kwargs["event_type"], "work"
        )
        self.assertEqual(
            [(event.name, event.event_type) for event in events],
            [("Algorithms", "CLASS"), ("Shift", "WORK")],
        )

    def test_duplicate_events_keep_the_first_calendars_type(self):
        class_event = Event(
            "Algorithms",
            datetime(2026, 11, 21, 10, 0, tzinfo=NY),
            datetime(2026, 11, 21, 11, 0, tzinfo=NY),
            event_type="class",
        )
        appointment_copy = Event(
            "Algorithms",
            datetime(2026, 11, 21, 10, 0, tzinfo=NY),
            datetime(2026, 11, 21, 11, 0, tzinfo=NY),
            event_type="appointment",
        )
        sources = (
            CalendarSetting(
                name="Class", url="https://example.com/class.ics"
            ),
            CalendarSetting(
                name="Appointment",
                url="https://example.com/appointment.ics",
            ),
        )
        with tempfile.TemporaryDirectory() as directory:
            sync = CalendarSync(
                sources,
                NY,
                Path(directory) / "calendar.json",
            )
            with mock.patch(
                "src.calendar_sync.fetch_calendar_events",
                side_effect=[(class_event,), (appointment_copy,)],
            ):
                events = sync.refresh_once()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, "class")

    def test_sync_publishes_an_update(self):
        events = (
            Event(
                "Algorithms",
                datetime(2026, 11, 21, 10, 0, tzinfo=NY),
                datetime(2026, 11, 21, 11, 0, tzinfo=NY),
                event_type="CLASS",
            ),
        )
        with tempfile.TemporaryDirectory() as directory:
            sync = CalendarSync(
                (
                    CalendarSetting(
                        name="Class",
                        url="https://example.com/private.ics",
                    ),
                ),
                NY,
                Path(directory) / "calendar.json",
            )
            with mock.patch(
                "src.calendar_sync.fetch_calendar_events",
                return_value=events,
            ):
                self.assertEqual(sync.refresh_once(), events)
            self.assertEqual(sync.take_update(), events)
            self.assertIsNone(sync.take_update())

    def test_startup_sync_retries_until_it_succeeds(self):
        events = (
            Event(
                "Algorithms",
                datetime(2026, 11, 21, 10, 0, tzinfo=NY),
                datetime(2026, 11, 21, 11, 0, tzinfo=NY),
                event_type="CLASS",
            ),
        )
        with tempfile.TemporaryDirectory() as directory:
            sync = CalendarSync(
                (CalendarSetting("Class", url="https://example.com/private.ics"),),
                NY,
                Path(directory) / "calendar.json",
                refresh_seconds=900,
                initial_retry_seconds=10,
                max_initial_retry_seconds=60,
            )
            sync.refresh_once = mock.Mock(
                side_effect=[None, None, events]
            )
            waits = []

            def fake_wait(seconds):
                waits.append(seconds)
                if len(waits) >= 3:
                    sync.stop()
                return True

            with mock.patch.object(sync, "_wait", side_effect=fake_wait):
                sync._run()

        self.assertEqual(waits, [10, 20, 900])


if __name__ == "__main__":
    unittest.main()
