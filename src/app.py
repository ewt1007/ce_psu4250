"""The clock screen: layout, rendering, and the update loop."""

from __future__ import annotations

import time as time_module
from datetime import datetime, timedelta
from typing import Optional

from .clock import (
    Clock,
    format_clock_time,
    format_date_words,
    resolve_timezone,
    sleep_delay,
)
from .display import (
    Canvas,
    FramebufferDevice,
    draw_seven_segment,
    rgb565,
)
from .font import GLYPH_HEIGHT, text_width
from .settings import Settings

# The clock is drawn in landscape: 480x320 logical pixels.  The native panel is
# 320x480, so FramebufferDevice rotates the finished canvas by 90 or 270
# degrees, depending on how the panel is mounted.
BACKGROUND = rgb565(0, 0, 0)
ACCENT = rgb565(0, 200, 170)
DATE_COLOR = rgb565(120, 190, 220)
TIME_COLOR = rgb565(235, 245, 255)
COLON_COLOR = TIME_COLOR
SEPARATOR = rgb565(30, 44, 58)
LABEL_COLOR = rgb565(100, 125, 145)
MUTED_COLOR = rgb565(82, 102, 118)
EVENT_COLOR = rgb565(170, 195, 210)
ALARM_COLOR = rgb565(255, 190, 80)

DATE_Y = 10
DATE_SCALE = 4
DATE_FALLBACK_SCALE = 3
DATE_MARGIN = 12

TIME_Y = 42
DIGIT_WIDTH = 72
DIGIT_HEIGHT = 136
DIGIT_GAP = 10
COLON_WIDTH = 14
SEGMENT_THICKNESS = 10
COLON_RADIUS = 7

# Seconds ride at the top right of the minutes like a superscript.  The small
# digits are about one quarter the height of the HH:MM block.
SECONDS_DIGIT_WIDTH = 20
SECONDS_DIGIT_HEIGHT = DIGIT_HEIGHT // 4
SECONDS_DIGIT_GAP = 2
SECONDS_GAP = 8
SECONDS_THICKNESS = 4
SECONDS_SEGMENT_GAP = 2
SECONDS_Y = TIME_Y

PANEL_Y = 184
PANEL_HEIGHT = 122
PANEL_DIVIDER_Y = PANEL_Y + 22

EVENTS_PANEL_X = 16
EVENTS_PANEL_WIDTH = 288
EVENTS_LABEL_Y = 194
EVENTS_FIRST_Y = 214
EVENTS_LINE_HEIGHT = 22
EVENTS_MARGIN = 14
EVENT_TIME_GAP = 8

ALARM_PANEL_X = 316
ALARM_PANEL_WIDTH = 148
ALARM_LABEL_Y = 194
ALARM_VALUE_Y = 218
ALARM_NOTE_Y = 254
ALARM_COUNTDOWN_Y = 272

EXAMPLE_EVENTS = (
    ("CLASS", "09:00", "10:00"),
    ("LUNCH", "12:30", "13:30"),
    ("STUDY", "15:00", "16:00"),
    ("GYM", "18:30", "19:30"),
)


class ClockApp:
    """Render the current time to a canvas and optionally to the panel."""

    def __init__(
        self,
        framebuffer: Optional[FramebufferDevice] = None,
        settings: Optional[Settings] = None,
        clock: Optional[Clock] = None,
        width: int = 480,
        height: int = 320,
    ):
        self.framebuffer = framebuffer
        self.settings = settings or Settings()
        if framebuffer is not None:
            width = framebuffer.logical_width
            height = framebuffer.logical_height
        if width < 480 or height < 320:
            raise ValueError(
                "The clock needs a landscape 480x320 drawing area; "
                "set \"rotation\" to 90 or 270 in config/settings.json"
            )
        if clock is None:
            clock = Clock(resolve_timezone(self.settings.timezone))
        self.clock = clock
        self.canvas = Canvas(width, height, BACKGROUND)
        self._text_cache: dict[str, tuple[object, ...]] = {}
        self._text_boxes: dict[str, tuple[int, int, int, int]] = {}
        self._date_signature: Optional[str] = None

    def _time_positions(self) -> tuple[list[int], int, list[int]]:
        total = (
            4 * DIGIT_WIDTH
            + 4 * DIGIT_GAP
            + COLON_WIDTH
            + SECONDS_GAP
            + 2 * SECONDS_DIGIT_WIDTH
            + SECONDS_DIGIT_GAP
        )
        x = (self.canvas.width - total) // 2
        positions = [x, x + DIGIT_WIDTH + DIGIT_GAP]
        x += 2 * (DIGIT_WIDTH + DIGIT_GAP)
        colon_x = x
        x += COLON_WIDTH + DIGIT_GAP
        positions += [x, x + DIGIT_WIDTH + DIGIT_GAP]
        x = positions[3] + DIGIT_WIDTH + SECONDS_GAP
        seconds = [x, x + SECONDS_DIGIT_WIDTH + SECONDS_DIGIT_GAP]
        return positions, colon_x, seconds

    def _draw_time(self, moment: datetime) -> None:
        positions, colon_x, seconds_positions = self._time_positions()
        for x, character in zip(positions, f"{moment.hour:02d}{moment.minute:02d}"):
            draw_seven_segment(
                self.canvas,
                x,
                TIME_Y,
                DIGIT_WIDTH,
                DIGIT_HEIGHT,
                int(character),
                TIME_COLOR,
                BACKGROUND,
                thickness=SEGMENT_THICKNESS,
            )

        for x, character in zip(seconds_positions, f"{moment.second:02d}"):
            draw_seven_segment(
                self.canvas,
                x,
                SECONDS_Y,
                SECONDS_DIGIT_WIDTH,
                SECONDS_DIGIT_HEIGHT,
                int(character),
                TIME_COLOR,
                BACKGROUND,
                thickness=SECONDS_THICKNESS,
                gap=SECONDS_SEGMENT_GAP,
            )

        center_x = colon_x + COLON_WIDTH // 2
        for fraction in (0.32, 0.68):
            center_y = TIME_Y + int(DIGIT_HEIGHT * fraction)
            self.canvas.fill_circle(center_x, center_y, COLON_RADIUS, COLON_COLOR)

    def _draw_date(self, moment: datetime) -> None:
        """Draw the long date, shrinking it if the words are too wide."""
        text = format_date_words(moment)
        if self._date_signature == text:
            return

        if self._date_signature is not None:
            self.canvas.fill_rect(
                0,
                DATE_Y - 2,
                self.canvas.width,
                GLYPH_HEIGHT * DATE_SCALE + 8,
                BACKGROUND,
            )

        for scale in (DATE_SCALE, DATE_FALLBACK_SCALE):
            width = text_width(text, scale)
            if width <= self.canvas.width - 2 * DATE_MARGIN:
                break

        x = (self.canvas.width - width) // 2
        self.canvas.draw_text(x, DATE_Y, text, scale, DATE_COLOR)
        self._date_signature = text

    def _draw_cached_text(
        self,
        key: str,
        text: str,
        y: int,
        scale: int,
        color: int,
        align: str = "center",
        margin: int = 16,
        center_x: Optional[int] = None,
    ) -> None:
        """Draw text only when it changes, erasing the previous text first."""
        signature = (text, scale, color, align, margin, center_x)
        if self._text_cache.get(key) == signature:
            return

        previous_box = self._text_boxes.get(key)
        if previous_box is not None:
            self.canvas.fill_rect(*previous_box, BACKGROUND)

        width = text_width(text, scale)
        height = GLYPH_HEIGHT * scale
        if align == "center":
            anchor = self.canvas.width // 2 if center_x is None else center_x
            x = anchor - width // 2
        elif align == "right":
            x = self.canvas.width - margin - width
        elif align == "left":
            x = margin
        else:
            raise ValueError(f"Unknown text alignment: {align}")

        self.canvas.draw_text(x, y, text, scale, color)
        self._text_cache[key] = signature
        self._text_boxes[key] = (x - 2, y - 2, width + 4, height + 4)

    def _hide_cached_text(self, key: str) -> None:
        previous_box = self._text_boxes.pop(key, None)
        self._text_cache.pop(key, None)
        if previous_box is not None:
            self.canvas.fill_rect(*previous_box, BACKGROUND)

    def _draw_events(self) -> None:
        panel_center = EVENTS_PANEL_X + EVENTS_PANEL_WIDTH // 2
        self._draw_cached_text(
            "events_label",
            "TODAY'S EVENTS",
            EVENTS_LABEL_Y,
            2,
            LABEL_COLOR,
            center_x=panel_center,
        )
        name_width = max(len(name) for name, _start, _end in EXAMPLE_EVENTS)
        time_margin = (
            EVENTS_PANEL_X
            + EVENTS_MARGIN
            + text_width(f"EXAMPLE {'X' * name_width}:", 2)
            + EVENT_TIME_GAP
        )
        for index, (name, start, end) in enumerate(EXAMPLE_EVENTS):
            y = EVENTS_FIRST_Y + index * EVENTS_LINE_HEIGHT
            self._draw_cached_text(
                f"event_name_{index}",
                f"EXAMPLE {name}:",
                y,
                2,
                EVENT_COLOR,
                align="left",
                margin=EVENTS_PANEL_X + EVENTS_MARGIN,
            )
            self._draw_cached_text(
                f"event_time_{index}",
                f"{start} - {end}",
                y,
                2,
                EVENT_COLOR,
                align="left",
                margin=time_margin,
            )

    def _draw_alarm(self, moment: datetime) -> None:
        panel_center = ALARM_PANEL_X + ALARM_PANEL_WIDTH // 2
        self._draw_cached_text(
            "alarm_label",
            "NEXT ALARM",
            ALARM_LABEL_Y,
            2,
            LABEL_COLOR,
            center_x=panel_center,
        )

        alarm = self.settings.alarm
        if alarm is None or not alarm.enabled:
            self._draw_cached_text(
                "alarm_value",
                "NOT SET",
                ALARM_VALUE_Y,
                4,
                MUTED_COLOR,
                center_x=panel_center,
            )
            self._draw_cached_text(
                "alarm_note",
                "NO ALARM SET",
                ALARM_NOTE_Y,
                2,
                MUTED_COLOR,
                center_x=panel_center,
            )
            self._hide_cached_text("alarm_countdown")
            return

        alarm_time = moment.replace(
            hour=alarm.at.hour,
            minute=alarm.at.minute,
            second=0,
            microsecond=0,
        )
        if alarm_time < moment:
            alarm_time += timedelta(days=1)

        self._draw_cached_text(
            "alarm_value",
            format_clock_time(alarm_time),
            ALARM_VALUE_Y,
            5,
            ALARM_COLOR,
            center_x=panel_center,
        )
        self._draw_cached_text(
            "alarm_note",
            alarm.label.strip().upper() or "DAILY",
            ALARM_NOTE_Y,
            2,
            MUTED_COLOR,
            center_x=panel_center,
        )

        remaining = max(0, int((alarm_time - moment).total_seconds()))
        total_minutes = (remaining + 59) // 60
        hours, minutes = divmod(total_minutes, 60)
        self._draw_cached_text(
            "alarm_countdown",
            f"IN {hours:02d}H {minutes:02d}M",
            ALARM_COUNTDOWN_Y,
            2,
            MUTED_COLOR,
            center_x=panel_center,
        )

    def _draw_panel_box(self, x: int, y: int, width: int, height: int) -> None:
        canvas = self.canvas
        canvas.fill_rect(x, y, width, 1, SEPARATOR)
        canvas.fill_rect(x, y + height - 1, width, 1, SEPARATOR)
        canvas.fill_rect(x, y, 1, height, SEPARATOR)
        canvas.fill_rect(x + width - 1, y, 1, height, SEPARATOR)

    def _draw_panels(self) -> None:
        self._draw_panel_box(
            EVENTS_PANEL_X, PANEL_Y, EVENTS_PANEL_WIDTH, PANEL_HEIGHT
        )
        self._draw_panel_box(
            ALARM_PANEL_X, PANEL_Y, ALARM_PANEL_WIDTH, PANEL_HEIGHT
        )
        for x, width in (
            (EVENTS_PANEL_X, EVENTS_PANEL_WIDTH),
            (ALARM_PANEL_X, ALARM_PANEL_WIDTH),
        ):
            self.canvas.fill_rect(x + 12, PANEL_DIVIDER_Y, width - 24, 1, SEPARATOR)

    def render(self, moment: Optional[datetime] = None) -> Canvas:
        """Render one complete frame into the canvas."""
        if moment is None:
            moment = self.clock.now()

        canvas = self.canvas
        canvas.fill_rect((canvas.width - 80) // 2, 3, 80, 2, ACCENT)
        self._draw_date(moment)
        self._draw_time(moment)
        self._draw_panels()
        self._draw_events()
        self._draw_alarm(moment)
        return canvas

    def present(self) -> None:
        if self.framebuffer is not None:
            self.framebuffer.present(self.canvas)
        else:
            self.canvas.clear_dirty()

    def run(self, max_frames: Optional[int] = None) -> None:
        """Update the display until interrupted or ``max_frames`` is reached."""
        frames = 0
        try:
            while max_frames is None or frames < max_frames:
                self.render()
                self.present()
                frames += 1
                if max_frames is not None and frames >= max_frames:
                    break
                time_module.sleep(sleep_delay(self.clock.now()))
        except KeyboardInterrupt:
            pass
