"""Small LAN HTTP API for managing the clock's calendar sources.

The setup website uses this API to add and remove Google Calendar iCal feeds
without editing files over SSH.  It runs in a background thread next to the
normal clock loop and uses only the Python standard library.

Secret iCal URLs are write-only: they are accepted on ``POST /api/calendars``,
written to the clock's owner-only env file (``/etc/oz64-clock.env`` by default)
and never stored in ``config/calendars.local.json`` or included in a response.
All calendar metadata is kept in ``config/calendars.local.json``.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import urllib.parse
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Optional

from .calendar_env import (
    delete_env_value,
    env_file_keys,
    set_env_value,
)
from .audio import SoundPreview
from .calendar_sync import CalendarSync
from .clock import resolve_timezone
from .font import FONT_TYPES, validate_font
from .settings import (
    CalendarSetting,
    DefaultAlarmSetting,
    LOCAL_CALENDARS_PATH,
    Settings,
    SettingsError,
    calendar_public_payload,
    parse_locations,
    parse_time,
    save_local_calendars,
    save_settings,
    settings_payload,
    sync_night_times,
)
from .sounds import (
    MAX_SOUND_BYTES,
    SoundError,
    SoundLibrary,
    normalize_sound_name,
)
from .wifi import WifiError, WifiManager

LOG = logging.getLogger(__name__)

MAX_BODY_BYTES = 16 * 1024
MAX_NAME_LENGTH = 64
MAX_URL_LENGTH = 2048


class ApiError(Exception):
    """An error that should be returned to the website as JSON."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def _validate_new_calendar(
    payload: Any,
    existing: tuple[CalendarSetting, ...],
    env_name: str,
    sounds: SoundLibrary,
) -> tuple[CalendarSetting, str]:
    if not isinstance(payload, dict):
        raise ApiError("Expected a JSON object.")

    raw_name = payload.get("name")
    if not isinstance(raw_name, str):
        raise ApiError("Calendar name is required.")
    name = raw_name.strip()
    if not name:
        raise ApiError("Calendar name is required.")
    if len(name) > MAX_NAME_LENGTH:
        raise ApiError(
            f"Calendar name is too long (max {MAX_NAME_LENGTH} characters)."
        )
    if any(ord(character) < 32 for character in name):
        raise ApiError("Calendar name contains control characters.")
    normalized_name = name.lower()
    for calendar in existing:
        if calendar.event_type == normalized_name:
            raise ApiError(
                f"A calendar named '{name}' is already configured.", 409
            )

    raw_url = payload.get("url")
    if not isinstance(raw_url, str):
        raise ApiError("Calendar iCal URL is required.")
    url = raw_url.strip()
    if not url:
        raise ApiError("Calendar iCal URL is required.")
    if len(url) > MAX_URL_LENGTH:
        raise ApiError(
            f"Calendar URL is too long (max {MAX_URL_LENGTH} characters)."
        )
    if not url.startswith(("http://", "https://")):
        raise ApiError("Calendar URL must start with http:// or https://.")
    if any(character.isspace() for character in url):
        raise ApiError("Calendar URL must not contain spaces.")
    for calendar in existing:
        if calendar.resolved_url() == url:
            raise ApiError("That calendar feed is already configured.", 409)

    minutes_before = payload.get("minutes_before", 15)
    if not isinstance(minutes_before, int) or isinstance(minutes_before, bool):
        raise ApiError("'minutes_before' must be an integer.")
    if not 0 <= minutes_before <= 720:
        raise ApiError("'minutes_before' must be between 0 and 720.")

    auto_alarm = payload.get("auto_alarm", True)
    if not isinstance(auto_alarm, bool):
        raise ApiError("'auto_alarm' must be true or false.")

    raw_sound = payload.get("sound", "beep")
    if not isinstance(raw_sound, str):
        raise ApiError(
            "'sound' must be one of: " + ", ".join(sounds.names())
        )
    try:
        sound = normalize_sound_name(raw_sound)
    except ValueError as error:
        raise ApiError(
            "'sound' must be one of: " + ", ".join(sounds.names())
        ) from error
    if not sounds.exists(sound):
        raise ApiError(
            "'sound' must be one of: " + ", ".join(sounds.names())
        )

    calendar = CalendarSetting(
        name=name,
        url_env=env_name,
        minutes_before=minutes_before,
        auto_alarm=auto_alarm,
        sound=sound,
        local=True,
    )
    return calendar, url


def _next_env_name(name: str, used_names: set[str]) -> str:
    stem = re.sub(r"[^0-9A-Za-z]+", "_", name).strip("_").upper()
    if not stem:
        stem = "CALENDAR"
    elif not stem[0].isalpha():
        stem = f"CALENDAR_{stem}"
    candidate = f"{stem}_ICS_URL"
    suffix = 2
    while candidate in used_names:
        candidate = f"{stem}_{suffix}_ICS_URL"
        suffix += 1
    return candidate


class CalendarManager:
    """Own the effective calendar list and persist calendars added on the web."""

    def __init__(
        self,
        calendars: tuple[CalendarSetting, ...],
        local_path: str | Path = LOCAL_CALENDARS_PATH,
        *,
        env_path: Optional[str | Path] = None,
        sounds: Optional[SoundLibrary] = None,
        on_change: Optional[Callable[[tuple[CalendarSetting, ...]], None]] = None,
        sync: Optional[CalendarSync] = None,
    ):
        self._calendars = tuple(calendars)
        self.sounds = sounds if sounds is not None else SoundLibrary()
        self.local_path = Path(local_path)
        self.env_path = (
            Path(env_path)
            if env_path is not None
            else self.local_path.with_name(".env")
        )
        self._on_change = on_change
        self.sync = sync
        self._lock = threading.Lock()

    @property
    def calendars(self) -> tuple[CalendarSetting, ...]:
        with self._lock:
            return self._calendars

    def _local(self) -> tuple[CalendarSetting, ...]:
        return tuple(
            calendar for calendar in self._calendars if calendar.local
        )

    def _commit(
        self,
        calendars: tuple[CalendarSetting, ...],
        local: tuple[CalendarSetting, ...],
    ) -> None:
        try:
            save_local_calendars(local, self.local_path)
        except OSError as error:
            LOG.warning("Could not save web calendars: %s", error)
            raise ApiError(
                "The clock could not save the calendar. Check its file permissions.",
                500,
            ) from error

        self._calendars = calendars
        if self.sync is not None:
            self.sync.set_sources(calendars)
            self.sync.request_refresh()
        if self._on_change is not None:
            self._on_change(calendars)

    def _used_env_names(self) -> set[str]:
        names = {
            calendar.url_env
            for calendar in self._calendars
            if calendar.url_env
        }
        try:
            names.update(env_file_keys(self.env_path))
        except OSError:
            # If the env file is unreadable, the write below reports the error.
            pass
        return names

    def add_calendar(self, payload: Any) -> CalendarSetting:
        with self._lock:
            provisional, url = _validate_new_calendar(
                payload, self._calendars, "PENDING_ICS_URL", self.sounds
            )
            env_name = _next_env_name(
                provisional.name, self._used_env_names()
            )
            calendar = replace(provisional, url_env=env_name)
            try:
                set_env_value(self.env_path, env_name, url)
            except (OSError, ValueError) as error:
                LOG.warning(
                    "Could not save calendar URL to env file: %s",
                    type(error).__name__,
                )
                raise ApiError(
                    "The clock could not save the calendar URL. Check the "
                    "clock's environment file permissions.",
                    500,
                ) from error
            os.environ[env_name] = url
            local = self._local() + (calendar,)
            try:
                self._commit(self._calendars + (calendar,), local)
            except Exception:
                os.environ.pop(env_name, None)
                try:
                    delete_env_value(self.env_path, env_name)
                except (OSError, ValueError):
                    LOG.warning(
                        "Could not roll back calendar URL env entry"
                    )
                raise
        LOG.info("Calendar added via web: %s", calendar.name)
        return calendar

    def update_calendar(self, name: str, payload: Any) -> CalendarSetting:
        if not isinstance(payload, dict):
            raise ApiError("Expected a JSON object.")
        if "url" in payload or "url_env" in payload:
            raise ApiError("Calendar URL cannot be changed here.")
        target = name.strip().lower()
        with self._lock:
            local = self._local()
            matched = next(
                (
                    calendar
                    for calendar in local
                    if calendar.event_type == target
                ),
                None,
            )
            if matched is None:
                if any(
                    calendar.event_type == target
                    for calendar in self._calendars
                ):
                    raise ApiError(
                        "This calendar is defined in the clock's settings file "
                        "and cannot be edited here.",
                        409,
                    )
                raise ApiError("Calendar not found.", 404)
            new_name = matched.name
            if "name" in payload:
                raw_name = payload["name"]
                if not isinstance(raw_name, str):
                    raise ApiError("Calendar name is required.")
                new_name = raw_name.strip()
                if not new_name:
                    raise ApiError("Calendar name is required.")
                if len(new_name) > MAX_NAME_LENGTH:
                    raise ApiError(
                        f"Calendar name is too long (max {MAX_NAME_LENGTH} characters)."
                    )
                if any(ord(character) < 32 for character in new_name):
                    raise ApiError("Calendar name contains control characters.")
                for calendar in self._calendars:
                    if calendar is matched:
                        continue
                    if calendar.event_type == new_name.lower():
                        raise ApiError(
                            f"A calendar named '{new_name}' is already configured.",
                            409,
                        )
            minutes_before = matched.minutes_before
            if "minutes_before" in payload:
                value = payload["minutes_before"]
                if not isinstance(value, int) or isinstance(value, bool):
                    raise ApiError("'minutes_before' must be an integer.")
                if not 0 <= value <= 720:
                    raise ApiError(
                        "'minutes_before' must be between 0 and 720."
                    )
                minutes_before = value
            auto_alarm = matched.auto_alarm
            if "auto_alarm" in payload:
                if not isinstance(payload["auto_alarm"], bool):
                    raise ApiError("'auto_alarm' must be true or false.")
                auto_alarm = payload["auto_alarm"]
            sound = matched.sound
            if "sound" in payload:
                try:
                    sound = normalize_sound_name(payload["sound"])
                except ValueError as error:
                    raise ApiError(str(error)) from error
                if not self.sounds.exists(sound):
                    raise ApiError(
                        "'sound' must be one of: "
                        + ", ".join(self.sounds.names())
                    )
            updated_match = replace(
                matched,
                name=new_name,
                minutes_before=minutes_before,
                auto_alarm=auto_alarm,
                sound=sound,
            )
            updated_local = tuple(
                updated_match if calendar is matched else calendar
                for calendar in local
            )
            updated = tuple(
                updated_match if calendar is matched else calendar
                for calendar in self._calendars
            )
            self._commit(updated, updated_local)
        LOG.info("Calendar updated via web: %s", updated_match.name)
        return updated_match

    def remove_calendar(self, name: str) -> str:
        target = name.strip().lower()
        with self._lock:
            local = self._local()
            matched = next(
                (
                    calendar
                    for calendar in local
                    if calendar.event_type == target
                ),
                None,
            )
            if matched is None:
                if any(
                    calendar.event_type == target
                    for calendar in self._calendars
                ):
                    raise ApiError(
                        "This calendar is defined in the clock's settings file "
                        "and cannot be removed here.",
                        409,
                    )
                raise ApiError("Calendar not found.", 404)

            remaining_local = tuple(
                calendar for calendar in local if calendar is not matched
            )
            remaining = tuple(
                calendar
                for calendar in self._calendars
                if calendar is not matched
            )
            previous_url = matched.resolved_url()
            if matched.url_env:
                try:
                    delete_env_value(self.env_path, matched.url_env)
                except (OSError, ValueError) as error:
                    LOG.warning(
                        "Could not remove calendar URL from env file: %s",
                        type(error).__name__,
                    )
                    raise ApiError(
                        "The clock could not remove the calendar URL. Check "
                        "the clock's environment file permissions.",
                        500,
                    ) from error
            try:
                self._commit(remaining, remaining_local)
            except Exception:
                if matched.url_env and previous_url:
                    try:
                        set_env_value(
                            self.env_path, matched.url_env, previous_url
                        )
                    except (OSError, ValueError):
                        LOG.warning(
                            "Could not restore calendar URL env entry"
                        )
                raise
            if matched.url_env:
                os.environ.pop(matched.url_env, None)
        LOG.info("Calendar removed via web: %s", matched.name)
        return matched.name

    def request_sync(self) -> None:
        if self.sync is None:
            raise ApiError("Calendar sync is not running on the clock.", 503)
        self.sync.request_refresh()
        LOG.info("Web request scheduled an immediate calendar sync")

    def payload(self) -> dict[str, Any]:
        calendars = self.calendars
        sync = self.sync
        return {
            "ok": True,
            "calendars": [
                calendar_public_payload(calendar) for calendar in calendars
            ],
            "lastSyncedAt": (
                sync.last_synced_at.isoformat()
                if sync is not None and sync.last_synced_at is not None
                else None
            ),
            "lastError": (sync.last_error if sync is not None else ""),
        }


class SettingsManager:
    """Read and update clock settings saved to the config file."""

    def __init__(
        self,
        settings_path: str | Path,
        settings: Settings,
        *,
        sounds: Optional[SoundLibrary] = None,
        on_change: Optional[Callable[[Settings], None]] = None,
        settings_provider: Optional[Callable[[], Settings]] = None,
    ):
        self.settings_path = Path(settings_path)
        self._settings = settings
        self.sounds = sounds if sounds is not None else SoundLibrary()
        self._on_change = on_change
        self._settings_provider = settings_provider
        self._lock = threading.Lock()

    def current(self) -> Settings:
        if self._settings_provider is not None:
            try:
                return self._settings_provider()
            except Exception:
                pass
        return self._settings

    def payload(self) -> dict[str, Any]:
        settings = self.current()
        data = settings_payload(settings)
        data["ok"] = True
        data["fonts"] = list(FONT_TYPES)
        return data

    @staticmethod
    def _int_value(
        name: str, value: Any, minimum: int, maximum: int
    ) -> int:
        if not isinstance(value, int) or isinstance(value, bool):
            raise ApiError(f"'{name}' must be an integer.")
        if not minimum <= value <= maximum:
            raise ApiError(
                f"'{name}' must be between {minimum} and {maximum}."
            )
        return value

    def update(self, payload: Any) -> Settings:
        if not isinstance(payload, dict):
            raise ApiError("Expected a JSON object.")
        allowed = {
            "timezone",
            "snooze_minutes",
            "audio_volume",
            "font",
            "default_alarm",
            "backlight",
            "latitude",
            "longitude",
            "night_auto",
            "city",
            "state",
            "country",
            "locations",
        }
        unknown = sorted(set(payload) - allowed)
        if unknown:
            raise ApiError("Unknown setting: " + ", ".join(unknown))
        with self._lock:
            current = self.current()
            changes: dict[str, Any] = {}

            if "timezone" in payload:
                timezone = payload["timezone"]
                if not isinstance(timezone, str) or not timezone.strip():
                    raise ApiError("'timezone' must be an IANA timezone name.")
                try:
                    resolve_timezone(timezone)
                except ValueError as error:
                    raise ApiError(str(error)) from error
                changes["timezone"] = timezone.strip()

            if "snooze_minutes" in payload:
                changes["snooze_minutes"] = self._int_value(
                    "snooze_minutes", payload["snooze_minutes"], 1, 60
                )

            if "audio_volume" in payload:
                changes["audio_volume"] = self._int_value(
                    "audio_volume", payload["audio_volume"], 0, 100
                )

            if "font" in payload:
                try:
                    changes["font"] = validate_font(payload["font"])
                except ValueError as error:
                    raise ApiError(str(error)) from error

            if "latitude" in payload:
                latitude = payload["latitude"]
                if latitude is None:
                    changes["latitude"] = None
                elif isinstance(latitude, bool) or not isinstance(
                    latitude, (int, float)
                ):
                    raise ApiError("'latitude' must be a number.")
                elif not -90 <= float(latitude) <= 90:
                    raise ApiError("'latitude' must be between -90 and 90.")
                else:
                    changes["latitude"] = float(latitude)

            if "longitude" in payload:
                longitude = payload["longitude"]
                if longitude is None:
                    changes["longitude"] = None
                elif isinstance(longitude, bool) or not isinstance(
                    longitude, (int, float)
                ):
                    raise ApiError("'longitude' must be a number.")
                elif not -180 <= float(longitude) <= 180:
                    raise ApiError(
                        "'longitude' must be between -180 and 180."
                    )
                else:
                    changes["longitude"] = float(longitude)

            if "night_auto" in payload:
                if not isinstance(payload["night_auto"], bool):
                    raise ApiError("'night_auto' must be true or false.")
                changes["night_auto"] = payload["night_auto"]

            for field in ("city", "state", "country"):
                if field in payload:
                    value = payload[field]
                    if not isinstance(value, str):
                        raise ApiError(f"'{field}' must be text.")
                    value = value.strip()
                    if len(value) > 100:
                        raise ApiError(
                            f"'{field}' must be 100 characters or fewer."
                        )
                    changes[field] = value

            if "locations" in payload:
                try:
                    changes["locations"] = parse_locations(
                        payload["locations"]
                    )
                except SettingsError as error:
                    raise ApiError(str(error)) from error

            if "default_alarm" in payload:
                raw = payload["default_alarm"]
                if not isinstance(raw, dict):
                    raise ApiError("'default_alarm' must be an object.")
                alarm = current.default_alarm
                at = alarm.at
                enabled = alarm.enabled
                sound = alarm.sound
                if "time" in raw:
                    try:
                        at = parse_time(raw["time"])
                    except SettingsError as error:
                        raise ApiError(str(error)) from error
                if "enabled" in raw:
                    if not isinstance(raw["enabled"], bool):
                        raise ApiError(
                            "'default_alarm.enabled' must be true or false."
                        )
                    enabled = raw["enabled"]
                if "sound" in raw:
                    try:
                        sound = normalize_sound_name(raw["sound"])
                    except ValueError as error:
                        raise ApiError(str(error)) from error
                    if not self.sounds.exists(sound):
                        raise ApiError(
                            "'sound' must be one of: "
                            + ", ".join(self.sounds.names())
                        )
                changes["default_alarm"] = DefaultAlarmSetting(
                    at=at, enabled=enabled, sound=sound
                )

            if "backlight" in payload:
                raw = payload["backlight"]
                if not isinstance(raw, dict):
                    raise ApiError("'backlight' must be an object.")
                allowed_backlight = {
                    "enabled",
                    "brightness",
                    "night_brightness",
                    "night_dimming",
                    "night_start",
                    "night_end",
                    "wake_seconds",
                }
                unknown_backlight = sorted(set(raw) - allowed_backlight)
                if unknown_backlight:
                    raise ApiError(
                        "Unknown display setting: "
                        + ", ".join(unknown_backlight)
                    )
                current_bl = current.backlight
                values: dict[str, Any] = {}
                if "enabled" in raw:
                    if not isinstance(raw["enabled"], bool):
                        raise ApiError(
                            "'backlight.enabled' must be true or false."
                        )
                    values["enabled"] = raw["enabled"]
                if "brightness" in raw:
                    values["brightness"] = self._int_value(
                        "brightness", raw["brightness"], 1, 100
                    )
                if "night_brightness" in raw:
                    values["night_brightness"] = self._int_value(
                        "night_brightness",
                        raw["night_brightness"],
                        0,
                        100,
                    )
                if "night_start" in raw:
                    try:
                        values["night_start"] = parse_time(raw["night_start"])
                    except SettingsError as error:
                        raise ApiError(str(error)) from error
                if "night_end" in raw:
                    try:
                        values["night_end"] = parse_time(raw["night_end"])
                    except SettingsError as error:
                        raise ApiError(str(error)) from error
                if "wake_seconds" in raw:
                    values["wake_seconds"] = self._int_value(
                        "wake_seconds", raw["wake_seconds"], 0, 300
                    )
                if "night_dimming" in raw:
                    if not isinstance(raw["night_dimming"], bool):
                        raise ApiError(
                            "'night_dimming' must be true or false."
                        )
                    if not raw["night_dimming"]:
                        values["night_brightness"] = values.get(
                            "brightness", current_bl.brightness
                        )
                changes["backlight"] = replace(current_bl, **values)

            updated = replace(current, **changes)
            updated = sync_night_times(updated)
            try:
                save_settings(updated, self.settings_path)
            except OSError as error:
                raise ApiError(
                    "The clock could not save the settings.", 500
                ) from error
            self._settings = updated
            if self._on_change is not None:
                try:
                    self._on_change(updated)
                except Exception:
                    LOG.exception("Could not apply settings change")
            LOG.info("Settings updated from web: %s", ", ".join(changes))
            return updated


class _CalendarRequestHandler(BaseHTTPRequestHandler):
    """Request handler shared by the API server (one per bound server)."""

    manager: CalendarManager
    wifi: Optional[WifiManager] = None
    sound_preview: Optional[SoundPreview] = None
    settings_manager: Optional[SettingsManager] = None
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        LOG.debug("%s - %s", self.address_string(), format % args)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self, max_bytes: int) -> bytes:
        length_header = self.headers.get("Content-Length")
        if length_header is None:
            return b""
        try:
            length = int(length_header)
        except ValueError as error:
            raise ApiError("Invalid Content-Length header.") from error
        if length < 0 or length > max_bytes:
            raise ApiError("Request body is too large.", 413)
        return self.rfile.read(length)

    def _read_json(self) -> Any:
        raw = self._read_body(MAX_BODY_BYTES)
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ApiError("Invalid JSON body.") from error

    def _handle(self, method: str) -> None:
        path = urllib.parse.urlsplit(self.path).path.rstrip("/") or "/"
        try:
            if method == "GET" and path in ("/", "/health"):
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "service": "oz64-clock",
                        "calendars": len(self.manager.calendars),
                    },
                )
                return

            if method == "GET" and path == "/api/calendars":
                self._send_json(200, self.manager.payload())
                return

            if method == "POST" and path == "/api/calendars":
                calendar = self.manager.add_calendar(self._read_json())
                self._send_json(
                    201,
                    {
                        "ok": True,
                        "calendar": calendar_public_payload(calendar),
                    },
                )
                return

            if method == "POST" and path == "/api/calendars/sync":
                self.manager.request_sync()
                self._send_json(
                    202,
                    {
                        "ok": True,
                        "message": "Calendar sync requested.",
                    },
                )
                return

            prefix = "/api/calendars/"
            if method == "DELETE" and path.startswith(prefix):
                name = urllib.parse.unquote(path[len(prefix) :])
                if not name.strip():
                    raise ApiError("Calendar name is required.")
                removed = self.manager.remove_calendar(name)
                self._send_json(200, {"ok": True, "removed": removed})
                return

            if method in ("POST", "PUT") and path.startswith(prefix):
                name = urllib.parse.unquote(path[len(prefix) :])
                if not name.strip():
                    raise ApiError("Calendar name is required.")
                calendar = self.manager.update_calendar(
                    name, self._read_json()
                )
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "calendar": calendar_public_payload(calendar),
                    },
                )
                return

            if method == "GET" and path == "/api/sounds":
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "sounds": self.manager.sounds.list(),
                    },
                )
                return

            if method == "POST" and path == "/api/sounds":
                query = urllib.parse.parse_qs(
                    urllib.parse.urlsplit(self.path).query
                )
                raw_name = (query.get("name") or [""])[0]
                data = self._read_body(MAX_SOUND_BYTES)
                try:
                    sound = self.manager.sounds.add(raw_name, data)
                except SoundError as error:
                    raise ApiError(error.message, error.status) from error
                self._send_json(201, {"ok": True, "sound": sound})
                return

            sounds_prefix = "/api/sounds/"
            if (
                method == "POST"
                and path.startswith(sounds_prefix)
                and path.endswith("/test")
            ):
                raw_name = urllib.parse.unquote(
                    path[len(sounds_prefix) : -len("/test")]
                )
                if not raw_name.strip():
                    raise ApiError("Sound name is required.")
                try:
                    normalized = normalize_sound_name(raw_name)
                except ValueError as error:
                    raise ApiError(str(error)) from error
                if not self.manager.sounds.exists(normalized):
                    raise ApiError("Sound not found.", 404)
                preview = self.sound_preview
                if preview is None:
                    raise ApiError(
                        "Sound preview is not available on this clock.", 503
                    )
                try:
                    preview.play(normalized, 5.0)
                except (OSError, ValueError) as error:
                    raise ApiError("Could not play the sound on the clock.", 500) from error
                played_seconds = round(
                    float(getattr(preview, "last_playback_seconds", 5.0)), 2
                )
                if played_seconds <= 0:
                    played_seconds = 5.0
                self._send_json(
                    202,
                    {
                        "ok": True,
                        "playing": normalized,
                        "seconds": played_seconds,
                    },
                )
                return

            sounds_prefix = "/api/sounds/"
            if method == "DELETE" and path.startswith(sounds_prefix):
                raw_name = urllib.parse.unquote(
                    path[len(sounds_prefix) :]
                )
                if not raw_name.strip():
                    raise ApiError("Sound name is required.")
                try:
                    normalized = normalize_sound_name(raw_name)
                except ValueError as error:
                    raise ApiError(str(error)) from error
                for calendar in self.manager.calendars:
                    if calendar.sound == normalized:
                        raise ApiError(
                            f"Sound '{normalized}' is used by calendar "
                            f"'{calendar.name}' and cannot be removed.",
                            409,
                        )
                try:
                    removed = self.manager.sounds.delete(normalized)
                except SoundError as error:
                    raise ApiError(error.message, error.status) from error
                self._send_json(200, {"ok": True, "removed": removed})
                return

            if method == "GET" and path == "/api/settings":
                if self.settings_manager is None:
                    raise ApiError(
                        "Settings management is not available on this clock.",
                        503,
                    )
                self._send_json(200, self.settings_manager.payload())
                return

            if method == "POST" and path == "/api/settings":
                if self.settings_manager is None:
                    raise ApiError(
                        "Settings management is not available on this clock.",
                        503,
                    )
                self.settings_manager.update(self._read_json())
                self._send_json(200, self.settings_manager.payload())
                return

            if method == "GET" and path == "/api/wifi":
                if self.wifi is None:
                    raise ApiError(
                        "Wi-Fi management is not available on this clock.",
                        503,
                    )
                try:
                    networks = self.wifi.list_networks()
                except WifiError as error:
                    raise ApiError(str(error), 502) from error
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "networks": [
                            network.payload() for network in networks
                        ],
                    },
                )
                return

            if method == "POST" and path == "/api/wifi/add":
                if self.wifi is None:
                    raise ApiError(
                        "Wi-Fi management is not available on this clock.",
                        503,
                    )
                payload = self._read_json()
                ssid = payload.get("ssid") if isinstance(payload, dict) else None
                password = (
                    payload.get("password", "")
                    if isinstance(payload, dict)
                    else ""
                )
                if not isinstance(ssid, str) or not ssid.strip():
                    raise ApiError("Network name is required.")
                if not isinstance(password, str):
                    raise ApiError("Password must be text.")
                try:
                    networks = self.wifi.add_network(ssid, password)
                except WifiError as error:
                    raise ApiError(str(error), 400) from error
                self._send_json(
                    201,
                    {
                        "ok": True,
                        "networks": [
                            network.payload() for network in networks
                        ],
                    },
                )
                return

            if method == "POST" and path == "/api/wifi/order":
                if self.wifi is None:
                    raise ApiError(
                        "Wi-Fi management is not available on this clock.",
                        503,
                    )
                payload = self._read_json()
                order = (
                    payload.get("order")
                    if isinstance(payload, dict)
                    else None
                )
                if not isinstance(order, list):
                    raise ApiError("'order' must be a list of network ids.")
                try:
                    networks = self.wifi.reorder(order)
                except WifiError as error:
                    raise ApiError(str(error), 400) from error
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "networks": [
                            network.payload() for network in networks
                        ],
                    },
                )
                return

            raise ApiError("Not found.", 404)
        except ApiError as error:
            self._send_json(
                error.status, {"ok": False, "error": error.message}
            )
        except Exception:  # Never let a request kill the clock.
            LOG.exception("Unhandled calendar API error")
            self._send_json(
                500, {"ok": False, "error": "Internal server error."}
            )

    def do_GET(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    def do_PUT(self) -> None:
        self._handle("PUT")

    def do_DELETE(self) -> None:
        self._handle("DELETE")


class ClockWebServer:
    """Run the calendar API on a background thread."""

    def __init__(
        self,
        manager: CalendarManager,
        host: str = "0.0.0.0",
        port: int = 8080,
        wifi: Optional[WifiManager] = None,
        sound_preview: Optional[SoundPreview] = None,
        settings_manager: Optional[SettingsManager] = None,
    ):
        handler = type(
            "_BoundCalendarHandler",
            (_CalendarRequestHandler,),
            {
                "manager": manager,
                "wifi": wifi,
                "sound_preview": sound_preview,
                "settings_manager": settings_manager,
            },
        )
        self._httpd = ThreadingHTTPServer((host, port), handler)
        self._httpd.daemon_threads = True
        self.host, self.port = self._httpd.server_address[:2]
        self._thread: Optional[threading.Thread] = None
        self._started = False

    @property
    def address(self) -> str:
        return f"http://{self.host}:{self.port}"

    def start(self) -> None:
        if self._started:
            return
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            name="calendar-api",
            daemon=True,
        )
        self._thread.start()
        self._started = True

    def close(self) -> None:
        if not self._started:
            self._httpd.server_close()
            return
        self._httpd.shutdown()
        self._httpd.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
        self._started = False

    def __enter__(self) -> "ClockWebServer":
        self.start()
        return self

    def __exit__(self, *_exc_info: object) -> None:
        self.close()
