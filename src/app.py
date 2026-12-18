"""The clock screen: layout, rendering, and the update loop."""

from __future__ import annotations

import logging
import math
import queue
import signal
import threading
import time as time_module
from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta
from enum import Enum
from typing import Optional, Sequence

from .alarm import AlarmController, AlarmState
from .backlight import (
    Backlight,
    BacklightError,
    BacklightSchedule,
    brightness_for_time,
)
from .buttons import Button, ButtonError, ButtonPoller, open_button_reader
from .calendar_sync import CalendarSync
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
    panel_color,
)
from .event_filter import auto_alarm_keys, event_alarm_is_enabled
from .events import Event, events_in_window, find_event
from .font import GLYPH_HEIGHT, text_height, text_width, truncate_text
from .scheduler import scheduled_default_alarm, scheduled_event_alarms
from .settings import (
    CalendarSetting,
    Settings,
    DefaultAlarmSetting,
    save_settings,
)

LOG = logging.getLogger(__name__)

# The clock is drawn in landscape: 480x320 logical pixels.  The native panel is
# 320x480, so FramebufferDevice rotates the finished canvas by 90 or 270
# degrees, depending on how the panel is mounted.
BACKGROUND = panel_color(0, 0, 0)
ACCENT = panel_color(0, 200, 170)
DATE_COLOR = panel_color(120, 190, 220)
TIME_COLOR = panel_color(235, 245, 255)
COLON_COLOR = TIME_COLOR
SEPARATOR = panel_color(30, 44, 58)
LABEL_COLOR = panel_color(100, 125, 145)
MUTED_COLOR = panel_color(82, 102, 118)
ALARM_COLOR = panel_color(255, 190, 80)

# The ringing screen deliberately breaks the normal colour scheme: deep red
# with a bright banner so the alarm is recognisable from across a room.
ALARM_BACKGROUND = panel_color(86, 0, 0)
ALARM_BAND = panel_color(196, 18, 18)
ALARM_TIME = panel_color(255, 255, 255)
ALARM_TEXT = panel_color(255, 238, 158)
ALARM_TEXT_ALT = panel_color(255, 255, 255)
ALARM_PROMPT = panel_color(255, 214, 184)
BUTTON_RED = panel_color(255, 64, 64)
BUTTON_GREEN = panel_color(64, 240, 104)
BUTTON_BLUE = panel_color(72, 152, 255)

BUTTON_LOG_LABELS = {
    Button.SNOOZE: "[RED] SNOOZE (default alarm / snooze)",
    Button.TOGGLE: "[GREEN] TOGGLE (alarm mode / selected alarm)",
    Button.SCHEDULE: "[BLUE] SCHEDULE (manual selection)",
}

SUMMARY_BACKGROUND = panel_color(0, 20, 26)
SUMMARY_ACCENT = panel_color(90, 230, 190)
SUMMARY_TEXT = panel_color(216, 240, 246)
SUMMARY_MUTED = panel_color(105, 145, 160)

# Manual schedule mode.  It is a full-screen list so every event in the next
# 24 hours gets a row and the selected event is marked with an arrow.
SCHEDULE_BACKGROUND = panel_color(0, 20, 26)
SCHEDULE_ACCENT = panel_color(90, 230, 190)
SCHEDULE_TEXT = panel_color(216, 240, 246)
SCHEDULE_MUTED = panel_color(105, 145, 160)
SCHEDULE_ALARM_ON = panel_color(112, 235, 148)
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
SCHEDULE_EVENT_COUNT = SCHEDULE_ROW_COUNT - 1
SCHEDULE_ROW_X = 10
SCHEDULE_ROW_WIDTH = 460
SCHEDULE_TIME_X = 24
SCHEDULE_NAME_GAP = 18
SCHEDULE_ARROW = "<"
SCHEDULE_ARROW_SCALE = 3
SCHEDULE_FOOTER_Y = 294

MANUAL_ALARM_TIMEOUT_SECONDS = 15


@dataclass(frozen=True)
class NextAlarmDisplay:
    """The single alarm shown at the bottom of the main clock screen."""

    headline: str
    headline_color: int
    detail: str = ""
    detail_color: int = TIME_COLOR
    time_text: str = ""
    name_text: str = ""


class AppMode(str, Enum):
    NORMAL = "normal"
    RINGING = "ringing"
    SUMMARY = "summary"
    MESSAGE = "message"
    SCHEDULE = "schedule"
    MANUAL_ALARM = "manual_alarm"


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
        settings_path: Optional[str] = None,
        calendar_sync: Optional[CalendarSync] = None,
        backlight: Optional[Backlight] = None,
        width: int = 480,
        height: int = 320,
    ):
        self.framebuffer = framebuffer
        self.settings = settings or Settings()
        self.settings_path = settings_path
        self.calendar_sync = calendar_sync
        self.backlight = backlight
        self._backlight_schedule = BacklightSchedule(
            brightness=self.settings.backlight.brightness,
            night_brightness=self.settings.backlight.night_brightness,
            night_start=self.settings.backlight.night_start,
            night_end=self.settings.backlight.night_end,
        )
        self._backlight_boost_until: Optional[datetime] = None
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
        self.events: tuple[Event, ...] = (
            tuple(events) if events is not None else ()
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
        self.manual_digits = [0, 0, 0, 0]
        self.manual_digit = 0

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

    def _default_mode_timeout(self, mode: AppMode) -> Optional[int]:
        """Fallback timeouts so a transient screen cannot lock the UI."""
        if mode == AppMode.SUMMARY:
            return max(1, self.summary_seconds)
        if mode == AppMode.MESSAGE:
            return 2
        if mode == AppMode.SCHEDULE:
            return SCHEDULE_TIMEOUT_SECONDS
        if mode == AppMode.MANUAL_ALARM:
            return MANUAL_ALARM_TIMEOUT_SECONDS
        return None

    def _set_mode(
        self,
        mode: AppMode,
        now: datetime,
        until: Optional[datetime] = None,
        message: str = "",
    ) -> None:
        if until is None:
            timeout = self._default_mode_timeout(mode)
            if timeout is not None:
                until = now + timedelta(seconds=timeout)
        if mode != self.mode:
            LOG.info("Screen mode: %s", mode.name)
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

    def _apply_calendar_events(self, events: Sequence[Event]) -> None:
        """Replace calendar events while preserving manual alarm overrides."""
        allowed = {
            calendar.event_type
            for calendar in self.settings.calendars
            if calendar.event_type is not None
        }
        overrides = {
            event.key: event.alarm_enabled
            for event in self.events
            if event.alarm_enabled is not None
        }
        self.events = tuple(
            event.with_alarm(overrides[event.key])
            if event.key in overrides
            else event
            for event in events
            if event.event_type in allowed
        )

    def _default_alarm_setting(self) -> DefaultAlarmSetting:
        if self.alarm is not None:
            return self.alarm.default_alarm
        return self.settings.default_alarm

    def _set_default_alarm(
        self,
        *,
        at: Optional[time] = None,
        enabled: Optional[bool] = None,
        now: Optional[datetime] = None,
    ) -> None:
        if self.alarm is not None:
            self.alarm.set_default_alarm(at=at, enabled=enabled, now=now)
            self.settings = self.alarm.settings
        else:
            changes = {}
            if at is not None:
                changes["at"] = at
            if enabled is not None:
                changes["enabled"] = enabled
            updated = replace(self._default_alarm_setting(), **changes)
            self.settings = replace(self.settings, default_alarm=updated)

        if self.settings_path is None:
            return
        try:
            save_settings(self.settings, self.settings_path)
        except OSError as error:
            LOG.warning("Could not save settings: %s", error)

    def _enter_manual_alarm(self, now: datetime) -> None:
        default = self._default_alarm_setting()
        self.manual_digits = [
            default.at.hour // 10,
            default.at.hour % 10,
            default.at.minute // 10,
            default.at.minute % 10,
        ]
        self.manual_digit = 0
        self._set_mode(
            AppMode.MANUAL_ALARM,
            now,
            until=now
            + timedelta(seconds=MANUAL_ALARM_TIMEOUT_SECONDS),
        )

    def _manual_time(self) -> time:
        hour = self.manual_digits[0] * 10 + self.manual_digits[1]
        minute = self.manual_digits[2] * 10 + self.manual_digits[3]
        return time(hour, minute)

    def _manual_digit_max(self, index: int) -> int:
        if index == 0:
            return 2
        if index == 1:
            return 3 if self.manual_digits[0] == 2 else 9
        if index == 2:
            return 5
        return 9

    def _cycle_manual_digit(self, now: datetime) -> None:
        index = self.manual_digit
        maximum = self._manual_digit_max(index)
        self.manual_digits[index] = (self.manual_digits[index] + 1) % (
            maximum + 1
        )
        if index == 0 and self.manual_digits[0] == 2:
            self.manual_digits[1] = min(self.manual_digits[1], 3)
        self.mode_until = now + timedelta(
            seconds=MANUAL_ALARM_TIMEOUT_SECONDS
        )
        self._set_default_alarm(
            at=self._manual_time(), enabled=True, now=now
        )

    def _advance_manual_digit(self, now: datetime) -> None:
        self.manual_digit = (self.manual_digit + 1) % 4
        self.mode_until = now + timedelta(
            seconds=MANUAL_ALARM_TIMEOUT_SECONDS
        )

    def _render_manual_alarm(self, moment: datetime) -> None:
        canvas = self.canvas
        canvas.fill_rect((canvas.width - 160) // 2, 3, 160, 2, ACCENT)
        self._draw_cached_text(
            "manual_title",
            "DEFAULT ALARM",
            SCHEDULE_TITLE_Y,
            3,
            ACCENT,
            align="left",
            margin=16,
        )
        remaining = 0
        if self.mode_until is not None:
            remaining = max(
                0, math.ceil((self.mode_until - moment).total_seconds())
            )
        self._draw_cached_text(
            "manual_countdown",
            f"AUTO-EXIT {remaining:02d}S",
            10,
            2,
            LABEL_COLOR,
            align="right",
            margin=16,
        )
        canvas.fill_rect(
            16, SCHEDULE_DIVIDER_Y, canvas.width - 32, 1, SEPARATOR
        )

        total = 4 * DIGIT_WIDTH + 4 * DIGIT_GAP + COLON_WIDTH
        x = (canvas.width - total) // 2
        y = (
            SCHEDULE_DIVIDER_Y
            + (
                SCHEDULE_FOOTER_Y
                - SCHEDULE_DIVIDER_Y
                - DIGIT_HEIGHT
            )
            // 2
        )
        positions = [x, x + DIGIT_WIDTH + DIGIT_GAP]
        colon_x = positions[1] + DIGIT_WIDTH + DIGIT_GAP
        positions.append(colon_x + COLON_WIDTH + DIGIT_GAP)
        positions.append(positions[2] + DIGIT_WIDTH + DIGIT_GAP)

        blink_off = moment.microsecond >= 900_000
        digits = (
            f"{self.manual_digits[0]}{self.manual_digits[1]}"
            f"{self.manual_digits[2]}{self.manual_digits[3]}"
        )
        for index, (digit_x, character) in enumerate(zip(positions, digits)):
            on_color = TIME_COLOR
            if index == self.manual_digit and blink_off:
                on_color = BACKGROUND
            draw_seven_segment(
                canvas,
                digit_x,
                y,
                DIGIT_WIDTH,
                DIGIT_HEIGHT,
                int(character),
                on_color,
                BACKGROUND,
                thickness=SEGMENT_THICKNESS,
            )

        center_x = colon_x + COLON_WIDTH // 2
        for fraction in (0.32, 0.68):
            canvas.fill_circle(
                center_x,
                y + int(DIGIT_HEIGHT * fraction),
                COLON_RADIUS,
                TIME_COLOR,
            )

        self._render_footer_hints(
            "manual_footer",
            (
                ("RED EXIT", BUTTON_RED),
                ("BLUE CHANGE", BUTTON_BLUE),
                ("GREEN NEXT", BUTTON_GREEN),
            ),
            BACKGROUND,
        )

    def _toggle_alarm_mode(self, now: datetime) -> None:
        """Turn alarm mode off or on without changing any event selection."""
        if self.alarm is None:
            return
        self.alarm.set_enabled(not self.alarm.enabled, now)
        self._set_mode(AppMode.NORMAL, now)

    def _enter_schedule(self, now: datetime) -> None:
        """Open a list of the next six events with the first one selected."""
        self._schedule_events = events_in_window(self.events, now)[
            :SCHEDULE_EVENT_COUNT
        ]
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
        row_count = 1 + len(self._schedule_events)
        if button == Button.SNOOZE:
            self.schedule_index = (self.schedule_index + 1) % row_count
            return

        if button == Button.TOGGLE:
            self._toggle_schedule_alarm(now)

    def _toggle_schedule_alarm(self, now: datetime) -> None:
        if self.schedule_index == 0:
            default = self._default_alarm_setting()
            self._set_default_alarm(
                enabled=not default.enabled, now=now
            )
            return

        index = self.schedule_index - 1
        if not 0 <= index < len(self._schedule_events):
            return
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
        if self.calendar_sync is not None:
            update = self.calendar_sync.take_update()
            if update is not None:
                self._apply_calendar_events(update)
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
            self.mode
            in (
                AppMode.SUMMARY,
                AppMode.MESSAGE,
                AppMode.SCHEDULE,
                AppMode.MANUAL_ALARM,
            )
            and self.mode_until is not None
            and now >= self.mode_until
        ):
            self._set_mode(AppMode.NORMAL, now)

        if (
            self.mode not in (AppMode.NORMAL, AppMode.RINGING)
            and self.mode_until is None
        ):
            LOG.warning(
                "Screen mode %s has no timeout; returning to the clock",
                self.mode.name,
            )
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
                text_height(DATE_SCALE, self.settings.font) + 8,
                self._background,
            )

        for scale in (DATE_SCALE, DATE_FALLBACK_SCALE):
            width = text_width(text, scale, self.settings.font)
            if width <= self.canvas.width - 2 * DATE_MARGIN:
                break

        x = (self.canvas.width - width) // 2
        self.canvas.draw_text(x, y, text, scale, DATE_COLOR, font=self.settings.font)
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
        signature = (
            text,
            scale,
            color,
            align,
            margin,
            center_x,
            erase_color,
            self.settings.font,
        )
        if self._text_cache.get(key) == signature:
            return

        previous_box = self._text_boxes.get(key)
        if previous_box is not None:
            self.canvas.fill_rect(*previous_box, erase_color)

        width = text_width(text, scale, self.settings.font)
        height = text_height(scale, self.settings.font)
        if align == "center":
            anchor = self.canvas.width // 2 if center_x is None else center_x
            x = anchor - width // 2
        elif align == "right":
            x = self.canvas.width - margin - width
        elif align == "left":
            x = margin
        else:
            raise ValueError(f"Unknown text alignment: {align}")

        self.canvas.draw_text(x, y, text, scale, color, font=self.settings.font)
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
                time_text=f"SNOOZED {format_clock_time(self.alarm.snooze_until)}",
            )

        alarms = list(
            scheduled_event_alarms(
                self.events, self.settings, moment, future_only=True
            )
        )
        default = scheduled_default_alarm(self.settings, moment)
        if default is not None:
            alarms.append(default)
        if not alarms:
            return None

        next_alarm = min(alarms, key=lambda alarm: alarm.at)
        detail = ""
        if (
            next_alarm.event_start is not None
            and next_alarm.event_end is not None
        ):
            detail = (
                f"{next_alarm.event_start:%a %H:%M}-"
                f"{next_alarm.event_end:%H:%M}"
            ).upper()
        label = "DEFAULT" if next_alarm.is_default else next_alarm.label
        time_text = format_clock_time(next_alarm.at)
        return NextAlarmDisplay(
            f"{time_text}  {label}",
            SCHEDULE_ALARM_ON,
            detail,
            time_text=time_text,
            name_text=label,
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
            self._hide_cached_text("next_alarm_time")
            self._hide_cached_text("next_alarm_name")
            return

        self._hide_cached_text("alarms_empty")
        max_width = ALARMS_PANEL_WIDTH - 40
        headline_scale = 4
        while (
            headline_scale > 3
            and text_width(display.headline, headline_scale, self.settings.font) > max_width
        ):
            headline_scale -= 1

        if (
            text_width(display.headline, headline_scale, self.settings.font) <= max_width
            or not display.name_text
        ):
            self._hide_cached_text("next_alarm_time")
            self._hide_cached_text("next_alarm_name")
            self._draw_cached_text(
                "next_alarm_headline",
                display.headline,
                NEXT_ALARM_HEADLINE_Y,
                headline_scale,
                display.headline_color,
                center_x=panel_center,
            )
        else:
            self._hide_cached_text("next_alarm_headline")
            split_scale = 3
            left = ALARMS_PANEL_X + 20
            right = ALARMS_PANEL_X + ALARMS_PANEL_WIDTH - 20
            self._draw_cached_text(
                "next_alarm_time",
                display.time_text,
                NEXT_ALARM_HEADLINE_Y,
                split_scale,
                display.headline_color,
                align="left",
                margin=left,
            )
            name_x = (
                left + text_width(display.time_text, split_scale, self.settings.font) + 18
            )
            self._draw_cached_text(
                "next_alarm_name",
                truncate_text(
                    display.name_text,
                    max(1, right - name_x),
                    split_scale,
                    self.settings.font,
                ),
                NEXT_ALARM_HEADLINE_Y,
                split_scale,
                display.headline_color,
                align="left",
                margin=name_x,
            )

        if display.detail:
            detail_scale = 3
            while (
                detail_scale > 2
                and text_width(display.detail, detail_scale, self.settings.font) > max_width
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
            truncate_text(label, width - 40, 3, self.settings.font),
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
            "DISMISS: GREEN OR BLUE",
            296,
            2,
            ALARM_TEXT,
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
            "UPCOMING EVENTS",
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
                    truncate_text(event.name, 224, 2, self.settings.font),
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
        time_text: str,
        display_name: str,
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

        event_color = SCHEDULE_ALARM_ON if alarm_on else SCHEDULE_MUTED
        name_x = (
            SCHEDULE_TIME_X
            + text_width(time_text, 2, self.settings.font)
            + SCHEDULE_NAME_GAP
        )

        self.canvas.draw_text(
            SCHEDULE_TIME_X,
            y + 10,
            time_text,
            2,
            event_color,
            font=self.settings.font,
        )
        self.canvas.draw_text(
            name_x,
            y + 10,
            display_name,
            2,
            event_color,
            font=self.settings.font,
        )

        if selected:
            arrow_y = y + (
                row_height - text_height(SCHEDULE_ARROW_SCALE, self.settings.font)
            ) // 2
            arrow_x = name_x + text_width(display_name, 2, self.settings.font) + 8
            self.canvas.draw_text(
                arrow_x,
                arrow_y,
                SCHEDULE_ARROW,
                SCHEDULE_ARROW_SCALE,
                SCHEDULE_ACCENT,
                font=self.settings.font,
            )

    def _render_schedule_rows(self, moment: datetime) -> None:
        automatic = auto_alarm_keys(self.events, self.settings)
        default = self._default_alarm_setting()
        rows: list[tuple[tuple[object, ...], str, str, bool]] = [
            (
                ("default", default.at, default.enabled),
                default.at.strftime("%H:%M"),
                "DEFAULT ALARM",
                default.enabled,
            )
        ]
        for event in self._schedule_events:
            rows.append(
                (
                    (event.key, event_alarm_is_enabled(event, automatic)),
                    f"{event.start:%a %H:%M}-{event.end:%H:%M}",
                    event.name.upper(),
                    event_alarm_is_enabled(event, automatic),
                )
            )

        for slot in range(SCHEDULE_ROW_COUNT):
            if slot >= len(rows):
                self._clear_schedule_row(slot)
                continue
            key, time_text, name_text, alarm_on = rows[slot]
            selected = slot == self.schedule_index
            name_x = (
                SCHEDULE_TIME_X
                + text_width(time_text, 2, self.settings.font)
                + SCHEDULE_NAME_GAP
            )
            arrow_width = (
                text_width(SCHEDULE_ARROW, SCHEDULE_ARROW_SCALE, self.settings.font) + 8
                if selected
                else 0
            )
            name_width = max(
                1,
                SCHEDULE_ROW_X
                + SCHEDULE_ROW_WIDTH
                - 12
                - name_x
                - arrow_width,
            )
            display_name = truncate_text(name_text, name_width, 2, self.settings.font)
            signature = (
                key,
                alarm_on,
                selected,
                moment.date(),
                time_text,
                display_name,
            )
            if self._schedule_row_signatures.get(slot) == signature:
                continue
            self._draw_schedule_row(
                slot,
                time_text,
                display_name,
                selected,
                alarm_on,
            )
            self._schedule_row_signatures[slot] = signature

    def _render_footer_hints(
        self,
        prefix: str,
        hints: tuple[tuple[str, int], ...],
        background: int,
    ) -> None:
        gap = 18
        total = sum(text_width(text, 2, self.settings.font) for text, _color in hints)
        total += gap * (len(hints) - 1)
        x = (self.canvas.width - total) // 2
        for index, (text, color) in enumerate(hints):
            self._draw_cached_text(
                f"{prefix}_{index}",
                text,
                SCHEDULE_FOOTER_Y,
                2,
                color,
                align="left",
                margin=x,
                background=background,
            )
            x += text_width(text, 2, self.settings.font) + gap

    def _render_schedule_footer(self) -> None:
        self._render_footer_hints(
            "schedule_footer",
            (
                ("RED NEXT", BUTTON_RED),
                ("GREEN TOGGLE", BUTTON_GREEN),
                ("BLUE EXIT", BUTTON_BLUE),
            ),
            SCHEDULE_BACKGROUND,
        )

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

        count = 1 + len(self._schedule_events)
        self._draw_cached_text(
            "schedule_position",
            f"ALARM {self.schedule_index + 1} OF {count}",
            10,
            2,
            SCHEDULE_MUTED,
            align="right",
            margin=16,
            background=SCHEDULE_BACKGROUND,
        )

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
        while scale > 2 and text_width(self.message, scale, self.settings.font) > canvas.width - 40:
            scale -= 1
        self._draw_cached_text(
            "message_text",
            self.message,
            120,
            scale,
            TIME_COLOR,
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
        elif self.mode == AppMode.MANUAL_ALARM:
            self._render_manual_alarm(moment)
        else:
            self._render_normal(moment)
        self.update_backlight(moment)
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

    def preview_manual_alarm(
        self, moment: Optional[datetime] = None
    ) -> Canvas:
        """Render the Default Alarm editor without running the scheduler."""
        if moment is None:
            moment = self.clock.now()
        self._enter_manual_alarm(moment)
        self._render_manual_alarm(moment)
        return self.canvas

    def set_calendars(self, calendars: Sequence[CalendarSetting]) -> None:
        """Apply calendars added or removed from the web app immediately."""
        calendars = tuple(calendars)
        self.settings = replace(self.settings, calendars=calendars)
        if self.alarm is not None:
            self.alarm.settings = replace(
                self.alarm.settings, calendars=calendars
            )
        if self.calendar_sync is not None:
            self.calendar_sync.set_sources(calendars)
        allowed = {
            calendar.event_type
            for calendar in calendars
            if calendar.event_type is not None
        }
        self.events = tuple(
            event for event in self.events if event.event_type in allowed
        )
        LOG.info("Calendar sources updated: %d configured", len(calendars))

    def apply_settings(self, settings: Settings) -> None:
        """Apply settings changed from the website immediately."""
        self.settings = settings
        self.summary_seconds = settings.summary_seconds
        if self.alarm is not None:
            self.alarm.settings = settings
        self._backlight_schedule = BacklightSchedule(
            brightness=settings.backlight.brightness,
            night_brightness=settings.backlight.night_brightness,
            night_start=settings.backlight.night_start,
            night_end=settings.backlight.night_end,
        )
        if isinstance(self.clock, Clock):
            self.clock.timezone = resolve_timezone(settings.timezone)
        self._clear_screen(self._mode_background(self.mode))
        self.update_backlight()
        LOG.info(
            "Settings applied: timezone=%s font=%s volume=%s snooze=%s",
            settings.timezone,
            settings.font,
            settings.audio_volume,
            settings.snooze_minutes,
        )

    def reload_buttons(self) -> None:
        """Re-open the GPIO buttons, clearing any stuck debounce state."""
        if self.buttons is not None:
            self.buttons.close()
            self.buttons = None
        offsets = {
            Button.SNOOZE: self.settings.buttons.snooze,
            Button.TOGGLE: self.settings.buttons.toggle,
            Button.SCHEDULE: self.settings.buttons.schedule,
        }
        try:
            self.buttons = open_button_reader(
                self.settings.buttons.chip,
                offsets,
                self.settings.buttons.debounce_ms,
                self.settings.buttons.poll_ms,
            )
        except ButtonError as error:
            LOG.warning("Could not reload buttons: %s", error)
            return
        LOG.info("Buttons reloaded")

    def _desired_brightness(self, moment: datetime) -> int:
        """Brightness for the current mode and time of day."""
        brightness = self.settings.backlight.brightness
        if self.mode == AppMode.RINGING:
            return brightness
        if (
            self._backlight_boost_until is not None
            and moment < self._backlight_boost_until
        ):
            return brightness
        return brightness_for_time(moment, self._backlight_schedule)

    def update_backlight(self, moment: Optional[datetime] = None) -> None:
        """Apply the day/night backlight level, if a dimmer is present."""
        if self.backlight is None:
            return
        if moment is None:
            moment = self.clock.now()
        try:
            self.backlight.set_brightness(self._desired_brightness(moment))
        except (BacklightError, ValueError) as error:
            LOG.warning("Could not set backlight brightness: %s", error)

    def handle_button(self, button: Button, now: Optional[datetime] = None) -> None:
        """Apply a debounced button press to the alarm state and screen."""
        if now is None:
            now = self.clock.now()
        self._advance_mode(now)
        wake_seconds = self.settings.backlight.wake_seconds
        if wake_seconds > 0:
            self._backlight_boost_until = now + timedelta(seconds=wake_seconds)
        self.update_backlight(now)
        LOG.info("Button pressed: %s", BUTTON_LOG_LABELS[button])

        # Blue is the manual-schedule button.  Do not let a summary or
        # confirmation message swallow it while the clock is otherwise idle.
        if (
            self.mode in (AppMode.SUMMARY, AppMode.MESSAGE)
            and button == Button.SCHEDULE
        ):
            self._enter_schedule(now)
            return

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
            elif (
                button in (Button.TOGGLE, Button.SCHEDULE)
                and self.alarm is not None
            ):
                self.alarm.dismiss(now)
                self._show_summary(now)
            return

        if self.mode == AppMode.SCHEDULE:
            self._handle_schedule_button(button, now)
            return

        if self.mode == AppMode.MANUAL_ALARM:
            if button == Button.SNOOZE:
                self._set_mode(AppMode.NORMAL, now)
            elif button == Button.SCHEDULE:
                self._cycle_manual_digit(now)
            elif button == Button.TOGGLE:
                self._advance_manual_digit(now)
            return

        if self.mode != AppMode.NORMAL:
            return

        if button == Button.SCHEDULE:
            self._enter_schedule(now)
        elif button == Button.TOGGLE:
            self._toggle_alarm_mode(now)
        elif button == Button.SNOOZE:
            self._enter_manual_alarm(now)

    def _render_key(self, moment: datetime) -> tuple[object, ...]:
        if self.mode == AppMode.MANUAL_ALARM:
            flash = 1 if moment.microsecond >= 900_000 else 0
        elif self.mode == AppMode.RINGING:
            flash = int(moment.timestamp() * 2) % 2
        else:
            flash = 0
        default = self._default_alarm_setting()
        return (
            self.mode,
            moment.strftime("%Y%m%d%H%M%S"),
            flash,
            self.message,
            self.schedule_index,
            len(self._schedule_events),
            tuple(event.alarm_enabled for event in self._schedule_events),
            self.alarm.enabled if self.alarm is not None else True,
            default.at,
            default.enabled,
            self.manual_digit,
            tuple(self.manual_digits),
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
        reload_requested = False
        button_queue: queue.SimpleQueue[Button] = queue.SimpleQueue()
        button_stop = threading.Event()
        button_lock = threading.Lock()
        button_thread: Optional[threading.Thread] = None

        def button_worker() -> None:
            while not button_stop.is_set():
                with button_lock:
                    poller = self.buttons
                    events = poller.poll() if poller is not None else []
                for pressed in events:
                    button_queue.put(pressed)
                button_stop.wait(poll_interval)

        def start_button_worker() -> None:
            nonlocal button_thread
            if self.buttons is None:
                return
            if button_thread is not None and button_thread.is_alive():
                return
            button_thread = threading.Thread(
                target=button_worker,
                name="clock-buttons",
                daemon=True,
            )
            button_thread.start()

        def stop_button_worker() -> None:
            nonlocal button_thread
            button_stop.set()
            if button_thread is not None and button_thread.is_alive():
                button_thread.join(timeout=1.0)
            button_thread = None

        def request_reload(_signum: int, _frame: object) -> None:
            nonlocal reload_requested
            reload_requested = True

        previous_sighup = None
        try:
            previous_sighup = signal.signal(signal.SIGHUP, request_reload)
        except (ValueError, OSError):
            # signal.signal only works in the main thread.
            pass

        start_button_worker()
        try:
            while max_frames is None or frames < max_frames:
                now = self.clock.now()

                if reload_requested:
                    reload_requested = False
                    stop_button_worker()
                    with button_lock:
                        self.reload_buttons()
                    button_stop.clear()
                    start_button_worker()

                while True:
                    try:
                        button = button_queue.get_nowait()
                    except queue.Empty:
                        break
                    self.handle_button(button, self.clock.now())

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
        finally:
            stop_button_worker()
            if previous_sighup is not None:
                signal.signal(signal.SIGHUP, previous_sighup)

    def close(self) -> None:
        if self.buttons is not None:
            self.buttons.close()
        if self.alarm is not None:
            self.alarm.close()
        if self.backlight is not None:
            self.backlight.close()
