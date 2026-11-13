import struct
import unittest
from datetime import datetime, time, timedelta, timezone

from src.app import (
    ALARM_COLOR,
    BACKGROUND,
    DATE_COLOR,
    DATE_MARGIN,
    DIGIT_HEIGHT,
    DIGIT_WIDTH,
    EVENT_COLOR,
    EXAMPLE_EVENTS,
    SECONDS_DIGIT_HEIGHT,
    SECONDS_DIGIT_WIDTH,
    SECONDS_Y,
    TIME_COLOR,
    TIME_Y,
    ClockApp,
)
from src.clock import FixedClock
from src.settings import AlarmSetting, Settings

EST = timezone(timedelta(hours=-5), "EST")


def count_color(app: ClockApp, color: int) -> int:
    needle = struct.pack("<H", color)
    pixels = app.canvas.pixels
    return sum(
        1 for offset in range(0, len(pixels), 2) if pixels[offset : offset + 2] == needle
    )


class ClockAppTests(unittest.TestCase):
    def make_app(self, settings=None, moment=None) -> ClockApp:
        if moment is None:
            moment = datetime(2026, 11, 13, 14, 5, 9, tzinfo=EST)
        return ClockApp(
            framebuffer=None,
            settings=settings or Settings(timezone="EST"),
            clock=FixedClock(moment),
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

    def test_example_events_are_listed(self):
        self.assertEqual(len(EXAMPLE_EVENTS), 4)
        for name, start, end in EXAMPLE_EVENTS:
            self.assertRegex(name, r"^[A-Z]+$")
            self.assertRegex(start, r"^\d{2}:\d{2}$")
            self.assertRegex(end, r"^\d{2}:\d{2}$")
        app = self.make_app()
        app.render()
        self.assertGreater(count_color(app, EVENT_COLOR), 0)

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

    def test_alarm_time_is_shown_when_enabled(self):
        settings = Settings(
            timezone="EST",
            alarm=AlarmSetting(at=time(7, 30), label="Class"),
        )
        app = self.make_app(settings)
        app.render()
        self.assertGreater(count_color(app, ALARM_COLOR), 0)

    def test_no_alarm_has_no_alarm_colour(self):
        app = self.make_app()
        app.render()
        self.assertEqual(count_color(app, ALARM_COLOR), 0)

    def test_disabled_alarm_is_not_shown(self):
        settings = Settings(
            timezone="EST",
            alarm=AlarmSetting(at=time(7, 30), enabled=False),
        )
        app = self.make_app(settings)
        app.render()
        self.assertEqual(count_color(app, ALARM_COLOR), 0)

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


if __name__ == "__main__":
    unittest.main()
