"""Load and validate the clock configuration."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import time
from pathlib import Path
from typing import Any, Optional

from .clock import resolve_timezone

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "config" / "settings.json"

_TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class SettingsError(ValueError):
    """Raised when configuration is missing or invalid."""


@dataclass(frozen=True)
class AlarmSetting:
    """The alarm currently shown by the clock.

    Scheduling and the physical alarm are later milestones; this setting is
    enough for the display to show the next alarm time and countdown.
    """

    at: time
    label: str = ""
    enabled: bool = True


@dataclass(frozen=True)
class Settings:
    timezone: str = "America/New_York"
    rotation: int = 90
    alarm: Optional[AlarmSetting] = None


def parse_time(value: object) -> time:
    """Parse a strict zero-padded 24-hour ``HH:MM`` value."""
    if not isinstance(value, str) or not _TIME_PATTERN.match(value):
        raise SettingsError("Alarm time must use 24-hour HH:MM format")
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


def _parse_alarm(value: Any) -> Optional[AlarmSetting]:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise SettingsError("'alarm' must be an object or null")
    if "time" not in value:
        raise SettingsError("Alarm is missing its 'time' value")
    label = value.get("label", "")
    if not isinstance(label, str):
        raise SettingsError("Alarm label must be a string")
    enabled = value.get("enabled", True)
    if not isinstance(enabled, bool):
        raise SettingsError("Alarm 'enabled' must be true or false")
    return AlarmSetting(at=parse_time(value["time"]), label=label, enabled=enabled)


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

    return Settings(
        timezone=timezone,
        rotation=rotation,
        alarm=_parse_alarm(raw.get("alarm")),
    )
