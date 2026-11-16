"""The clock screen: layout, rendering, and the update loop."""

from __future__ import annotations

import math
import time as time_module
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from typing import Optional, Sequence

from .alarm import AlarmController, AlarmState
from .buttons import Button, ButtonPoller
from .clock import (
    Clock,
    format_clock_time,
    format_date_words,
    greeting,
    resolve_timezone,
    sleep_delay,
)
from .display import (
    Canvas,
    FramebufferDevice,
    draw_seven_segment,
    rgb565,
)
from .event_filter import auto_alarm_keys, event_alarm_is_enabled
from .events import (
    Event,
    events_in_window,
    example_events,
    find_event,
)
from .font import GLYPH_HEIGHT, text_width
from .scheduler import scheduled_event_alarms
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
ALARM_COLOR = rgb565(255, 190, 80)

# The ringing screen deliberately breaks the normal colour scheme: deep red
# with a bright banner so the alarm is recognisable from across a room.
ALARM_BACKGROUND = rgb565(86, 0, 0)
ALARM_BAND = rgb565(196, 18, 18)
ALARM_TIME = rgb565(255, 255, 255)
ALARM_TEXT = rgb565(255, 238, 158)
ALARM_TEXT_ALT = rgb565(255, 255, 255)
ALARM_PROMPT = rgb565(255, 214, 184)
BUTTON_RED = rgb565(255, 64, 64)
BUTTON_GREEN = rgb565(64, 240, 104)
BUTTON_BLUE = rgb565(72, 152, 255)

SUMMARY_BACKGROUND = rgb565(0, 20, 26)
SUMMARY_ACCENT = rgb565(90, 230, 190)
SUMMARY_TEXT = rgb565(216, 240, 246)
SUMMARY_MUTED = rgb565(105, 145, 160)

# Manual schedule mode.  It is a full-screen list so every event in the next
# 24 hours gets a row and the selected event can be highlighted.
SCHEDULE_BACKGROUND = rgb565(0, 20, 26)
SCHEDULE_ACCENT = rgb565(90, 230, 190)
SCHEDULE_TEXT = rgb565(216, 240, 246)
SCHEDULE_MUTED = rgb565(105, 145, 160)
SCHEDULE_SELECTED_BG = rgb565(52, 56, 60)
SCHEDULE_ALARM_ON = rgb565(112, 235, 148)
SCHEDULE_TIMEOUT_SECONDS = 15

DATE_Y = 10
DATE_SCALE = 3
DATE_FALLBACK_SCALE = 2
DATE_MARGIN = 12
DATE_ALARMS_OFF_Y = 72

TIME_Y = 48
TIME_ALARMS_OFF_Y = 111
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

PANEL_Y = 210
PANEL_HEIGHT = 96
PANEL_DIVIDER_Y = PANEL_Y + 22

ALARMS_PANEL_X = 16
ALARMS_PANEL_WIDTH = 448
ALARMS_LABEL_Y = PANEL_Y + 6
NEXT_ALARM_HEADLINE_Y = PANEL_Y + 30
NEXT_ALARM_DETAIL_Y = PANEL_Y + 64
NEXT_ALARM_EMPTY_Y = PANEL_Y + 46

SCHEDULE_TITLE_Y = 6
SCHEDULE_SUBHEADER_Y = 34
SCHEDULE_DIVIDER_Y = 52
SCHEDULE_ROWS_Y = 58
SCHEDULE_ROW_HEIGHT = 36
SCHEDULE_ROW_COUNT = 6
SCHEDULE_ROW_X = 10
SCHEDULE_ROW_WIDTH = 460
SCHEDULE_TIME_X = 24
SCHEDULE_NAME_X = 212
SCHEDULE_FOOTER_Y = 294


@dataclass(frozen=True)
class NextAlarmDisplay:
    """The single alarm shown at the bottom of the main clock screen."""

    headline: str
    headline_color: int
    detail: str = ""
    detail_color: int = TIME_COLOR


class AppMode(str, Enum):
    NORMAL = "normal"
    RINGING = "ringing"
    SUMMARY = "summary"
    MESSAGE = "message"
    SCHEDULE = "schedule"


class ClockApp:
    """Render the current time to a canvas and optionally to the panel."""

    def __init__(
        self,
        framebuffer: Optional[FramebufferDevice] = None,
        settings: Optional[Settings] = None,
        clock: Optional[Clock] = None,
        alarm_controller: Optional[AlarmController] = None,
        buttons: Optional[ButtonPoller] = None,
        events: Optional[Sequence[Event]] = None,
        summary_seconds: Optional[int] = None,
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
        self.alarm = alarm_controller
        self.buttons = buttons
        self.events_are_examples = events is None
        self.events: tuple[Event, ...] = (
            tuple(events) if events is not None else example_events(clock.now())
        )
        self.summary_seconds = (
            self.settings.summary_seconds
            if summary_seconds is None
            else summary_seconds
        )

        self.canvas = Canvas(width, height, BACKGROUND)
        self.mode = AppMode.NORMAL
        self.mode_until: Optional[datetime] = None
        self.message = ""
        self._background = BACKGROUND
        self._text_cache: dict[str, tuple[object, ...]] = {}
        self._text_boxes: dict[str, tuple[int, int, int, int]] = {}
        self._date_signature: Optional[str] = None
        self._date_y = DATE_Y
        self._schedule_events: tuple[Event, ...] = ()
        self.schedule_index = 0
        self._schedule_row_signatures: dict[int, tuple[object, ...]] = {}

    # ------------------------------------------------------------------
    # Mode handling
    # ------------------------------------------------------------------
    def _mode_background(self, mode: AppMode) -> int:
        if mode == AppMode.RINGING:
            return ALARM_BACKGROUND
        if mode == AppMode.SUMMARY:
            return SUMMARY_BACKGROUND
        if mode == AppMode.SCHEDULE:
            return SCHEDULE_BACKGROUND
        return BACKGROUND

    def _clear_screen(self, color: int) -> None:
        self.canvas.clear(color)
        self._text_cache.clear()
        self._text_boxes.clear()
        self._date_signature = None
        self._schedule_row_signatures.clear()
        self._background = color

    def _set_mode(
        self,
        mode: AppMode,
        now: datetime,
        until: Optional[datetime] = None,
        message: str = "",
    ) -> None:
        self.mode = mode
        self.mode_until = until
        self.message = message
        self._clear_screen(self._mode_background(mode))

    def _show_summary(self, now: datetime) -> None:
        if self.summary_seconds <= 0:
            self._set_mode(AppMode.NORMAL, now)
            return
        self._set_mode(
            AppMode.SUMMARY,
            now,
            until=now + timedelta(seconds=self.summary_seconds),
        )

    def _show_message(self, text: str, now: datetime, seconds: int = 2) -> None:
        self._set_mode(
            AppMode.MESSAGE,
            now,
            until=now + timedelta(seconds=seconds),
            message=text,
        )

    def _refresh_example_events(self, now: datetime) -> None:
        """Roll the example calendar forward when the date changes.

        The clock is expected to run for days at a time, so the example
        calendar cannot stay anchored to the day the process started.  Keep
        alarm switches for events that are still in the new two-day range by
        matching their stable keys.
        """
        if not self.events_are_examples:
            return
        if self.events and self.events[0].start.date() == now.date():
            return

        overrides = {
            event.key: event.alarm_enabled
            for event in self.events
            if event.alarm_enabled is not None
        }
        self.events = tuple(
            event.with_alarm(overrides[event.key])
            if event.key in overrides
            else event
            for event in example_events(now)
        )

    def _toggle_alarm_mode(self, now: datetime) -> None:
        """Turn alarm mode off or on without changing any event selection."""
        if self.alarm is None:
            return
        self.alarm.set_enabled(not self.alarm.enabled, now)
        self._set_mode(AppMode.NORMAL, now)

    def _enter_schedule(self, now: datetime) -> None:
        """Open the next-24-hours list with the next event selected."""
        self._refresh_example_events(now)
        self._schedule_events = events_in_window(self.events, now)
        self.schedule_index = 0
        self._set_mode(
            AppMode.SCHEDULE,
            now,
            until=now + timedelta(seconds=SCHEDULE_TIMEOUT_SECONDS),
        )

    def _exit_schedule(self, now: datetime) -> None:
        self._set_mode(AppMode.NORMAL, now)

    def _touch_schedule(self, now: datetime) -> None:
        """Restart the 15-second inactivity timer after a button press."""
        self.mode_until = now + timedelta(seconds=SCHEDULE_TIMEOUT_SECONDS)

    def _handle_schedule_button(self, button: Button, now: datetime) -> None:
        if button == Button.SCHEDULE:
            self._exit_schedule(now)
            return

        self._touch_schedule(now)
        if button == Button.SNOOZE:
            if self._schedule_events:
                self.schedule_index = (
                    self.schedule_index + 1
                ) % len(self._schedule_events)
            return

        if button == Button.TOGGLE:
            self._toggle_schedule_alarm()

    def _toggle_schedule_alarm(self) -> None:
        if not self._schedule_events:
            return

        index = min(self.schedule_index, len(self._schedule_events) - 1)
        selected = self._schedule_events[index]
        current = find_event(self.events, selected.key)
        if current is None:
            return

        automatic = auto_alarm_keys(self.events, self.settings)
        updated = current.with_alarm(
            not event_alarm_is_enabled(current, automatic)
        )
        schedule = list(self._schedule_events)
        schedule[index] = updated
        self._schedule_events = tuple(schedule)
        self.events = tuple(
            updated if event.key == selected.key else event for event in self.events
        )

    def _advance_mode(self, now: datetime) -> None:
        self._refresh_example_events(now)
        if self.alarm is not None:
            self.alarm.set_event_alarms(
                scheduled_event_alarms(self.events, self.settings, now)
            )
            self.alarm.update(now)
            if self.alarm.state == AlarmState.RINGING:
                if self.mode != AppMode.RINGING:
                    self._set_mode(AppMode.RINGING, now)
            elif self.mode == AppMode.RINGING:
                self._set_mode(AppMode.NORMAL, now)

        if (
            self.mode in (AppMode.SUMMARY, AppMode.MESSAGE, AppMode.SCHEDULE)
            and self.mode_until is not None
            and now >= self.mode_until
        ):
            self._set_mode(AppMode.NORMAL, now)

    # ------------------------------------------------------------------
    # Shared drawing helpers
    # ------------------------------------------------------------------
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

    def _draw_time(
        self,
        moment: datetime,
        y: int = TIME_Y,
        on_color: int = TIME_COLOR,
        off_color: int = BACKGROUND,
        colon_color: Optional[int] = None,
    ) -> None:
        positions, colon_x, seconds_positions = self._time_positions()
        for x, character in zip(positions, f"{moment.hour:02d}{moment.minute:02d}"):
            draw_seven_segment(
                self.canvas,
                x,
                y,
                DIGIT_WIDTH,
                DIGIT_HEIGHT,
                int(character),
                on_color,
                off_color,
                thickness=SEGMENT_THICKNESS,
            )

        for x, character in zip(seconds_positions, f"{moment.second:02d}"):
            draw_seven_segment(
                self.canvas,
                x,
                y + (SECONDS_Y - TIME_Y),
                SECONDS_DIGIT_WIDTH,
                SECONDS_DIGIT_HEIGHT,
                int(character),
                on_color,
                off_color,
                thickness=SECONDS_THICKNESS,
                gap=SECONDS_SEGMENT_GAP,
            )

        center_x = colon_x + COLON_WIDTH // 2
        for fraction in (0.32, 0.68):
            center_y = y + int(DIGIT_HEIGHT * fraction)
            self.canvas.fill_circle(
                center_x, center_y, COLON_RADIUS, colon_color or on_color
            )

    def _draw_date(self, moment: datetime, y: int = DATE_Y) -> None:
        """Draw the long date, shrinking it if the words are too wide."""
        text = format_date_words(moment)
        if self._date_signature == text and self._date_y == y:
            return

        if self._date_signature is not None:
            self.canvas.fill_rect(
                0,
                self._date_y - 2,
                self.canvas.width,
                GLYPH_HEIGHT * DATE_SCALE + 8,
                self._background,
            )

        for scale in (DATE_SCALE, DATE_FALLBACK_SCALE):
            width = text_width(text, scale)
            if width <= self.canvas.width - 2 * DATE_MARGIN:
                break

        x = (self.canvas.width - width) // 2
        self.canvas.draw_text(x, y, text, scale, DATE_COLOR)
        self._date_signature = text
        self._date_y = y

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
        background: Optional[int] = None,
    ) -> None:
        """Draw text only when it changes, erasing the previous text first."""
        erase_color = self._background if background is None else background
        signature = (text, scale, color, align, margin, center_x, erase_color)
        if self._text_cache.get(key) == signature:
            return

        previous_box = self._text_boxes.get(key)
        if previous_box is not None:
            self.canvas.fill_rect(*previous_box, erase_color)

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
            self.canvas.fill_rect(*previous_box, self._background)

    # ------------------------------------------------------------------
    # Normal clock screen
    # ------------------------------------------------------------------
    def _next_alarm_display(
        self, moment: datetime
    ) -> Optional[NextAlarmDisplay]:
        """Return the single next alarm shown at the bottom of the screen."""
        if (
            self.alarm is not None
            and self.alarm.state == AlarmState.SNOOZED
            and self.alarm.snooze_until is not None
        ):
            active = self.alarm.active_alarm
            detail = ""
            if active is not None:
                detail = active.label
                if (
                    active.event_start is not None
                    and active.event_end is not None
                ):
                    detail = (
                        f"{active.label} "
                        f"{active.event_start:%a %H:%M}-"
                        f"{active.event_end:%H:%M}"
                    ).upper()
            return NextAlarmDisplay(
                f"SNOOZED {format_clock_time(self.alarm.snooze_until)}",
                ALARM_COLOR,
                detail,
            )

        alarms = scheduled_event_alarms(
            self.events, self.settings, moment, future_only=True
        )
        if not alarms:
            return None

        next_alarm = alarms[0]
        detail = ""
        if (
            next_alarm.event_start is not None
            and next_alarm.event_end is not None
        ):
            detail = (
                f"{next_alarm.event_start:%a %H:%M}-"
                f"{next_alarm.event_end:%H:%M}"
            ).upper()
        return NextAlarmDisplay(
            f"{format_clock_time(next_alarm.at)}  {next_alarm.label}",
            SCHEDULE_ALARM_ON,
            detail,
        )

    def _draw_next_alarm(self, moment: datetime) -> None:
        panel_center = ALARMS_PANEL_X + ALARMS_PANEL_WIDTH // 2
        self._draw_cached_text(
            "alarms_label",
            "NEXT ALARM",
            ALARMS_LABEL_Y,
            2,
            LABEL_COLOR,
            center_x=panel_center,
        )

        display = self._next_alarm_display(moment)
        if display is None:
            self._draw_cached_text(
                "alarms_empty",
                "NO ALARM SCHEDULED",
                NEXT_ALARM_EMPTY_Y,
                2,
                MUTED_COLOR,
                center_x=panel_center,
            )
            self._hide_cached_text("next_alarm_headline")
            self._hide_cached_text("next_alarm_detail")
            return

        self._hide_cached_text("alarms_empty")
        max_width = ALARMS_PANEL_WIDTH - 40
        headline_scale = 4
        while (
            headline_scale > 3
            and text_width(display.headline, headline_scale) > max_width
        ):
            headline_scale -= 1
        self._draw_cached_text(
            "next_alarm_headline",
            display.headline,
            NEXT_ALARM_HEADLINE_Y,
            headline_scale,
            display.headline_color,
            center_x=panel_center,
        )

        if display.detail:
            detail_scale = 3
            while (
                detail_scale > 2
                and text_width(display.detail, detail_scale) > max_width
            ):
                detail_scale -= 1
            self._draw_cached_text(
                "next_alarm_detail",
                display.detail,
                NEXT_ALARM_DETAIL_Y,
                detail_scale,
                display.detail_color,
                center_x=panel_center,
            )
        else:
            self._hide_cached_text("next_alarm_detail")

    def _draw_panel_box(self, x: int, y: int, width: int, height: int) -> None:
        canvas = self.canvas
        canvas.fill_rect(x, y, width, 1, SEPARATOR)
        canvas.fill_rect(x, y + height - 1, width, 1, SEPARATOR)
        canvas.fill_rect(x, y, 1, height, SEPARATOR)
        canvas.fill_rect(x + width - 1, y, 1, height, SEPARATOR)

    def _draw_alarms_panel(self, moment: datetime) -> None:
        self._draw_panel_box(
            ALARMS_PANEL_X, PANEL_Y, ALARMS_PANEL_WIDTH, PANEL_HEIGHT
        )
        self.canvas.fill_rect(
            ALARMS_PANEL_X + 12,
            PANEL_DIVIDER_Y,
            ALARMS_PANEL_WIDTH - 24,
            1,
            SEPARATOR,
        )
        self._draw_next_alarm(moment)

    def _render_normal(self, moment: datetime) -> None:
        canvas = self.canvas
        alarms_off = self.alarm is not None and not self.alarm.enabled
        if alarms_off:
            self._draw_date(moment, DATE_ALARMS_OFF_Y)
            self._draw_time(moment, y=TIME_ALARMS_OFF_Y)
            return

        canvas.fill_rect((canvas.width - 80) // 2, 3, 80, 2, ACCENT)
        self._draw_date(moment)
        self._draw_time(moment)
        self._draw_alarms_panel(moment)

    # ------------------------------------------------------------------
    # Alarm ringing screen
    # ------------------------------------------------------------------
    def _render_ringing(self, moment: datetime) -> None:
        canvas = self.canvas
        width = canvas.width
        canvas.fill_rect(0, 0, width, 70, ALARM_BAND)
        canvas.fill_rect(0, 266, width, canvas.height - 266, ALARM_BAND)

        flash = int(moment.timestamp() * 2) % 2
        banner_color = ALARM_TEXT if flash == 0 else ALARM_TEXT_ALT
        self._draw_cached_text(
            "ring_banner",
            "ALARM",
            10,
            7,
            banner_color,
            center_x=width // 2,
            background=ALARM_BAND,
        )

        self._draw_time(
            moment,
            y=82,
            on_color=ALARM_TIME,
            off_color=ALARM_BACKGROUND,
            colon_color=ALARM_TIME,
        )

        active = self.alarm.active_alarm if self.alarm is not None else None
        label = active.label if active is not None else "EVENT ALARM"
        self._draw_cached_text(
            "ring_label",
            label[:18],
            226,
            3,
            ALARM_TEXT,
            center_x=width // 2,
            background=ALARM_BACKGROUND,
        )
        status = "ALARM SOUNDING"
        if active is not None and active.event_start is not None:
            status = f"STARTS {active.event_start:%H:%M}"
        self._draw_cached_text(
            "ring_status",
            status,
            252,
            2,
            ALARM_PROMPT,
            center_x=width // 2,
            background=ALARM_BACKGROUND,
        )
        snooze_minutes = (
            self.alarm.settings.snooze_minutes
            if self.alarm is not None
            else self.settings.snooze_minutes
        )
        self._draw_cached_text(
            "ring_snooze",
            f"SNOOZE RED - {snooze_minutes} MIN",
            274,
            2,
            ALARM_TEXT_ALT,
            center_x=width // 2,
            background=ALARM_BAND,
        )
        self._draw_cached_text(
            "ring_dismiss",
            "DISMISS: GREEN",
            296,
            2,
            BUTTON_GREEN,
            center_x=width // 2,
            background=ALARM_BAND,
        )

    # ------------------------------------------------------------------
    # Post-dismiss summary screen
    # ------------------------------------------------------------------
    def _render_summary(self, moment: datetime) -> None:
        canvas = self.canvas
        width = canvas.width
        canvas.fill_rect((width - 120) // 2, 8, 120, 2, SUMMARY_ACCENT)

        self._draw_cached_text(
            "summary_greeting",
            greeting(moment),
            22,
            4,
            SUMMARY_ACCENT,
            center_x=width // 2,
            background=SUMMARY_BACKGROUND,
        )
        self._draw_cached_text(
            "summary_date",
            format_date_words(moment).upper(),
            62,
            2,
            SUMMARY_TEXT,
            center_x=width // 2,
            background=SUMMARY_BACKGROUND,
        )
        canvas.fill_rect(24, 88, width - 48, 1, SEPARATOR)
        self._draw_cached_text(
            "summary_events_label",
            "TODAY'S EVENTS",
            100,
            2,
            SUMMARY_ACCENT,
            center_x=width // 2,
            background=SUMMARY_BACKGROUND,
        )

        today_events = tuple(
            event for event in self.events if event.start.date() == moment.date()
        )
        if not today_events:
            self._draw_cached_text(
                "summary_no_events",
                "NO EVENTS TODAY",
                150,
                3,
                SUMMARY_MUTED,
                center_x=width // 2,
                background=SUMMARY_BACKGROUND,
            )
        else:
            for index, event in enumerate(today_events[:4]):
                y = 134 + index * 36
                self._draw_cached_text(
                    f"summary_event_name_{index}",
                    event.name[:9],
                    y,
                    2,
                    SUMMARY_TEXT,
                    align="left",
                    margin=28,
                    background=SUMMARY_BACKGROUND,
                )
                self._draw_cached_text(
                    f"summary_event_time_{index}",
                    f"{event.start:%H:%M} - {event.end:%H:%M}",
                    y,
                    2,
                    SUMMARY_ACCENT,
                    align="left",
                    margin=270,
                    background=SUMMARY_BACKGROUND,
                )
            if len(today_events) > 4:
                self._draw_cached_text(
                    "summary_more",
                    f"+{len(today_events) - 4} MORE",
                    276,
                    2,
                    SUMMARY_MUTED,
                    center_x=width // 2,
                    background=SUMMARY_BACKGROUND,
                )

        self._draw_cached_text(
            "summary_footer",
            "ALARM DISMISSED - BACK TO CLOCK",
            292,
            2,
            SUMMARY_MUTED,
            center_x=width // 2,
            background=SUMMARY_BACKGROUND,
        )
        if self.events_are_examples:
            self._draw_cached_text(
                "summary_example",
                "EXAMPLE CALENDAR DATA",
                310,
                1,
                SUMMARY_MUTED,
                center_x=width // 2,
                background=SUMMARY_BACKGROUND,
            )
        else:
            self._hide_cached_text("summary_example")

    # ------------------------------------------------------------------
    # Manual schedule screen
    # ------------------------------------------------------------------
    def _schedule_row_y(self, slot: int) -> int:
        return SCHEDULE_ROWS_Y + slot * SCHEDULE_ROW_HEIGHT

    def _clear_schedule_row(self, slot: int) -> None:
        if slot not in self._schedule_row_signatures:
            return
        self.canvas.fill_rect(
            SCHEDULE_ROW_X,
            self._schedule_row_y(slot),
            SCHEDULE_ROW_WIDTH,
            SCHEDULE_ROW_HEIGHT - 2,
            SCHEDULE_BACKGROUND,
        )
        self._schedule_row_signatures.pop(slot, None)

    def _draw_schedule_row(
        self,
        slot: int,
        event: Event,
        selected: bool,
        alarm_on: bool,
    ) -> None:
        y = self._schedule_row_y(slot)
        row_height = SCHEDULE_ROW_HEIGHT - 2
        self.canvas.fill_rect(
            SCHEDULE_ROW_X,
            y,
            SCHEDULE_ROW_WIDTH,
            row_height,
            SCHEDULE_BACKGROUND,
        )

        time_text = f"{event.start:%a %H:%M}-{event.end:%H:%M}"
        name_text = event.name.upper()[:20]
        if selected:
            text_end = max(
                SCHEDULE_TIME_X + text_width(time_text, 2),
                SCHEDULE_NAME_X + text_width(name_text, 2),
            )
            highlight_width = min(
                SCHEDULE_ROW_WIDTH,
                text_end + 10 - SCHEDULE_ROW_X,
            )
            self.canvas.fill_rect(
                SCHEDULE_ROW_X,
                y,
                highlight_width,
                row_height,
                SCHEDULE_SELECTED_BG,
            )
            self.canvas.fill_rect(
                SCHEDULE_ROW_X, y, 4, row_height, SCHEDULE_ACCENT
            )

        if alarm_on:
            event_color = SCHEDULE_ALARM_ON
        elif selected:
            event_color = SCHEDULE_TEXT
        else:
            event_color = SCHEDULE_MUTED

        self.canvas.draw_text(
            SCHEDULE_TIME_X,
            y + 10,
            time_text,
            2,
            event_color,
        )
        self.canvas.draw_text(
            SCHEDULE_NAME_X,
            y + 10,
            name_text,
            2,
            event_color,
        )

    def _render_schedule_rows(self, moment: datetime) -> None:
        count = len(self._schedule_events)
        if count == 0:
            for slot in range(SCHEDULE_ROW_COUNT):
                self._clear_schedule_row(slot)
            self._draw_cached_text(
                "schedule_empty_title",
                "NO EVENTS",
                120,
                4,
                SCHEDULE_TEXT,
                center_x=self.canvas.width // 2,
                background=SCHEDULE_BACKGROUND,
            )
            self._draw_cached_text(
                "schedule_empty_note",
                "IN THE NEXT 24 HOURS",
                160,
                2,
                SCHEDULE_MUTED,
                center_x=self.canvas.width // 2,
                background=SCHEDULE_BACKGROUND,
            )
            self._draw_cached_text(
                "schedule_empty_hint",
                "BLUE TO EXIT",
                190,
                2,
                BUTTON_BLUE,
                center_x=self.canvas.width // 2,
                background=SCHEDULE_BACKGROUND,
            )
            return

        self._hide_cached_text("schedule_empty_title")
        self._hide_cached_text("schedule_empty_note")
        self._hide_cached_text("schedule_empty_hint")

        if count <= SCHEDULE_ROW_COUNT:
            window_start = 0
        else:
            half = SCHEDULE_ROW_COUNT // 2
            window_start = max(
                0,
                min(self.schedule_index - half, count - SCHEDULE_ROW_COUNT),
            )

        automatic = auto_alarm_keys(self.events, self.settings)
        for slot in range(SCHEDULE_ROW_COUNT):
            index = window_start + slot
            if index >= count:
                self._clear_schedule_row(slot)
                continue

            event = self._schedule_events[index]
            selected = index == self.schedule_index
            alarm_on = event_alarm_is_enabled(event, automatic)
            signature = (
                event.key,
                alarm_on,
                selected,
                moment.date(),
            )
            if self._schedule_row_signatures.get(slot) == signature:
                continue
            self._draw_schedule_row(slot, event, selected, alarm_on)
            self._schedule_row_signatures[slot] = signature

    def _render_schedule_footer(self) -> None:
        hints = (
            ("RED NEXT", BUTTON_RED),
            ("GREEN TOGGLE", BUTTON_GREEN),
            ("BLUE EXIT", BUTTON_BLUE),
        )
        gap = 18
        total = sum(text_width(text, 2) for text, _color in hints)
        total += gap * (len(hints) - 1)
        x = (self.canvas.width - total) // 2
        for index, (text, color) in enumerate(hints):
            self._draw_cached_text(
                f"schedule_footer_{index}",
                text,
                SCHEDULE_FOOTER_Y,
                2,
                color,
                align="left",
                margin=x,
                background=SCHEDULE_BACKGROUND,
            )
            x += text_width(text, 2) + gap

    def _render_schedule(self, moment: datetime) -> None:
        canvas = self.canvas
        canvas.fill_rect((canvas.width - 160) // 2, 3, 160, 2, SCHEDULE_ACCENT)
        self._draw_cached_text(
            "schedule_title",
            "MANUAL SCHEDULE",
            SCHEDULE_TITLE_Y,
            3,
            SCHEDULE_ACCENT,
            align="left",
            margin=16,
            background=SCHEDULE_BACKGROUND,
        )
        self._draw_cached_text(
            "schedule_window",
            "NEXT 24 HOURS",
            SCHEDULE_SUBHEADER_Y,
            2,
            SCHEDULE_MUTED,
            align="left",
            margin=16,
            background=SCHEDULE_BACKGROUND,
        )

        count = len(self._schedule_events)
        if count:
            self._draw_cached_text(
                "schedule_position",
                f"EVENT {self.schedule_index + 1} OF {count}",
                10,
                2,
                SCHEDULE_MUTED,
                align="right",
                margin=16,
                background=SCHEDULE_BACKGROUND,
            )
        else:
            self._hide_cached_text("schedule_position")

        remaining = 0
        if self.mode_until is not None:
            remaining = max(
                0, math.ceil((self.mode_until - moment).total_seconds())
            )
        self._draw_cached_text(
            "schedule_countdown",
            f"AUTO-EXIT {remaining:02d}S",
            SCHEDULE_SUBHEADER_Y,
            2,
            SCHEDULE_MUTED,
            align="right",
            margin=16,
            background=SCHEDULE_BACKGROUND,
        )

        canvas.fill_rect(
            16, SCHEDULE_DIVIDER_Y, canvas.width - 32, 1, SEPARATOR
        )
        self._render_schedule_rows(moment)
        self._render_schedule_footer()

    # ------------------------------------------------------------------
    # Short confirmation message
    # ------------------------------------------------------------------
    def _render_message(self, _moment: datetime) -> None:
        canvas = self.canvas
        canvas.fill_rect((canvas.width - 80) // 2, 3, 80, 2, ACCENT)
        scale = 4
        while scale > 2 and text_width(self.message, scale) > canvas.width - 40:
            scale -= 1
        self._draw_cached_text(
            "message_text",
            self.message,
            120,
            scale,
            TIME_COLOR,
            center_x=canvas.width // 2,
        )
        self._draw_cached_text(
            "message_footer",
            "RETURNING TO CLOCK",
            220,
            2,
            MUTED_COLOR,
            center_x=canvas.width // 2,
        )

    # ------------------------------------------------------------------
    # Public rendering and controls
    # ------------------------------------------------------------------
    def render(self, moment: Optional[datetime] = None) -> Canvas:
        """Render one complete frame into the canvas."""
        if moment is None:
            moment = self.clock.now()

        self._advance_mode(moment)

        if self.mode == AppMode.RINGING:
            self._render_ringing(moment)
        elif self.mode == AppMode.SUMMARY:
            self._render_summary(moment)
        elif self.mode == AppMode.MESSAGE:
            self._render_message(moment)
        elif self.mode == AppMode.SCHEDULE:
            self._render_schedule(moment)
        else:
            self._render_normal(moment)
        return self.canvas

    def preview_ringing(self, moment: Optional[datetime] = None) -> Canvas:
        """Render the alarm screen without running the scheduler."""
        if moment is None:
            moment = self.clock.now()
        self._set_mode(AppMode.RINGING, moment)
        self._render_ringing(moment)
        return self.canvas

    def preview_summary(self, moment: Optional[datetime] = None) -> Canvas:
        """Render the post-dismiss summary without running the scheduler."""
        if moment is None:
            moment = self.clock.now()
        self._set_mode(AppMode.SUMMARY, moment)
        self._render_summary(moment)
        return self.canvas

    def preview_schedule(self, moment: Optional[datetime] = None) -> Canvas:
        """Render manual schedule mode without waiting for a button press."""
        if moment is None:
            moment = self.clock.now()
        self._enter_schedule(moment)
        self._render_schedule(moment)
        return self.canvas

    def handle_button(self, button: Button, now: Optional[datetime] = None) -> None:
        """Apply a debounced button press to the alarm state and screen."""
        if now is None:
            now = self.clock.now()
        self._advance_mode(now)

        if self.mode == AppMode.RINGING:
            if button == Button.SNOOZE and self.alarm is not None:
                if self.alarm.snooze(now):
                    until = self.alarm.snooze_until
                    text = (
                        f"SNOOZED UNTIL {format_clock_time(until)}"
                        if until is not None
                        else "SNOOZED"
                    )
                    self._show_message(text, now, 3)
            elif button == Button.TOGGLE and self.alarm is not None:
                self.alarm.dismiss(now)
                self._show_summary(now)
            # Blue is deliberately ignored while the alarm is sounding.
            return

        if self.mode == AppMode.SCHEDULE:
            self._handle_schedule_button(button, now)
            return

        if self.mode != AppMode.NORMAL:
            return

        if button == Button.SCHEDULE:
            self._enter_schedule(now)
        elif button == Button.TOGGLE:
            self._toggle_alarm_mode(now)
        # Red snooze does nothing while no alarm is sounding.

    def _render_key(self, moment: datetime) -> tuple[object, ...]:
        flash = int(moment.timestamp() * 2) % 2 if self.mode == AppMode.RINGING else 0
        return (
            self.mode,
            moment.strftime("%Y%m%d%H%M%S"),
            flash,
            self.message,
            self.schedule_index,
            len(self._schedule_events),
            tuple(event.alarm_enabled for event in self._schedule_events),
            self.alarm.enabled if self.alarm is not None else True,
        )

    def present(self) -> None:
        if self.framebuffer is not None:
            self.framebuffer.present(self.canvas)
        else:
            self.canvas.clear_dirty()

    def run(self, max_frames: Optional[int] = None) -> None:
        """Update the display until interrupted or ``max_frames`` is reached."""
        frames = 0
        last_key: Optional[tuple[object, ...]] = None
        poll_interval = max(0.005, self.settings.buttons.poll_ms / 1000)
        try:
            while max_frames is None or frames < max_frames:
                now = self.clock.now()

                if self.buttons is not None:
                    for button in self.buttons.poll():
                        self.handle_button(button, now)

                key = self._render_key(now)
                force_frame = max_frames is not None
                if key != last_key or force_frame:
                    self.render(now)
                    self.present()
                    frames += 1
                    last_key = key
                    if max_frames is not None and frames >= max_frames:
                        break
                    if force_frame:
                        time_module.sleep(sleep_delay(now))
                        continue

                time_module.sleep(poll_interval)
        except KeyboardInterrupt:
            pass

    def close(self) -> None:
        if self.buttons is not None:
            self.buttons.close()
        if self.alarm is not None:
            self.alarm.close()
