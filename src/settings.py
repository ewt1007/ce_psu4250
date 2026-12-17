"""Load, validate, and save the clock configuration."""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field, replace
from datetime import datetime, time
from pathlib import Path
from typing import Any, Optional

from .font import validate_font
from .sounds import normalize_sound_name
from .clock import resolve_timezone
from .sun import sunrise_sunset

LOG = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "config" / "settings.json"
# All calendar metadata lives here, including the name of the environment
# variable that holds each secret iCal URL.  The file is ignored by Git and
# written with owner-only permissions.
LOCAL_CALENDARS_PATH = REPO_ROOT / "config" / "calendars.local.json"

_TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
DEFAULT_AUDIO_VOLUME = 75
_ENV_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class SettingsError(ValueError):
    """Raised when configuration is missing or invalid."""


@dataclass(frozen=True)
class DefaultAlarmSetting:
    """The manually set daily alarm shown at the top of the selection page."""

    at: time = time(7, 30)
    enabled: bool = False
    sound: str = "beep"


@dataclass(frozen=True)
class LocationSetting:
    """One saved place used for timezone and sunrise/sunset scheduling."""

    city: str = ""
    state: str = ""
    country: str = ""
    locations: tuple[LocationSetting, ...] = ()
    latitude: float = 0.0
    longitude: float = 0.0
    timezone: str = ""

    @property
    def label(self) -> str:
        return ", ".join(
            part for part in (self.city, self.state, self.country) if part
        )


@dataclass(frozen=True)
class CalendarSetting:
    """One read-only calendar source and its alarm rule.

    The calendar name is also the event type used for alarm-rule matching.
    Each event keeps its real title for display.  Calendars saved to
    ``calendars.local.json`` store ``url_env`` (the environment variable in
    the clock's env file); ``url`` is only accepted for legacy files.
    """

    name: str = ""
    url: Optional[str] = None
    url_env: Optional[str] = None
    minutes_before: int = 15
    auto_alarm: bool = True
    sound: str = "beep"
    # True for calendars loaded from or managed in ``calendars.local.json``.
    # All calendars are stored there now, keeping metadata out of the tracked
    # settings file and secret URLs out of both files.
    local: bool = False

    @property
    def event_type(self) -> Optional[str]:
        return self.name.strip().lower() or None

    def resolved_url(self) -> Optional[str]:
        if self.url:
            return self.url
        if self.url_env:
            return os.environ.get(self.url_env)
        return None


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
class BacklightSettings:
    """PWM backlight and day/night dimming settings.

    Header pin 12 is XGPIOB[19], muxed to PWM[2], so the Oz64 exposes it as
    ``pwmchip0`` channel 2.  ``enabled`` is opt-in because a board without the
    PWM setup keeps its display at full brightness from the 3.3 V rail.
    """

    enabled: bool = False
    pwm_chip: str = "pwmchip0"
    pwm_channel: int = 2
    frequency_hz: int = 1000
    brightness: int = 100
    night_brightness: int = 10
    night_start: time = time(22, 0)
    night_end: time = time(7, 0)
    wake_seconds: int = 15


@dataclass(frozen=True)
class WebSettings:
    """The small LAN API the setup website uses to manage calendars.

    It listens on the board itself.  Keeping ``enabled`` on by default means a
    freshly deployed clock can be configured from the website without editing
    files over SSH.
    """

    enabled: bool = True
    host: str = "0.0.0.0"
    port: int = 8080


@dataclass(frozen=True)
class Settings:
    timezone: str = "America/New_York"
    rotation: int = 90
    calendars: tuple[CalendarSetting, ...] = ()
    calendar_refresh_minutes: int = 15
    default_alarm: DefaultAlarmSetting = field(
        default_factory=DefaultAlarmSetting
    )
    buttons: ButtonSettings = field(default_factory=ButtonSettings)
    backlight: BacklightSettings = field(default_factory=BacklightSettings)
    web: WebSettings = field(default_factory=WebSettings)
    snooze_minutes: int = 9
    summary_seconds: int = 10
    sound: bool = True
    audio_volume: int = DEFAULT_AUDIO_VOLUME
    font: str = "dejavu_sans"
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    night_auto: bool = True
    city: str = ""
    state: str = ""
    country: str = ""
    locations: tuple[LocationSetting, ...] = ()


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
            "Default alarm 'sound' must be a valid sound name"
        )
    try:
        sound = normalize_sound_name(sound)
    except ValueError as error:
        raise SettingsError(
            f"Default alarm 'sound' must be a valid sound name: {error}"
        ) from error
    return DefaultAlarmSetting(
        at=parse_time(value["time"]),
        enabled=enabled,
        sound=sound,
    )


def _parse_calendars(value: Any) -> tuple[CalendarSetting, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise SettingsError("'calendars' must be a list")

    sources: list[CalendarSetting] = []
    seen_names: set[str] = set()
    seen_urls: set[str] = set()
    seen_envs: set[str] = set()
    for item in value:
        if not isinstance(item, dict):
            raise SettingsError("Each 'calendars' entry must be an object")

        name = item.get("name", "")
        if not isinstance(name, str) or not name.strip():
            raise SettingsError("Each calendar needs a non-empty 'name'")
        name = name.strip()
        normalized_name = name.lower()
        if normalized_name in seen_names:
            raise SettingsError(
                f"Calendar name '{name}' is listed more than once"
            )
        seen_names.add(normalized_name)

        url = item.get("url")
        url_env = item.get("url_env")
        if url is not None and url_env is not None:
            raise SettingsError(
                f"Calendar '{name}' must use either url or url_env, not both"
            )
        if url is None and url_env is None:
            raise SettingsError(
                f"Calendar '{name}' needs a url or url_env value"
            )

        if url is not None:
            if not isinstance(url, str) or not url.startswith(
                ("http://", "https://")
            ):
                raise SettingsError(
                    f"Calendar '{name}' url must be an http(s) URL"
                )
            if url in seen_urls:
                raise SettingsError(
                    f"Calendar '{name}' duplicates another calendar URL"
                )
            seen_urls.add(url)
        else:
            if not isinstance(url_env, str) or not _ENV_PATTERN.fullmatch(
                url_env
            ):
                raise SettingsError(
                    f"Calendar '{name}' url_env must be an env variable name"
                )
            if url_env in seen_envs:
                raise SettingsError(
                    f"Calendar '{name}' duplicates another calendar env name"
                )
            seen_envs.add(url_env)

        minutes_before = item.get("minutes_before", 15)
        if not isinstance(minutes_before, int) or isinstance(
            minutes_before, bool
        ):
            raise SettingsError(
                f"Calendar '{name}' minutes_before must be an integer"
            )
        if not 0 <= minutes_before <= 720:
            raise SettingsError(
                f"Calendar '{name}' minutes_before must be between 0 and 720"
            )

        auto_alarm = item.get("auto_alarm", True)
        if not isinstance(auto_alarm, bool):
            raise SettingsError(
                f"Calendar '{name}' auto_alarm must be true or false"
            )

        sound = item.get("sound", "beep")
        if not isinstance(sound, str):
            raise SettingsError(
                f"Calendar '{name}' sound must be a valid sound name"
            )
        try:
            sound = normalize_sound_name(sound)
        except ValueError as error:
            raise SettingsError(
                f"Calendar '{name}' sound must be a valid sound name: {error}"
            ) from error

        sources.append(
            CalendarSetting(
                name=name,
                url=url,
                url_env=url_env,
                minutes_before=minutes_before,
                auto_alarm=auto_alarm,
                sound=sound,
            )
        )
    return tuple(sources)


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


def _parse_backlight(value: Any) -> BacklightSettings:
    if value is None:
        return BacklightSettings()
    if not isinstance(value, dict):
        raise SettingsError("'backlight' must be an object or null")

    enabled = value.get("enabled", BacklightSettings.enabled)
    if not isinstance(enabled, bool):
        raise SettingsError("Backlight 'enabled' must be true or false")

    chip = value.get("pwm_chip", BacklightSettings.pwm_chip)
    if isinstance(chip, bool):
        raise SettingsError("Backlight 'pwm_chip' must be pwmchip0 or an integer")
    if isinstance(chip, int):
        if not 0 <= chip <= 15:
            raise SettingsError("Backlight 'pwm_chip' must be between 0 and 15")
        chip = f"pwmchip{chip}"
    elif isinstance(chip, str):
        chip = chip.strip()
        if not chip or "/" in chip or any(character.isspace() for character in chip):
            raise SettingsError("Backlight 'pwm_chip' must be a name such as pwmchip0")
    else:
        raise SettingsError("Backlight 'pwm_chip' must be pwmchip0 or an integer")

    channel = value.get("pwm_channel", BacklightSettings.pwm_channel)
    if not isinstance(channel, int) or isinstance(channel, bool):
        raise SettingsError("Backlight 'pwm_channel' must be an integer")
    if not 0 <= channel <= 15:
        raise SettingsError("Backlight 'pwm_channel' must be between 0 and 15")

    frequency_hz = value.get("frequency_hz", BacklightSettings.frequency_hz)
    if not isinstance(frequency_hz, int) or isinstance(frequency_hz, bool):
        raise SettingsError("Backlight 'frequency_hz' must be an integer")
    if not 100 <= frequency_hz <= 50000:
        raise SettingsError(
            "Backlight 'frequency_hz' must be between 100 and 50000"
        )

    brightness = value.get("brightness", BacklightSettings.brightness)
    if not isinstance(brightness, int) or isinstance(brightness, bool):
        raise SettingsError("Backlight 'brightness' must be an integer")
    if not 1 <= brightness <= 100:
        raise SettingsError("Backlight 'brightness' must be between 1 and 100")

    night_brightness = value.get(
        "night_brightness", BacklightSettings.night_brightness
    )
    if not isinstance(night_brightness, int) or isinstance(
        night_brightness, bool
    ):
        raise SettingsError("Backlight 'night_brightness' must be an integer")
    if not 0 <= night_brightness <= 100:
        raise SettingsError(
            "Backlight 'night_brightness' must be between 0 and 100"
        )

    night_start = parse_time(
        value.get("night_start", BacklightSettings.night_start.strftime("%H:%M"))
    )
    night_end = parse_time(
        value.get("night_end", BacklightSettings.night_end.strftime("%H:%M"))
    )

    wake_seconds = value.get("wake_seconds", BacklightSettings.wake_seconds)
    if not isinstance(wake_seconds, int) or isinstance(wake_seconds, bool):
        raise SettingsError("Backlight 'wake_seconds' must be an integer")
    if not 0 <= wake_seconds <= 300:
        raise SettingsError("Backlight 'wake_seconds' must be between 0 and 300")

    return BacklightSettings(
        enabled=enabled,
        pwm_chip=chip,
        pwm_channel=channel,
        frequency_hz=frequency_hz,
        brightness=brightness,
        night_brightness=night_brightness,
        night_start=night_start,
        night_end=night_end,
        wake_seconds=wake_seconds,
    )


def _parse_web(value: Any) -> WebSettings:
    if value is None:
        return WebSettings()
    if not isinstance(value, dict):
        raise SettingsError("'web' must be an object or null")

    enabled = value.get("enabled", WebSettings.enabled)
    if not isinstance(enabled, bool):
        raise SettingsError("Web 'enabled' must be true or false")

    host = value.get("host", WebSettings.host)
    if not isinstance(host, str) or not host.strip():
        raise SettingsError("Web 'host' must be an address such as 0.0.0.0")
    host = host.strip()

    port = value.get("port", WebSettings.port)
    if not isinstance(port, int) or isinstance(port, bool):
        raise SettingsError("Web 'port' must be an integer")
    if not 1 <= port <= 65535:
        raise SettingsError("Web 'port' must be between 1 and 65535")

    return WebSettings(enabled=enabled, host=host, port=port)


def _local_calendar_payload(calendar: CalendarSetting) -> dict[str, Any]:
    if not calendar.url_env:
        raise ValueError(
            f"Calendar '{calendar.name}' must reference an env URL variable"
        )
    return {
        "name": calendar.name,
        "url_env": calendar.url_env,
        "minutes_before": calendar.minutes_before,
        "auto_alarm": calendar.auto_alarm,
        "sound": calendar.sound,
    }


def load_local_calendars(
    path: str | Path = LOCAL_CALENDARS_PATH,
) -> tuple[CalendarSetting, ...]:
    """Load the calendars stored in ``calendars.local.json``.

    A malformed file is logged and treated as empty: a hand-edited mistake must
    never stop the clock from booting.
    """
    calendar_path = Path(path)
    if not calendar_path.exists():
        return ()
    try:
        payload = json.loads(calendar_path.read_text())
        items = payload.get("calendars") if isinstance(payload, dict) else payload
        if not isinstance(items, list):
            raise ValueError("expected a list of calendars")
        parsed = _parse_calendars(items)
    except (OSError, ValueError) as error:
        LOG.warning(
            "Could not load calendars from %s: %s", calendar_path, error
        )
        return ()
    return tuple(replace(calendar, local=True) for calendar in parsed)


def save_local_calendars(
    calendars: tuple[CalendarSetting, ...],
    path: str | Path = LOCAL_CALENDARS_PATH,
) -> None:
    """Atomically save all calendars with owner-only permissions.

    Only the env variable name is written; secret URLs stay in the clock's env
    file.
    """
    calendar_path = Path(path)
    calendar_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "calendars": [
            _local_calendar_payload(calendar)
            for calendar in calendars
            if calendar.local
        ]
    }
    temporary = calendar_path.with_name(calendar_path.name + ".tmp")
    descriptor = os.open(
        temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600
    )
    with os.fdopen(descriptor, "w") as handle:
        handle.write(json.dumps(payload, indent=2) + "\n")
    os.chmod(temporary, 0o600)
    os.replace(temporary, calendar_path)


def merge_local_calendars(
    settings: Settings, local_calendars: tuple[CalendarSetting, ...]
) -> Settings:
    """Append local calendars, ignoring duplicates of legacy config entries.

    Entries inside ``calendars.local.json`` are already validated for unique
    names, and multiple local calendars may legitimately share one feed URL
    under different names, so local entries are never dropped against each
    other here.
    """
    calendars = list(settings.calendars)
    names = {calendar.event_type for calendar in calendars}
    urls = {
        url
        for url in (calendar.resolved_url() for calendar in calendars)
        if url
    }
    for calendar in local_calendars:
        name = calendar.event_type
        url = calendar.resolved_url()
        if name in names:
            LOG.warning(
                "Ignoring local calendar '%s': that name is already configured",
                calendar.name,
            )
            continue
        if url and url in urls:
            LOG.warning(
                "Ignoring local calendar '%s': that feed is already configured",
                calendar.name,
            )
            continue
        calendars.append(calendar)
    return replace(settings, calendars=tuple(calendars))


def calendar_public_payload(calendar: CalendarSetting) -> dict[str, Any]:
    """Describe a calendar for the web API without exposing its secret URL."""
    return {
        "name": calendar.name,
        "minutes_before": calendar.minutes_before,
        "auto_alarm": calendar.auto_alarm,
        "sound": calendar.sound,
        "source": "web" if calendar.local else "config",
        "has_url": bool(calendar.resolved_url()),
    }


def parse_locations(value: Any) -> tuple[LocationSetting, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise SettingsError("'locations' must be a list")
    if len(value) > 32:
        raise SettingsError("Too many saved locations (max 32)")
    result: list[LocationSetting] = []
    for item in value:
        if not isinstance(item, dict):
            raise SettingsError("Each location must be an object")
        parts: dict[str, str] = {}
        for field in ("city", "state", "country", "timezone"):
            raw = item.get(field, "")
            if not isinstance(raw, str):
                raise SettingsError(f"Location '{field}' must be text")
            raw = raw.strip()
            if len(raw) > 100:
                raise SettingsError(
                    f"Location '{field}' must be 100 characters or fewer"
                )
            parts[field] = raw
        if not parts["city"]:
            raise SettingsError("Each location needs a city or town")
        latitude = item.get("latitude")
        longitude = item.get("longitude")
        if (
            isinstance(latitude, bool)
            or not isinstance(latitude, (int, float))
            or isinstance(longitude, bool)
            or not isinstance(longitude, (int, float))
        ):
            raise SettingsError("Each location needs numeric coordinates")
        latitude = float(latitude)
        longitude = float(longitude)
        if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
            raise SettingsError("Location coordinates are out of range")
        if parts["timezone"]:
            try:
                resolve_timezone(parts["timezone"])
            except ValueError as error:
                raise SettingsError(str(error)) from error
        result.append(
            LocationSetting(
                city=parts["city"],
                state=parts["state"],
                country=parts["country"],
                latitude=latitude,
                longitude=longitude,
                timezone=parts["timezone"],
            )
        )
    return tuple(result)


def load_settings(
    path: Optional[str | Path] = None,
    local_calendars_path: Optional[str | Path] = None,
) -> Settings:
    """Load settings from JSON, returning defaults if the file is absent.

    When ``local_calendars_path`` is given, all calendars are loaded from that
    gitignored file.  Legacy ``calendars`` entries in the tracked settings file
    are still read for compatibility, but are never written back by
    :func:`save_settings`.
    """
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

    calendar_refresh_minutes = raw.get(
        "calendar_refresh_minutes", Settings.calendar_refresh_minutes
    )
    if not isinstance(calendar_refresh_minutes, int) or isinstance(
        calendar_refresh_minutes, bool
    ):
        raise SettingsError("'calendar_refresh_minutes' must be an integer")
    if not 1 <= calendar_refresh_minutes <= 1440:
        raise SettingsError(
            "'calendar_refresh_minutes' must be between 1 and 1440"
        )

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

    audio_volume = raw.get("audio_volume", Settings.audio_volume)
    if not isinstance(audio_volume, int) or isinstance(audio_volume, bool):
        raise SettingsError("'audio_volume' must be an integer")
    if not 0 <= audio_volume <= 100:
        raise SettingsError("'audio_volume' must be between 0 and 100")

    raw_font = raw.get("font", Settings.font)
    try:
        font = validate_font(raw_font)
    except ValueError as error:
        raise SettingsError(str(error)) from error

    latitude = raw.get("latitude")
    if latitude is not None:
        if not isinstance(latitude, (int, float)) or isinstance(latitude, bool):
            raise SettingsError("'latitude' must be a number")
        latitude = float(latitude)
        if not -90 <= latitude <= 90:
            raise SettingsError("'latitude' must be between -90 and 90")

    longitude = raw.get("longitude")
    if longitude is not None:
        if not isinstance(longitude, (int, float)) or isinstance(longitude, bool):
            raise SettingsError("'longitude' must be a number")
        longitude = float(longitude)
        if not -180 <= longitude <= 180:
            raise SettingsError("'longitude' must be between -180 and 180")

    night_auto = raw.get("night_auto", Settings.night_auto)
    if not isinstance(night_auto, bool):
        raise SettingsError("'night_auto' must be true or false")

    locations = {}
    for field in ("city", "state", "country"):
        value = raw.get(field, "")
        if not isinstance(value, str):
            raise SettingsError(f"'{field}' must be text")
        value = value.strip()
        if len(value) > 100:
            raise SettingsError(f"'{field}' must be 100 characters or fewer")
        locations[field] = value
    saved_locations = parse_locations(raw.get("locations"))

    settings = Settings(
        timezone=timezone,
        rotation=rotation,
        calendars=_parse_calendars(raw.get("calendars")),
        calendar_refresh_minutes=calendar_refresh_minutes,
        default_alarm=_parse_default_alarm(
            raw.get("default_alarm", raw.get("standard_alarm"))
        ),
        buttons=_parse_buttons(raw.get("buttons")),
        backlight=_parse_backlight(raw.get("backlight")),
        web=_parse_web(raw.get("web")),
        snooze_minutes=snooze_minutes,
        summary_seconds=summary_seconds,
        sound=sound,
        audio_volume=audio_volume,
        font=font,
        latitude=latitude,
        longitude=longitude,
        night_auto=night_auto,
        city=locations["city"],
        state=locations["state"],
        country=locations["country"],
        locations=saved_locations,
    )
    if local_calendars_path is not None:
        settings = merge_local_calendars(
            settings, load_local_calendars(local_calendars_path)
        )
    return settings


def settings_payload(settings: Settings) -> dict[str, Any]:
    """Return the JSON-compatible form of a Settings object."""
    return {
        "timezone": settings.timezone,
        "rotation": settings.rotation,
        "calendar_refresh_minutes": settings.calendar_refresh_minutes,
        "default_alarm": {
            "time": settings.default_alarm.at.strftime("%H:%M"),
            "enabled": settings.default_alarm.enabled,
            "sound": settings.default_alarm.sound,
        },
        "buttons": {
            "chip": settings.buttons.chip,
            "snooze": settings.buttons.snooze,
            "toggle": settings.buttons.toggle,
            "schedule": settings.buttons.schedule,
            "debounce_ms": settings.buttons.debounce_ms,
            "poll_ms": settings.buttons.poll_ms,
        },
        "backlight": {
            "enabled": settings.backlight.enabled,
            "pwm_chip": settings.backlight.pwm_chip,
            "pwm_channel": settings.backlight.pwm_channel,
            "frequency_hz": settings.backlight.frequency_hz,
            "brightness": settings.backlight.brightness,
            "night_brightness": settings.backlight.night_brightness,
            "night_start": settings.backlight.night_start.strftime("%H:%M"),
            "night_end": settings.backlight.night_end.strftime("%H:%M"),
            "wake_seconds": settings.backlight.wake_seconds,
        },
        "web": {
            "enabled": settings.web.enabled,
            "host": settings.web.host,
            "port": settings.web.port,
        },
        "snooze_minutes": settings.snooze_minutes,
        "summary_seconds": settings.summary_seconds,
        "sound": settings.sound,
        "audio_volume": settings.audio_volume,
        "font": settings.font,
        "latitude": settings.latitude,
        "longitude": settings.longitude,
        "night_auto": settings.night_auto,
        "city": settings.city,
        "state": settings.state,
        "country": settings.country,
        "locations": [
            {
                "city": location.city,
                "state": location.state,
                "country": location.country,
                "latitude": location.latitude,
                "longitude": location.longitude,
                "timezone": location.timezone,
            }
            for location in settings.locations
        ],
    }


def sync_night_times(
    settings: Settings, now: Optional[datetime] = None
) -> Settings:
    """Update night_start/night_end from sunrise/sunset when enabled."""
    if (
        not settings.night_auto
        or settings.latitude is None
        or settings.longitude is None
    ):
        return settings
    tz = resolve_timezone(settings.timezone)
    if tz is None:
        tz = datetime.now().astimezone().tzinfo
    moment = now.astimezone(tz) if now is not None else datetime.now(tz)
    try:
        sunrise, sunset = sunrise_sunset(
            moment.date(),
            settings.latitude,
            settings.longitude,
            tz,
        )
    except ValueError:
        return settings
    backlight = replace(
        settings.backlight, night_start=sunset, night_end=sunrise
    )
    return replace(settings, backlight=backlight)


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
