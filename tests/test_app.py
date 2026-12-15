import struct
import tempfile
import unittest
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from unittest import mock

from src.alarm import AlarmController, AlarmState
from src.app import (
    ALARM_BACKGROUND,
    ALARM_BAND,
    ALARM_COLOR,
    AppMode,
    BACKGROUND,
    BUTTON_BLUE,
    BUTTON_GREEN,
    BUTTON_RED,
    DATE_ALARMS_OFF_Y,
    DATE_COLOR,
    DATE_MARGIN,
    DATE_Y,
    DIGIT_HEIGHT,
    DIGIT_WIDTH,
    SCHEDULE_ACCENT,
    SCHEDULE_ALARM_ON,
    SCHEDULE_BACKGROUND,
    SCHEDULE_NAME_GAP,
    SCHEDULE_ROW_HEIGHT,
    SCHEDULE_ROW_WIDTH,
    SCHEDULE_TIME_X,
    SECONDS_DIGIT_HEIGHT,
    SECONDS_DIGIT_WIDTH,
    SECONDS_Y,
    SUMMARY_BACKGROUND,
    TIME_ALARMS_OFF_Y,
    TIME_COLOR,
    TIME_Y,
    ClockApp,
)
from src.buttons import Button, ButtonError
from src.clock import FixedClock
from src.event_filter import auto_alarm_keys, event_alarm_is_enabled
from src.events import Event
from src.font import text_width, truncate_text
from src.scheduler import ScheduledAlarm
from src.settings import (
    BacklightSettings,
    CalendarSetting,
    DefaultAlarmSetting,
    Settings,
    load_settings,
    save_settings,
)

EST = timezone(timedelta(hours=-5), "EST")
NOW = datetime(2026, 11, 13, 14, 5, 9, tzinfo=EST)

CALENDARS = (
    CalendarSetting("Class", minutes_before=45, sound="chime"),
    CalendarSetting("Lunch", minutes_before=10, auto_alarm=False),
    CalendarSetting("Study", minutes_before=15, auto_alarm=False),
    CalendarSetting("Practice", minutes_before=30, sound="rise"),
    CalendarSetting("Dinner", minutes_before=10, auto_alarm=False),
)


def sample_events(now=NOW):
    events = []
    for day_offset in (0, 1):
        day = now.date() + timedelta(days=day_offset)
        for name, kind, start_text, end_text in (
            ("CLASS", "class", "10:10", "11:00"),
            ("LUNCH", "lunch", "11:15", "12:00"),
            ("CLASS", "class", "13:25", "14:15"),
            ("STUDY", "study", "14:30", "16:00"),
            ("PRACTICE", "practice", "16:15", "18:15"),
            ("DINNER", "dinner", "18:30", "19:30"),
        ):
            start_hour, start_minute = map(int, start_text.split(":"))
            end_hour, end_minute = map(int, end_text.split(":"))
            events.append(
                Event(
                    name,
                    datetime.combine(
                        day,
                        time(start_hour, start_minute),
                        tzinfo=now.tzinfo,
                    ),
                    datetime.combine(
                        day,
                        time(end_hour, end_minute),
                        tzinfo=now.tzinfo,
                    ),
                    event_type=kind,
                )
            )
    return tuple(events)


def count_color(app: ClockApp, color: int) -> int:
    needle = struct.pack("<H", color)
    pixels = app.canvas.pixels
    return sum(
        1 for offset in range(0, len(pixels), 2) if pixels[offset : offset + 2] == needle
    )


def color_rows(app: ClockApp, color: int) -> list[int]:
    needle = struct.pack("<H", color)
    pixels = app.canvas.pixels
    return [
        offset // 2 // app.canvas.width
        for offset in range(0, len(pixels), 2)
        if pixels[offset : offset + 2] == needle
    ]


def box_has_color(
    app: ClockApp, color: int, x: int, y: int, width: int, height: int
) -> bool:
    for yy in range(y, y + height):
        for xx in range(x, x + width):
            if app.canvas.get_pixel(xx, yy) == color:
                return True
    return False


class ClockAppTests(unittest.TestCase):
    def make_app(self, settings=None, moment=None, events=None) -> ClockApp:
        if moment is None:
            moment = NOW
        return ClockApp(
            framebuffer=None,
            settings=settings or Settings(timezone="EST"),
            clock=FixedClock(moment),
            events=events,
        )

    def test_renders_time_and_date(self):
        app = self.make_app()
        app.render()
        self.assertGreater(count_color(app, TIME_COLOR), 1000)
        self.assertGreater(count_color(app, BACKGROUND), 1000)
        self.assertEqual(app.canvas.width, 480)
        self.assertEqual(app.canvas.height, 320)

    def test_seconds_are_part_of_the_clock(self):
        first = self.make_app(moment=datetime(2026, 11, 13, 14, 5, 9, tzinfo=EST))
        second = self.make_app(moment=datetime(2026, 11, 13, 14, 5, 10, tzinfo=EST))
        first.render()
        second.render()
        self.assertNotEqual(bytes(first.canvas.pixels), bytes(second.canvas.pixels))

    def test_seconds_are_a_superscript_after_the_minutes(self):
        app = self.make_app()
        positions, _colon_x, seconds = app._time_positions()
        self.assertEqual(len(positions), 4)
        self.assertEqual(len(seconds), 2)
        self.assertGreater(seconds[0], positions[3] + DIGIT_WIDTH)
        self.assertLess(SECONDS_Y, TIME_Y + 8)
        self.assertEqual(SECONDS_DIGIT_HEIGHT, DIGIT_HEIGHT // 4)
        self.assertEqual(
            seconds[1] + SECONDS_DIGIT_WIDTH,
            app.canvas.width - positions[0],
        )

    def test_no_seconds_progress_bar(self):
        app = self.make_app()
        app.render()
        row = TIME_Y + DIGIT_HEIGHT + 2
        for x in range(20, app.canvas.width - 20, 10):
            self.assertEqual(app.canvas.get_pixel(x, row), BACKGROUND)

    def test_date_is_rendered_as_words(self):
        app = self.make_app()
        app.render()
        self.assertEqual(app._date_signature, "Friday, November 13, 2026")

    def test_main_screen_only_shows_date_time_and_scheduled_alarms(self):
        app = self.make_app()
        app.render()
        self.assertNotIn("events_label", app._text_cache)
        self.assertNotIn("event_name_0", app._text_cache)
        self.assertNotIn("schedule_hint_label", app._text_cache)
        self.assertIn("alarms_label", app._text_cache)
        self.assertIn("alarms_empty", app._text_cache)
        texts = [value[0] for value in app._text_cache.values()]
        self.assertNotIn("MANUAL SCHEDULE", texts)
        self.assertNotIn("BLUE", texts)
        self.assertNotIn("PRESS TO OPEN", texts)

    def test_main_screen_shows_only_the_next_event_alarm(self):
        app = self.make_app(
            Settings(timezone="EST", calendars=CALENDARS),
            events=sample_events(),
        )
        app.handle_button(Button.SCHEDULE, NOW)
        app.handle_button(Button.SNOOZE, NOW)
        app.handle_button(Button.SNOOZE, NOW)
        app.handle_button(Button.TOGGLE, NOW)
        app.handle_button(Button.SCHEDULE, NOW)
        app.render(NOW)

        self.assertEqual(
            app._text_cache["next_alarm_headline"][0], "14:15  STUDY"
        )
        self.assertEqual(
            app._text_cache["next_alarm_detail"][0], "FRI 14:30-16:00"
        )
        self.assertEqual(
            app._text_cache["next_alarm_headline"][2], SCHEDULE_ALARM_ON
        )
        self.assertNotIn("alarms_row_0_time", app._text_cache)

    def test_main_screen_shows_the_automatic_event_alarm(self):
        settings = Settings(
            timezone="EST",
            calendars=(
                CalendarSetting("Class", minutes_before=45),
            ),
        )
        app = self.make_app(settings, events=sample_events())
        app.render(NOW)

        self.assertEqual(
            app._text_cache["next_alarm_headline"][0], "09:25  CLASS"
        )
        self.assertEqual(
            app._text_cache["next_alarm_detail"][0], "SAT 10:10-11:00"
        )

    def test_next_alarm_uses_larger_text(self):
        settings = Settings(
            timezone="EST",
            calendars=(CalendarSetting("Class", minutes_before=45),),
        )
        app = self.make_app(settings, events=sample_events())
        app.render(NOW)

        self.assertEqual(app._text_cache["alarms_label"][1], 2)
        self.assertEqual(app._text_cache["next_alarm_headline"][1], 4)
        self.assertEqual(app._text_cache["next_alarm_detail"][1], 3)

    def test_long_next_alarm_name_is_cut_with_a_period(self):
        long_name = "COMPUTER ARCHITECTURE AND DESIGN"
        event = Event(
            long_name,
            datetime.combine(
                NOW.date() + timedelta(days=1),
                time(9, 0),
                tzinfo=EST,
            ),
            datetime.combine(
                NOW.date() + timedelta(days=1),
                time(10, 0),
                tzinfo=EST,
            ),
            event_type="class",
        )
        settings = Settings(
            timezone="EST",
            calendars=(CalendarSetting("Class", minutes_before=45),),
        )
        app = self.make_app(settings, events=(event,))
        app.render(NOW)

        self.assertEqual(app._text_cache["next_alarm_time"][0], "08:15")
        self.assertEqual(app._text_cache["next_alarm_time"][3], "left")
        self.assertNotIn("next_alarm_headline", app._text_cache)
        display_name = app._text_cache["next_alarm_name"][0]
        self.assertTrue(display_name.endswith("."))
        self.assertNotEqual(display_name, long_name)

    def test_no_alarm_shows_the_empty_state(self):
        app = self.make_app(Settings(timezone="EST"))
        app.render(NOW)

        self.assertIn("alarms_empty", app._text_cache)
        self.assertNotIn("next_alarm_headline", app._text_cache)

    def test_long_date_fits_within_the_screen_margins(self):
        app = self.make_app(
            moment=datetime(2026, 9, 30, 14, 5, 9, tzinfo=EST)
        )
        app.render()
        needle = struct.pack("<H", DATE_COLOR)
        columns = [
            offset // 2 % app.canvas.width
            for offset in range(0, len(app.canvas.pixels), 2)
            if app.canvas.pixels[offset : offset + 2] == needle
        ]
        self.assertGreaterEqual(min(columns), DATE_MARGIN)
        self.assertLessEqual(max(columns), app.canvas.width - DATE_MARGIN)

    def test_off_segments_are_black(self):
        app = self.make_app(moment=datetime(2026, 11, 13, 11, 11, 11, tzinfo=EST))
        app.render()
        first_digit_x = app._time_positions()[0][0]
        # In a seven-segment "1" the upper-left segment is unlit.
        self.assertEqual(app.canvas.get_pixel(first_digit_x + 2, TIME_Y + 30), BACKGROUND)
        self.assertEqual(
            app.canvas.get_pixel(first_digit_x + DIGIT_WIDTH - 2, TIME_Y + 30),
            TIME_COLOR,
        )

    def test_next_event_alarm_is_drawn_in_green(self):
        settings = Settings(
            timezone="EST",
            calendars=(CalendarSetting("Class", minutes_before=45),),
        )
        app = self.make_app(settings, events=sample_events())
        app.render()
        self.assertGreater(count_color(app, SCHEDULE_ALARM_ON), 0)

    def test_no_alarm_has_no_alarm_colour(self):
        app = self.make_app()
        app.render()
        self.assertEqual(count_color(app, ALARM_COLOR), 0)
        self.assertEqual(count_color(app, SCHEDULE_ALARM_ON), 0)

    def test_suppressed_automatic_event_is_not_shown(self):
        event = Event(
            "CLASS",
            NOW + timedelta(hours=1),
            NOW + timedelta(hours=2),
            alarm_enabled=False,
            event_type="class",
        )
        settings = Settings(
            timezone="EST",
            calendars=(CalendarSetting("Class", minutes_before=45),),
        )
        app = ClockApp(
            settings=settings,
            clock=FixedClock(NOW),
            events=(event,),
        )
        app.render()
        self.assertIn("alarms_empty", app._text_cache)
        self.assertNotIn("next_alarm_headline", app._text_cache)

    def test_date_change_does_not_leave_stale_pixels(self):
        app = self.make_app(moment=datetime(2026, 11, 13, 23, 59, 50, tzinfo=EST))
        app.render()
        app.clock = FixedClock(datetime(2026, 11, 14, 0, 0, 10, tzinfo=EST))
        app.render()
        self.assertGreater(count_color(app, TIME_COLOR), 0)

    def test_present_without_framebuffer_clears_dirty_regions(self):
        app = self.make_app()
        app.render()
        self.assertGreater(len(app.canvas.dirty_regions()), 0)
        app.present()
        self.assertEqual(app.canvas.dirty_regions(), [])


class ManualScheduleTests(unittest.TestCase):
    def make_schedule_app(
        self, events=None, moment=None, calendars=CALENDARS
    ) -> ClockApp:
        if moment is None:
            moment = NOW
        if events is None:
            events = sample_events(moment)
        settings = Settings(
            timezone="EST",
            calendars=calendars,
        )
        return ClockApp(
            settings=settings,
            clock=FixedClock(moment),
            events=events,
        )

    def test_blue_opens_schedule_mode_with_the_next_event_selected(self):
        app = self.make_schedule_app()
        app.handle_button(Button.SCHEDULE, NOW)

        self.assertEqual(app.mode, AppMode.SCHEDULE)
        self.assertEqual(app._background, SCHEDULE_BACKGROUND)
        self.assertEqual(app.schedule_index, 0)
        self.assertEqual(
            [event.name for event in app._schedule_events],
            [
                "CLASS",
                "STUDY",
                "PRACTICE",
                "DINNER",
                "CLASS",
            ],
        )

        app.render(NOW)
        self.assertIn("schedule_title", app._text_cache)
        self.assertIn("schedule_position", app._text_cache)
        self.assertTrue(
            box_has_color(
                app,
                SCHEDULE_ACCENT,
                10,
                app._schedule_row_y(0),
                460,
                SCHEDULE_ROW_HEIGHT,
            )
        )

    def test_schedule_window_excludes_past_and_beyond_24_hours(self):
        events = (
            Event(
                "PAST",
                NOW - timedelta(hours=3),
                NOW - timedelta(hours=2),
                event_type="class",
            ),
            Event(
                "NEXT",
                NOW + timedelta(hours=1),
                NOW + timedelta(hours=2),
                event_type="class",
            ),
            Event(
                "BEYOND",
                NOW + timedelta(hours=30),
                NOW + timedelta(hours=31),
                event_type="class",
            ),
        )
        app = self.make_schedule_app(events=events)
        app.handle_button(Button.SCHEDULE, NOW)
        self.assertEqual(
            [event.name for event in app._schedule_events], ["NEXT"]
        )

    def test_red_cycles_through_events_and_wraps(self):
        app = self.make_schedule_app()
        app.handle_button(Button.SCHEDULE, NOW)

        row_count = 1 + len(app._schedule_events)
        app.handle_button(Button.SNOOZE, NOW)
        self.assertEqual(app.schedule_index, 1)

        for _ in range(row_count - 1):
            app.handle_button(Button.SNOOZE, NOW)
        self.assertEqual(app.schedule_index, 0)

    def test_green_toggles_the_selected_event_alarm(self):
        app = self.make_schedule_app()
        app.handle_button(Button.SCHEDULE, NOW)
        app.handle_button(Button.SNOOZE, NOW)
        selected = app._schedule_events[0]
        self.assertFalse(selected.alarm_enabled)

        app.handle_button(Button.TOGGLE, NOW)
        self.assertTrue(app._schedule_events[0].alarm_enabled)
        stored = next(
            event for event in app.events if event.key == selected.key
        )
        self.assertTrue(stored.alarm_enabled)

        app.handle_button(Button.TOGGLE, NOW)
        self.assertFalse(app._schedule_events[0].alarm_enabled)

    def test_schedule_screen_colours_alarm_on_events(self):
        app = self.make_schedule_app()
        app.handle_button(Button.SCHEDULE, NOW)
        app.handle_button(Button.SNOOZE, NOW)
        app.handle_button(Button.TOGGLE, NOW)
        app.render(NOW)
        self.assertGreater(count_color(app, SCHEDULE_ALARM_ON), 0)

    def test_schedule_footer_uses_the_button_colours(self):
        app = self.make_schedule_app()
        app.handle_button(Button.SCHEDULE, NOW)
        app.render(NOW)

        self.assertEqual(
            app._text_cache["schedule_footer_0"][2], BUTTON_RED
        )
        self.assertEqual(
            app._text_cache["schedule_footer_1"][2], BUTTON_GREEN
        )
        self.assertEqual(
            app._text_cache["schedule_footer_2"][2], BUTTON_BLUE
        )

    def test_selected_row_uses_an_arrow_instead_of_a_full_highlight(self):
        app = self.make_schedule_app()
        app.handle_button(Button.SCHEDULE, NOW)
        app.render(NOW)

        y = app._schedule_row_y(0)
        self.assertTrue(
            box_has_color(
                app,
                SCHEDULE_ACCENT,
                10,
                y,
                460,
                SCHEDULE_ROW_HEIGHT,
            )
        )
        self.assertEqual(
            app.canvas.get_pixel(20, y + 2), SCHEDULE_BACKGROUND
        )

    def test_schedule_screen_marks_automatic_events_green(self):
        app = self.make_schedule_app()
        app.handle_button(Button.SCHEDULE, NOW)
        app.render(NOW)
        self.assertGreater(count_color(app, SCHEDULE_ALARM_ON), 0)

    def test_manual_toggle_can_suppress_an_automatic_event(self):
        app = self.make_schedule_app()
        app.handle_button(Button.SCHEDULE, NOW)
        automatic = auto_alarm_keys(app.events, app.settings)
        while True:
            index = app.schedule_index
            if index > 0:
                event = app._schedule_events[index - 1]
                if event.key in automatic:
                    break
            app.handle_button(Button.SNOOZE, NOW)
        self.assertEqual(
            app._schedule_events[app.schedule_index - 1].name, "CLASS"
        )
        self.assertTrue(
            event_alarm_is_enabled(
                app._schedule_events[app.schedule_index - 1],
                automatic,
            )
        )

        app.handle_button(Button.TOGGLE, NOW)
        self.assertFalse(
            app._schedule_events[app.schedule_index - 1].alarm_enabled
        )
        app.handle_button(Button.SCHEDULE, NOW)
        app.render(NOW)

        self.assertIn("alarms_empty", app._text_cache)
        self.assertNotIn("next_alarm_headline", app._text_cache)

    def test_blue_exits_schedule_mode(self):
        app = self.make_schedule_app()
        app.handle_button(Button.SCHEDULE, NOW)
        app.handle_button(Button.SCHEDULE, NOW)
        self.assertEqual(app.mode, AppMode.NORMAL)

    def test_schedule_mode_times_out_after_15_seconds(self):
        app = self.make_schedule_app()
        app.handle_button(Button.SCHEDULE, NOW)

        app.render(NOW + timedelta(seconds=14))
        self.assertEqual(app.mode, AppMode.SCHEDULE)

        app.render(NOW + timedelta(seconds=16))
        self.assertEqual(app.mode, AppMode.NORMAL)

    def test_blue_reopens_schedule_after_it_times_out(self):
        app = self.make_schedule_app()
        app.handle_button(Button.SCHEDULE, NOW)
        app.render(NOW + timedelta(seconds=16))
        self.assertEqual(app.mode, AppMode.NORMAL)

        app.handle_button(Button.SCHEDULE, NOW + timedelta(seconds=17))
        self.assertEqual(app.mode, AppMode.SCHEDULE)

    def test_blue_opens_schedule_from_summary_and_message_screens(self):
        app = self.make_schedule_app()
        app._show_summary(NOW)
        app.handle_button(Button.SCHEDULE, NOW + timedelta(seconds=1))
        self.assertEqual(app.mode, AppMode.SCHEDULE)

        app._show_message("TEST MESSAGE", NOW, 10)
        app.handle_button(Button.SCHEDULE, NOW + timedelta(seconds=1))
        self.assertEqual(app.mode, AppMode.SCHEDULE)

    def test_preview_summary_still_gets_a_timeout(self):
        app = self.make_schedule_app()
        app.preview_summary(NOW)
        self.assertIsNotNone(app.mode_until)

        app.render(NOW + timedelta(seconds=11))
        self.assertEqual(app.mode, AppMode.NORMAL)

    def test_schedule_button_resets_the_inactivity_timer(self):
        app = self.make_schedule_app()
        app.handle_button(Button.SCHEDULE, NOW)
        app.handle_button(Button.SNOOZE, NOW + timedelta(seconds=10))

        app.render(NOW + timedelta(seconds=20))
        self.assertEqual(app.mode, AppMode.SCHEDULE)

        app.render(NOW + timedelta(seconds=26))
        self.assertEqual(app.mode, AppMode.NORMAL)

    def test_long_event_name_is_cut_below_fixed_time(self):
        long_name = "SECURED WEB AND DATA SYSTEM DEVELOPMENT"
        event = Event(
            long_name,
            datetime.combine(
                NOW.date(), time(16, 30), tzinfo=EST
            ),
            datetime.combine(
                NOW.date(), time(17, 30), tzinfo=EST
            ),
            event_type="class",
        )
        app = self.make_schedule_app(events=(event,))
        app.handle_button(Button.SCHEDULE, NOW)
        app.render(NOW)

        time_text = f"{event.start:%a %H:%M}-{event.end:%H:%M}"
        name_x = (
            SCHEDULE_TIME_X
            + text_width(time_text, 2)
            + SCHEDULE_NAME_GAP
        )
        name_width = SCHEDULE_ROW_WIDTH - (name_x - 10) - 12
        expected_name = truncate_text(long_name.upper(), name_width, 2)
        signature = app._schedule_row_signatures[1]
        self.assertEqual(signature[4], time_text)
        self.assertEqual(signature[5], expected_name)
        self.assertTrue(expected_name.endswith("."))
        self.assertNotEqual(expected_name, long_name.upper())

    def test_schedule_always_lists_the_default_alarm(self):
        app = self.make_schedule_app(events=())
        app.handle_button(Button.SCHEDULE, NOW)
        app.render(NOW)

        self.assertEqual(app._schedule_events, ())
        self.assertEqual(
            app._text_cache["schedule_position"][0], "ALARM 1 OF 1"
        )
        self.assertNotIn("schedule_empty_title", app._text_cache)

        app.handle_button(Button.TOGGLE, NOW)
        app.render(NOW)
        self.assertGreater(count_color(app, SCHEDULE_ALARM_ON), 0)

        app.handle_button(Button.SNOOZE, NOW)
        self.assertEqual(app.mode, AppMode.SCHEDULE)

        app.handle_button(Button.SCHEDULE, NOW)
        self.assertEqual(app.mode, AppMode.NORMAL)

    def test_blue_opens_schedule_mode_without_event_rules(self):
        app = ClockApp(
            settings=Settings(timezone="EST"),
            clock=FixedClock(NOW),
        )
        app.handle_button(Button.SCHEDULE, NOW)
        self.assertEqual(app.mode, AppMode.SCHEDULE)

    def test_ringing_alarm_replaces_schedule_mode(self):
        moment = datetime(2026, 11, 14, 7, 30, 10, tzinfo=EST)
        settings = Settings(timezone="EST")
        controller = AlarmController(settings, now=moment)
        app = ClockApp(
            settings=settings,
            clock=FixedClock(moment),
            alarm_controller=controller,
        )
        app.handle_button(Button.SCHEDULE, moment)
        controller.force_ring(moment)
        app.render()
        self.assertEqual(app.mode, AppMode.RINGING)


class AlarmModeTests(unittest.TestCase):
    def make_app(self, *, moment=NOW, calendars=(), events=None):
        settings = Settings(timezone="EST", calendars=calendars)
        controller = AlarmController(settings, now=moment)
        app = ClockApp(
            settings=settings,
            clock=FixedClock(moment),
            alarm_controller=controller,
            events=events,
        )
        return app, controller

    def test_green_toggles_alarm_mode_without_changing_screens(self):
        app, controller = self.make_app()

        app.handle_button(Button.TOGGLE, NOW)
        self.assertFalse(controller.enabled)
        self.assertEqual(app.mode, AppMode.NORMAL)

        app.handle_button(Button.TOGGLE, NOW + timedelta(seconds=1))
        self.assertTrue(controller.enabled)
        self.assertEqual(app.mode, AppMode.NORMAL)

    def test_alarm_mode_toggle_keeps_the_same_alarms(self):
        event = Event(
            "CLASS",
            NOW + timedelta(hours=1),
            NOW + timedelta(hours=2),
            alarm_enabled=True,
            event_type="class",
        )
        app, controller = self.make_app(
            calendars=(CalendarSetting("Class", minutes_before=45),),
            events=(event,),
        )
        app.render(NOW)
        headline = app._text_cache["next_alarm_headline"][0]
        before = app.events

        app.handle_button(Button.TOGGLE, NOW)
        app.handle_button(Button.TOGGLE, NOW + timedelta(seconds=1))
        self.assertEqual(app.events, before)
        self.assertTrue(controller.enabled)

        app.render(NOW + timedelta(seconds=2))
        self.assertEqual(app._text_cache["next_alarm_headline"][0], headline)

    def test_alarm_mode_off_hides_the_panel_and_centers_the_clock(self):
        app, _controller = self.make_app()
        app.render(NOW)
        self.assertIn("alarms_label", app._text_cache)
        self.assertEqual(min(color_rows(app, DATE_COLOR)), DATE_Y)
        self.assertEqual(min(color_rows(app, TIME_COLOR)), TIME_Y)

        app.handle_button(Button.TOGGLE, NOW)
        app.render(NOW)
        self.assertNotIn("alarms_label", app._text_cache)
        self.assertNotIn("next_alarm_headline", app._text_cache)
        self.assertEqual(min(color_rows(app, DATE_COLOR)), DATE_ALARMS_OFF_Y)
        self.assertEqual(min(color_rows(app, TIME_COLOR)), TIME_ALARMS_OFF_Y)

        app.handle_button(Button.TOGGLE, NOW + timedelta(seconds=1))
        app.render(NOW + timedelta(seconds=1))
        self.assertIn("alarms_label", app._text_cache)
        self.assertEqual(min(color_rows(app, DATE_COLOR)), DATE_Y)
        self.assertEqual(min(color_rows(app, TIME_COLOR)), TIME_Y)

    def test_idle_red_opens_the_default_alarm_editor(self):
        app, controller = self.make_app()

        app.handle_button(Button.SNOOZE, NOW)
        self.assertEqual(app.mode, AppMode.MANUAL_ALARM)
        self.assertEqual(app.message, "")
        self.assertEqual(controller.state, AlarmState.IDLE)

    def test_blue_opens_schedule_mode_while_alarm_mode_is_off(self):
        app, controller = self.make_app()
        app.handle_button(Button.TOGGLE, NOW)
        self.assertFalse(controller.enabled)

        app.handle_button(Button.SCHEDULE, NOW + timedelta(seconds=1))
        self.assertEqual(app.mode, AppMode.SCHEDULE)

        app.handle_button(Button.SCHEDULE, NOW + timedelta(seconds=2))
        self.assertEqual(app.mode, AppMode.NORMAL)
        app.render(NOW + timedelta(seconds=2))
        self.assertNotIn("alarms_label", app._text_cache)

    def test_alarm_mode_off_prevents_event_alarms_from_ringing(self):
        start = datetime(2026, 11, 14, 8, 14, 59, tzinfo=EST)
        event = Event(
            "CLASS",
            datetime(2026, 11, 14, 9, 0, tzinfo=EST),
            datetime(2026, 11, 14, 10, 0, tzinfo=EST),
            event_type="class",
        )
        app, controller = self.make_app(
            moment=start,
            calendars=(CalendarSetting("Class", minutes_before=45),),
            events=(event,),
        )
        app.handle_button(Button.TOGGLE, start)

        app.clock.current = datetime(2026, 11, 14, 8, 15, tzinfo=EST)
        app.render()
        self.assertEqual(controller.state, AlarmState.IDLE)
        self.assertEqual(app.mode, AppMode.NORMAL)

        app.handle_button(Button.TOGGLE, app.clock.now())
        app.render(app.clock.now() + timedelta(minutes=1))
        self.assertEqual(controller.state, AlarmState.IDLE)


class CalendarUpdateTests(unittest.TestCase):
    def test_calendar_update_replaces_events_and_keeps_overrides(self):
        class FakeSync:
            def __init__(self, update):
                self.update = update

            def take_update(self):
                current = self.update
                self.update = None
                return current

        app = ClockApp(
            settings=Settings(timezone="EST", calendars=CALENDARS),
            clock=FixedClock(NOW),
            events=sample_events(),
        )
        source = next(event for event in app.events if event.name == "CLASS")
        update = (
            source,
            Event(
                "STUDY",
                source.start + timedelta(hours=2),
                source.start + timedelta(hours=3),
                event_type="study",
            ),
        )
        app.events = tuple(
            event.with_alarm(True) if event.key == source.key else event
            for event in app.events
        )
        app.calendar_sync = FakeSync(update)

        app.render(NOW)

        self.assertEqual(
            [event.name for event in app.events], ["CLASS", "STUDY"]
        )
        self.assertTrue(app.events[0].alarm_enabled)
        self.assertEqual(app.events[1].event_type, "study")


class ManualAlarmTests(unittest.TestCase):
    def make_app(
        self,
        moment=NOW,
        *,
        default=None,
        controller=False,
    ):
        settings = Settings(
            timezone="EST",
            default_alarm=default or DefaultAlarmSetting(),
        )
        alarm_controller = (
            AlarmController(settings, now=moment) if controller else None
        )
        app = ClockApp(
            settings=settings,
            clock=FixedClock(moment),
            alarm_controller=alarm_controller,
        )
        return app, alarm_controller

    def test_red_opens_the_editor_at_the_default_time(self):
        app, _controller = self.make_app(
            default=DefaultAlarmSetting(
                at=time(6, 45), enabled=False
            )
        )
        app.handle_button(Button.SNOOZE, NOW)

        self.assertEqual(app.mode, AppMode.MANUAL_ALARM)
        self.assertEqual(app.manual_digits, [0, 6, 4, 5])
        self.assertEqual(app.manual_digit, 0)

    def test_blue_changes_digits_and_green_advances(self):
        app, _controller = self.make_app(
            default=DefaultAlarmSetting(
                at=time(7, 30), enabled=False
            ),
            controller=True,
        )
        app.handle_button(Button.SNOOZE, NOW)

        app.handle_button(Button.SCHEDULE, NOW)
        app.handle_button(Button.TOGGLE, NOW)
        app.handle_button(Button.SCHEDULE, NOW)
        app.handle_button(Button.TOGGLE, NOW)
        app.handle_button(Button.SCHEDULE, NOW)
        app.handle_button(Button.TOGGLE, NOW)
        app.handle_button(Button.SCHEDULE, NOW)
        app.handle_button(Button.TOGGLE, NOW)

        self.assertEqual(app.manual_digit, 0)
        self.assertEqual(app._default_alarm_setting().at, time(18, 41))
        self.assertTrue(app._default_alarm_setting().enabled)

    def test_hour_tens_clamps_hour_ones_to_a_valid_time(self):
        app, _controller = self.make_app(
            default=DefaultAlarmSetting(
                at=time(19, 30), enabled=False
            )
        )
        app.handle_button(Button.SNOOZE, NOW)
        app.handle_button(Button.SCHEDULE, NOW)
        self.assertEqual(app._default_alarm_setting().at, time(23, 30))

        app.handle_button(Button.SCHEDULE, NOW)
        self.assertEqual(app._default_alarm_setting().at, time(3, 30))

    def test_minute_tens_wraps_at_five(self):
        app, _controller = self.make_app(
            default=DefaultAlarmSetting(
                at=time(10, 59), enabled=False
            )
        )
        app.handle_button(Button.SNOOZE, NOW)
        app.handle_button(Button.TOGGLE, NOW)
        app.handle_button(Button.TOGGLE, NOW)
        app.handle_button(Button.SCHEDULE, NOW)

        self.assertEqual(app._default_alarm_setting().at, time(10, 9))

    def test_editor_shows_title_countdown_and_button_hints(self):
        app, _controller = self.make_app()
        app.handle_button(Button.SNOOZE, NOW)
        app.render(NOW)

        self.assertEqual(app._text_cache["manual_title"][0], "DEFAULT ALARM")
        self.assertEqual(
            app._text_cache["manual_countdown"][0], "AUTO-EXIT 15S"
        )
        self.assertEqual(
            app._text_cache["manual_footer_0"][0], "RED EXIT"
        )
        self.assertEqual(
            app._text_cache["manual_footer_0"][2], BUTTON_RED
        )
        self.assertEqual(
            app._text_cache["manual_footer_1"][0], "BLUE CHANGE"
        )
        self.assertEqual(
            app._text_cache["manual_footer_1"][2], BUTTON_BLUE
        )
        self.assertEqual(
            app._text_cache["manual_footer_2"][0], "GREEN NEXT"
        )
        self.assertEqual(
            app._text_cache["manual_footer_2"][2], BUTTON_GREEN
        )

    def test_red_exits_and_timeout_exits(self):
        app, _controller = self.make_app()
        app.handle_button(Button.SNOOZE, NOW)
        app.handle_button(Button.SNOOZE, NOW)
        self.assertEqual(app.mode, AppMode.NORMAL)

        app.handle_button(Button.SNOOZE, NOW)
        app.render(NOW + timedelta(seconds=16))
        self.assertEqual(app.mode, AppMode.NORMAL)

    def test_manual_screen_blinks_the_selected_digit(self):
        app, _controller = self.make_app()
        app.handle_button(Button.SNOOZE, NOW)
        app.render(NOW)
        first = bytes(app.canvas.pixels)

        app.render(NOW + timedelta(milliseconds=950))
        self.assertNotEqual(first, bytes(app.canvas.pixels))

    def test_apply_settings_updates_display_and_alarm_settings(self):
        settings = Settings(
            timezone="EST",
            font="classic",
            snooze_minutes=9,
            audio_volume=75,
        )
        controller = AlarmController(settings, now=NOW)
        app = ClockApp(
            settings=settings,
            clock=FixedClock(NOW),
            alarm_controller=controller,
        )
        updated = Settings(
            timezone="EST",
            font="bold",
            snooze_minutes=14,
            audio_volume=40,
            default_alarm=DefaultAlarmSetting(
                at=time(6, 45), enabled=True, sound="chime"
            ),
            backlight=BacklightSettings(
                enabled=True,
                brightness=80,
                night_brightness=80,
                night_start=time(21, 30),
                night_end=time(6, 30),
                wake_seconds=10,
            ),
        )
        app.apply_settings(updated)
        self.assertEqual(app.settings.font, "bold")
        self.assertEqual(app.alarm.settings.snooze_minutes, 14)
        self.assertEqual(app._default_alarm_setting().at, time(6, 45))
        self.assertEqual(app._backlight_schedule.brightness, 80)
        self.assertEqual(app._backlight_schedule.night_brightness, 80)
        app.render(NOW)
        self.assertIn("next_alarm_headline", app._text_cache)

    def test_default_alarm_is_the_first_schedule_row(self):
        app = ClockApp(
            settings=Settings(timezone="EST"),
            clock=FixedClock(NOW),
            events=sample_events(),
        )
        app.handle_button(Button.SCHEDULE, NOW)

        self.assertEqual(app.schedule_index, 0)
        app.render(NOW)
        self.assertEqual(
            app._text_cache["schedule_position"][0], "ALARM 1 OF 6"
        )

        app.handle_button(Button.TOGGLE, NOW)
        self.assertTrue(app._default_alarm_setting().enabled)
        app.handle_button(Button.SNOOZE, NOW)
        self.assertEqual(app.schedule_index, 1)

    def test_default_alarm_edits_are_persisted(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            settings = Settings(timezone="America/New_York")
            save_settings(settings, path)
            app = ClockApp(
                settings=settings,
                clock=FixedClock(NOW),
                settings_path=str(path),
            )

            app.handle_button(Button.SNOOZE, NOW)
            app.handle_button(Button.SCHEDULE, NOW)

            loaded = load_settings(path)
        self.assertEqual(loaded.default_alarm.at, time(17, 30))
        self.assertTrue(loaded.default_alarm.enabled)

    def test_default_alarm_can_be_the_next_alarm(self):
        app, _controller = self.make_app(
            default=DefaultAlarmSetting(
                at=time(6, 45), enabled=True
            )
        )
        app.render(NOW)

        self.assertEqual(
            app._text_cache["next_alarm_headline"][0],
            "06:45  DEFAULT",
        )


class AlarmScreenTests(unittest.TestCase):
    def make_alarm_app(
        self,
        moment=None,
        *,
        snooze_minutes=9,
        summary_seconds=10,
    ):
        if moment is None:
            moment = datetime(2026, 11, 14, 7, 30, 10, tzinfo=EST)
        settings = Settings(
            timezone="EST",
            snooze_minutes=snooze_minutes,
            summary_seconds=summary_seconds,
        )
        clock = FixedClock(moment)
        controller = AlarmController(settings, now=moment)
        app = ClockApp(
            settings=settings,
            clock=clock,
            alarm_controller=controller,
            summary_seconds=summary_seconds,
        )
        return app, controller

    def test_ringing_screen_uses_the_alarm_colours(self):
        app, controller = self.make_alarm_app()
        controller.force_ring(app.clock.now())
        app.render()

        self.assertEqual(app.mode, AppMode.RINGING)
        self.assertGreater(count_color(app, ALARM_BACKGROUND), 50_000)
        self.assertGreater(count_color(app, ALARM_BAND), 20_000)
        self.assertIn("ring_banner", app._text_cache)
        self.assertIn("ring_snooze", app._text_cache)
        self.assertIn("ring_dismiss", app._text_cache)
        self.assertEqual(app._background, ALARM_BACKGROUND)

    def test_ringing_screen_flashes_the_banner(self):
        app, controller = self.make_alarm_app()
        controller.force_ring(app.clock.now())
        app.render()
        first = bytes(app.canvas.pixels)

        app.clock.current = app.clock.now() + timedelta(milliseconds=600)
        app.render()
        self.assertNotEqual(first, bytes(app.canvas.pixels))

    def make_event_alarm_app(self):
        moment = datetime(2026, 11, 14, 8, 14, 59, tzinfo=EST)
        settings = Settings(
            timezone="EST",
            calendars=(CalendarSetting("Class", minutes_before=45),),
        )
        event = Event(
            "CLASS",
            datetime(2026, 11, 14, 9, 0, tzinfo=EST),
            datetime(2026, 11, 14, 10, 0, tzinfo=EST),
            event_type="class",
        )
        controller = AlarmController(settings, now=moment)
        app = ClockApp(
            settings=settings,
            clock=FixedClock(moment),
            alarm_controller=controller,
            events=(event,),
        )
        return app, controller

    def test_default_alarm_rings_and_green_dismisses_it(self):
        moment = datetime(2026, 11, 14, 7, 59, 59, tzinfo=EST)
        settings = Settings(
            timezone="EST",
            default_alarm=DefaultAlarmSetting(
                at=time(8, 0), enabled=True
            ),
        )
        controller = AlarmController(settings, now=moment)
        app = ClockApp(
            settings=settings,
            clock=FixedClock(moment),
            alarm_controller=controller,
        )
        app.render()
        app.clock.current = datetime(2026, 11, 14, 8, 0, tzinfo=EST)
        app.render()

        self.assertEqual(controller.state, AlarmState.RINGING)
        self.assertEqual(app.mode, AppMode.RINGING)
        self.assertEqual(
            app._text_cache["ring_label"][0], "DEFAULT ALARM"
        )

        app.handle_button(Button.TOGGLE, app.clock.now())
        self.assertEqual(controller.state, AlarmState.IDLE)

    def test_event_alarm_rings_with_the_event_name(self):
        app, controller = self.make_event_alarm_app()
        app.render()
        app.clock.current = datetime(2026, 11, 14, 8, 15, 0, tzinfo=EST)
        app.render()

        self.assertEqual(controller.state, AlarmState.RINGING)
        self.assertEqual(app.mode, AppMode.RINGING)
        self.assertEqual(app._text_cache["ring_label"][0], "CLASS")
        self.assertEqual(app._text_cache["ring_status"][0], "STARTS 09:00")

    def test_event_alarm_can_be_snoozed_from_the_ringing_screen(self):
        app, controller = self.make_event_alarm_app()
        app.render()
        app.clock.current = datetime(2026, 11, 14, 8, 15, 0, tzinfo=EST)
        app.render()
        app.handle_button(Button.SNOOZE, app.clock.now())

        self.assertEqual(controller.state, AlarmState.SNOOZED)
        self.assertEqual(app.message, "SNOOZED UNTIL 08:24")

    def test_dismiss_shows_the_summary_then_returns_to_the_clock(self):
        app, controller = self.make_alarm_app()
        controller.force_ring(app.clock.now())
        app.render()
        app.handle_button(Button.TOGGLE, app.clock.now())

        self.assertEqual(controller.state, AlarmState.IDLE)
        self.assertEqual(app.mode, AppMode.SUMMARY)
        app.render()
        self.assertGreater(count_color(app, SUMMARY_BACKGROUND), 50_000)
        self.assertIn("summary_greeting", app._text_cache)
        self.assertIn("summary_date", app._text_cache)
        self.assertIn("summary_events_label", app._text_cache)

        app.clock.current = app.clock.now() + timedelta(seconds=11)
        app.render()
        self.assertEqual(app.mode, AppMode.NORMAL)
        self.assertEqual(app._background, BACKGROUND)

    def test_blue_dismisses_a_ringing_alarm(self):
        app, controller = self.make_alarm_app()
        controller.force_ring(app.clock.now())
        app.render()
        app.handle_button(Button.SCHEDULE, app.clock.now())
        self.assertEqual(controller.state, AlarmState.IDLE)
        self.assertEqual(app.mode, AppMode.SUMMARY)

    def test_long_event_name_is_cut_with_a_period_on_the_ringing_screen(self):
        long_name = "SECURED WEB AND DATA SYSTEM DEVELOPMENT"
        app, controller = self.make_alarm_app()
        controller.force_ring(
            app.clock.now(),
            ScheduledAlarm(at=app.clock.now(), label=long_name),
        )
        app.render()

        display_name = app._text_cache["ring_label"][0]
        self.assertTrue(display_name.endswith("."))
        self.assertNotEqual(display_name, long_name)
        self.assertLessEqual(text_width(display_name, 3), 440)

    def test_long_summary_event_name_is_cut_beside_the_time(self):
        long_name = "SECURED WEB AND DATA SYSTEM DEVELOPMENT"
        app, _controller = self.make_alarm_app()
        moment = app.clock.now()
        app.events = (
            Event(
                long_name,
                moment.replace(hour=9, minute=0, second=0, microsecond=0),
                moment.replace(hour=10, minute=0, second=0, microsecond=0),
                event_type="class",
            ),
        )
        app.preview_summary(moment)

        self.assertIn("summary_event_time_0", app._text_cache)
        display_name = app._text_cache["summary_event_name_0"][0]
        self.assertTrue(display_name.endswith("."))
        self.assertNotEqual(display_name, long_name)
        self.assertLessEqual(text_width(display_name, 2), 224)

    def test_snooze_shows_a_confirmation_message(self):
        app, controller = self.make_alarm_app()
        controller.force_ring(app.clock.now())
        app.render()
        app.handle_button(Button.SNOOZE, app.clock.now())

        self.assertEqual(controller.state, AlarmState.SNOOZED)
        self.assertEqual(app.mode, AppMode.MESSAGE)
        self.assertEqual(app.message, "SNOOZED UNTIL 07:39")
        app.render()
        self.assertIn("message_text", app._text_cache)

    def test_buttons_without_a_controller_use_manual_mode_and_schedule(self):
        moment = datetime(2026, 11, 14, 22, 0, tzinfo=EST)
        app = ClockApp(settings=Settings(timezone="EST"), clock=FixedClock(moment))

        app.handle_button(Button.SNOOZE, app.clock.now())
        self.assertEqual(app.mode, AppMode.MANUAL_ALARM)
        app.handle_button(Button.SNOOZE, app.clock.now())
        self.assertEqual(app.mode, AppMode.NORMAL)

        app.handle_button(Button.TOGGLE, app.clock.now())
        self.assertEqual(app.mode, AppMode.NORMAL)

        app.handle_button(Button.SCHEDULE, app.clock.now())
        self.assertEqual(app.mode, AppMode.SCHEDULE)

    def test_a_zero_summary_duration_returns_straight_to_the_clock(self):
        app, controller = self.make_alarm_app(summary_seconds=0)
        controller.force_ring(app.clock.now())
        app.render()
        app.handle_button(Button.TOGGLE, app.clock.now())
        self.assertEqual(app.mode, AppMode.NORMAL)


class FakeButtonPoller:
    def __init__(self):
        self.closed = False

    def poll(self):
        return []

    def close(self) -> None:
        self.closed = True


class ButtonLogTests(unittest.TestCase):
    def test_button_log_includes_colour_and_function(self):
        app = ClockApp(
            settings=Settings(timezone="EST"),
            clock=FixedClock(NOW),
        )
        with self.assertLogs("src.app", level="INFO") as captured:
            app.handle_button(Button.SNOOZE, NOW)
            app.handle_button(Button.TOGGLE, NOW + timedelta(seconds=1))
            app.handle_button(Button.SCHEDULE, NOW + timedelta(seconds=2))
        output = "\n".join(captured.output)
        self.assertIn("[RED] SNOOZE", output)
        self.assertIn("[GREEN] TOGGLE", output)
        self.assertIn("[BLUE] SCHEDULE", output)


class ButtonReloadTests(unittest.TestCase):
    def test_reload_closes_and_reopens_the_gpio_reader(self):
        old = FakeButtonPoller()
        new = FakeButtonPoller()
        app = ClockApp(
            settings=Settings(timezone="EST"),
            clock=FixedClock(NOW),
            buttons=old,
        )
        with mock.patch(
            "src.app.open_button_reader", return_value=new
        ) as opener:
            app.reload_buttons()
        self.assertTrue(old.closed)
        self.assertIs(app.buttons, new)
        opener.assert_called_once()

    def test_reload_failure_leaves_the_clock_without_buttons(self):
        old = FakeButtonPoller()
        app = ClockApp(
            settings=Settings(timezone="EST"),
            clock=FixedClock(NOW),
            buttons=old,
        )
        with mock.patch(
            "src.app.open_button_reader",
            side_effect=ButtonError("no device"),
        ):
            app.reload_buttons()
        self.assertTrue(old.closed)
        self.assertIsNone(app.buttons)


class FakeBacklight:
    def __init__(self):
        self.levels: list[int] = []
        self.closed = False

    def set_brightness(self, percent: int) -> None:
        self.levels.append(percent)

    def close(self) -> None:
        self.closed = True


class BacklightTests(unittest.TestCase):
    def make_app(self, moment: datetime, backlight: FakeBacklight) -> ClockApp:
        return ClockApp(
            settings=Settings(
                timezone="EST",
                backlight=BacklightSettings(
                    enabled=True,
                    brightness=100,
                    night_brightness=10,
                    night_start=time(22, 0),
                    night_end=time(7, 0),
                    wake_seconds=15,
                ),
            ),
            clock=FixedClock(moment),
            backlight=backlight,
        )

    def test_daytime_uses_full_brightness(self):
        backlight = FakeBacklight()
        app = self.make_app(datetime(2026, 11, 13, 12, 0, tzinfo=EST), backlight)
        app.render()
        self.assertEqual(backlight.levels[-1], 100)

    def test_night_uses_night_brightness(self):
        backlight = FakeBacklight()
        moment = datetime(2026, 11, 13, 23, 0, tzinfo=EST)
        app = self.make_app(moment, backlight)
        app.render()
        self.assertEqual(backlight.levels[-1], 10)

    def test_ringing_uses_full_brightness_at_night(self):
        backlight = FakeBacklight()
        moment = datetime(2026, 11, 13, 23, 0, tzinfo=EST)
        app = self.make_app(moment, backlight)
        app.preview_ringing(moment)
        app.update_backlight(moment)
        self.assertEqual(backlight.levels[-1], 100)

    def test_button_wakes_the_display_then_it_dims_again(self):
        backlight = FakeBacklight()
        moment = datetime(2026, 11, 13, 23, 0, tzinfo=EST)
        app = self.make_app(moment, backlight)
        app.render()
        self.assertEqual(backlight.levels[-1], 10)

        app.handle_button(Button.SNOOZE, moment)
        self.assertEqual(backlight.levels[-1], 100)

        app.render(moment + timedelta(seconds=16))
        self.assertEqual(backlight.levels[-1], 10)

    def test_close_closes_the_backlight(self):
        backlight = FakeBacklight()
        app = self.make_app(datetime(2026, 11, 13, 12, 0, tzinfo=EST), backlight)
        app.close()
        self.assertTrue(backlight.closed)


if __name__ == "__main__":
    unittest.main()
