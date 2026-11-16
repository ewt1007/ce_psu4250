"""Load, validate, and save the clock configuration."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path
from typing import Any, Optional

from .audio import ALARM_SOUND_NAMES
from .clock import resolve_timezone

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "config" / "settings.json"

_TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class SettingsError(ValueError):
    """Raised when configuration is missing or invalid."""


@dataclass(frozen=True)
class DefaultAlarmSetting:
    """The manually set daily alarm shown at the top of the selection page."""

    at: time = time(7, 30)
    enabled: bool = False
    sound: str = "beep"


@dataclass(frozen=True)
class EventAlarmSetting:
    """Per-event-type alarm rule.

    ``minutes_before`` is the wake-up buffer before the event start.  An
    ``auto_alarm`` rule is eligible to create the first automatic alarm of the
    day; a rule with ``auto_alarm=False`` only supplies the buffer when the
    event is switched on manually.
    """

    name: str
    minutes_before: int = 15
    auto_alarm: bool = True
    sound: str = "beep"


@dataclass(frozen=True)
class ButtonSettings:
    """GPIO line assignments for the three front-panel buttons.

    The defaults match the Oz64 header wiring documented in
    ``hardware/wiring.md``: gpiochip1 (XGPIOB) lines 11, 12, and 22.
    """

    chip: str = "/dev/gpiochip1"
    snooze: int = 11
    toggle: int = 12
    schedule: int = 22
    debounce_ms: int = 60
    poll_ms: int = 20

    def offsets(self) -> dict[str, int]:
        return {
            "snooze": self.snooze,
            "toggle": self.toggle,
            "schedule": self.schedule,
        }


@dataclass(frozen=True)
class Settings:
    timezone: str = "America/New_York"
    rotation: int = 90
    default_alarm: DefaultAlarmSetting = field(
        default_factory=DefaultAlarmSetting
    )
    event_alarms: tuple[EventAlarmSetting, ...] = ()
    buttons: ButtonSettings = field(default_factory=ButtonSettings)
    snooze_minutes: int = 9
    summary_seconds: int = 10
    sound: bool = True


def parse_time(value: object) -> time:
    """Parse a strict zero-padded 24-hour ``HH:MM`` value."""
    if not isinstance(value, str) or not _TIME_PATTERN.match(value):
        raise SettingsError("Alarm time must use 24-hour HH:MM format")
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


def _parse_default_alarm(value: Any) -> DefaultAlarmSetting:
    if value is None:
        return DefaultAlarmSetting()
    if not isinstance(value, dict):
        raise SettingsError("'default_alarm' must be an object")
    if "time" not in value:
        raise SettingsError("Default alarm is missing its 'time' value")
    enabled = value.get("enabled", True)
    if not isinstance(enabled, bool):
        raise SettingsError("Default alarm 'enabled' must be true or false")
    sound = value.get("sound", "beep")
    if not isinstance(sound, str):
        raise SettingsError(
            "Default alarm 'sound' must be one of: "
            + ", ".join(ALARM_SOUND_NAMES)
        )
    sound = sound.strip().lower()
    if sound not in ALARM_SOUND_NAMES:
        raise SettingsError(
            "Default alarm 'sound' must be one of: "
            + ", ".join(ALARM_SOUND_NAMES)
        )
    return DefaultAlarmSetting(
        at=parse_time(value["time"]),
        enabled=enabled,
        sound=sound,
    )


def _parse_event_alarms(value: Any) -> tuple[EventAlarmSetting, ...]:
    """Parse the per-event-type alarm rules.

    The list is the user's set of valid event types.  Names are matched
    case-insensitively and stored in uppercase so the display and the
    scheduler agree.
    """
    if value is None:
        return ()
    if not isinstance(value, list):
        raise SettingsError("'event_alarms' must be a list")

    rules: list[EventAlarmSetting] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, dict):
            raise SettingsError("Each 'event_alarms' entry must be an object")

        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise SettingsError("Each event alarm needs a non-empty 'name'")
        normalized = name.strip().upper()
        if normalized in seen:
            raise SettingsError(
                f"Event alarm type '{normalized}' is listed more than once"
            )

        minutes_before = item.get("minutes_before", EventAlarmSetting.minutes_before)
        if not isinstance(minutes_before, int) or isinstance(minutes_before, bool):
            raise SettingsError(
                f"Event alarm '{normalized}' minutes_before must be an integer"
            )
        if not 0 <= minutes_before <= 720:
            raise SettingsError(
                f"Event alarm '{normalized}' minutes_before must be between 0 and 720"
            )

        auto_alarm = item.get("auto_alarm", EventAlarmSetting.auto_alarm)
        if not isinstance(auto_alarm, bool):
            raise SettingsError(
                f"Event alarm '{normalized}' auto_alarm must be true or false"
            )

        sound = item.get("sound", EventAlarmSetting.sound)
        if not isinstance(sound, str):
            raise SettingsError(
                f"Event alarm '{normalized}' sound must be one of: "
                + ", ".join(ALARM_SOUND_NAMES)
            )
        sound = sound.strip().lower()
        if sound not in ALARM_SOUND_NAMES:
            raise SettingsError(
                f"Event alarm '{normalized}' sound must be one of: "
                + ", ".join(ALARM_SOUND_NAMES)
            )

        rules.append(
            EventAlarmSetting(
                name=normalized,
                minutes_before=minutes_before,
                auto_alarm=auto_alarm,
                sound=sound,
            )
        )
        seen.add(normalized)

    return tuple(rules)


def _parse_buttons(value: Any) -> ButtonSettings:
    if value is None:
        return ButtonSettings()
    if not isinstance(value, dict):
        raise SettingsError("'buttons' must be an object or null")

    chip = value.get("chip", ButtonSettings.chip)
    if not isinstance(chip, str) or not chip.strip():
        raise SettingsError("Button chip must be a device path such as /dev/gpiochip1")

    raw_lines = {
        "snooze": value.get("snooze", ButtonSettings.snooze),
        "toggle": value.get("toggle", ButtonSettings.toggle),
        # "cancel" was the old name for the blue button.  Accept it so an
        # existing settings file keeps working after the button changed role.
        "schedule": value.get(
            "schedule", value.get("cancel", ButtonSettings.schedule)
        ),
    }
    lines: dict[str, int] = {}
    for name, line in raw_lines.items():
        if not isinstance(line, int) or isinstance(line, bool):
            raise SettingsError(f"Button '{name}' line must be an integer")
        if not 0 <= line <= 63:
            raise SettingsError(f"Button '{name}' line must be between 0 and 63")
        lines[name] = line

    if len(set(lines.values())) != len(lines):
        raise SettingsError("Each button must use a different GPIO line")

    debounce_ms = value.get("debounce_ms", ButtonSettings.debounce_ms)
    if not isinstance(debounce_ms, int) or isinstance(debounce_ms, bool):
        raise SettingsError("Button debounce_ms must be an integer")
    if not 0 <= debounce_ms <= 1000:
        raise SettingsError("Button debounce_ms must be between 0 and 1000")

    poll_ms = value.get("poll_ms", ButtonSettings.poll_ms)
    if not isinstance(poll_ms, int) or isinstance(poll_ms, bool):
        raise SettingsError("Button poll_ms must be an integer")
    if not 5 <= poll_ms <= 250:
        raise SettingsError("Button poll_ms must be between 5 and 250")

    return ButtonSettings(
        chip=chip,
        snooze=lines["snooze"],
        toggle=lines["toggle"],
        schedule=lines["schedule"],
        debounce_ms=debounce_ms,
        poll_ms=poll_ms,
    )


def load_settings(path: Optional[str | Path] = None) -> Settings:
    """Load settings from JSON, returning defaults if the file is absent."""
    config_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    if not config_path.exists():
        return Settings()

    try:
        raw = json.loads(config_path.read_text())
    except OSError as error:
        raise SettingsError(f"Could not read {config_path}: {error}") from error
    except json.JSONDecodeError as error:
        raise SettingsError(f"Invalid JSON in {config_path}: {error}") from error

    if not isinstance(raw, dict):
        raise SettingsError("The settings file must contain a JSON object")

    timezone = raw.get("timezone", Settings.timezone)
    if not isinstance(timezone, str):
        raise SettingsError("'timezone' must be an IANA timezone name")
    try:
        resolve_timezone(timezone)
    except ValueError as error:
        raise SettingsError(str(error)) from error

    rotation = raw.get("rotation", Settings.rotation)
    if rotation not in (0, 90, 180, 270):
        raise SettingsError("'rotation' must be 0, 90, 180, or 270")

    snooze_minutes = raw.get("snooze_minutes", Settings.snooze_minutes)
    if not isinstance(snooze_minutes, int) or isinstance(snooze_minutes, bool):
        raise SettingsError("'snooze_minutes' must be an integer")
    if not 1 <= snooze_minutes <= 60:
        raise SettingsError("'snooze_minutes' must be between 1 and 60")

    summary_seconds = raw.get("summary_seconds", Settings.summary_seconds)
    if not isinstance(summary_seconds, int) or isinstance(summary_seconds, bool):
        raise SettingsError("'summary_seconds' must be an integer")
    if not 0 <= summary_seconds <= 300:
        raise SettingsError("'summary_seconds' must be between 0 and 300")

    sound = raw.get("sound", Settings.sound)
    if not isinstance(sound, bool):
        raise SettingsError("'sound' must be true or false")

    return Settings(
        timezone=timezone,
        rotation=rotation,
        default_alarm=_parse_default_alarm(
            raw.get("default_alarm", raw.get("standard_alarm"))
        ),
        event_alarms=_parse_event_alarms(raw.get("event_alarms")),
        buttons=_parse_buttons(raw.get("buttons")),
        snooze_minutes=snooze_minutes,
        summary_seconds=summary_seconds,
        sound=sound,
    )


def settings_payload(settings: Settings) -> dict[str, Any]:
    """Return the JSON-compatible form of a Settings object."""
    return {
        "timezone": settings.timezone,
        "rotation": settings.rotation,
        "default_alarm": {
            "time": settings.default_alarm.at.strftime("%H:%M"),
            "enabled": settings.default_alarm.enabled,
            "sound": settings.default_alarm.sound,
        },
        "event_alarms": [
            {
                "name": rule.name,
                "minutes_before": rule.minutes_before,
                "auto_alarm": rule.auto_alarm,
                "sound": rule.sound,
            }
            for rule in settings.event_alarms
        ],
        "buttons": {
            "chip": settings.buttons.chip,
            "snooze": settings.buttons.snooze,
            "toggle": settings.buttons.toggle,
            "schedule": settings.buttons.schedule,
            "debounce_ms": settings.buttons.debounce_ms,
            "poll_ms": settings.buttons.poll_ms,
        },
        "snooze_minutes": settings.snooze_minutes,
        "summary_seconds": settings.summary_seconds,
        "sound": settings.sound,
    }


def save_settings(settings: Settings, path: Optional[str | Path] = None) -> None:
    """Atomically write settings to disk.

    The service runs as the ``debian`` user, which owns the project directory,
    so configuration changes survive a reboot.
    """
    config_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    config_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = config_path.with_name(config_path.name + ".tmp")
    temporary.write_text(json.dumps(settings_payload(settings), indent=2) + "\n")
    os.replace(temporary, config_path)
