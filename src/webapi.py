"""Small LAN HTTP API for managing the clock's calendar sources.

The setup website uses this API to add and remove Google Calendar iCal feeds
without editing files over SSH.  It runs in a background thread next to the
normal clock loop and uses only the Python standard library.

Secret iCal URLs are write-only: they are accepted on ``POST /api/calendars``,
saved to ``config/calendars.local.json`` with owner-only permissions, and never
included in a response.
"""

from __future__ import annotations

import json
import logging
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Optional

from .audio import ALARM_SOUND_NAMES
from .calendar_sync import CalendarSync
from .settings import (
    CalendarSetting,
    LOCAL_CALENDARS_PATH,
    calendar_public_payload,
    save_local_calendars,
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
    payload: Any, existing: tuple[CalendarSetting, ...]
) -> CalendarSetting:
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
            "'sound' must be one of: " + ", ".join(ALARM_SOUND_NAMES)
        )
    sound = raw_sound.strip().lower()
    if sound not in ALARM_SOUND_NAMES:
        raise ApiError(
            "'sound' must be one of: " + ", ".join(ALARM_SOUND_NAMES)
        )

    return CalendarSetting(
        name=name,
        url=url,
        minutes_before=minutes_before,
        auto_alarm=auto_alarm,
        sound=sound,
        local=True,
    )


class CalendarManager:
    """Own the effective calendar list and persist calendars added on the web."""

    def __init__(
        self,
        calendars: tuple[CalendarSetting, ...],
        local_path: str | Path = LOCAL_CALENDARS_PATH,
        *,
        on_change: Optional[Callable[[tuple[CalendarSetting, ...]], None]] = None,
        sync: Optional[CalendarSync] = None,
    ):
        self._calendars = tuple(calendars)
        self.local_path = Path(local_path)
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

    def add_calendar(self, payload: Any) -> CalendarSetting:
        with self._lock:
            calendar = _validate_new_calendar(payload, self._calendars)
            local = self._local() + (calendar,)
            self._commit(self._calendars + (calendar,), local)
        LOG.info("Web calendar added: %s", calendar.name)
        return calendar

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
            self._commit(remaining, remaining_local)
        LOG.info("Web calendar removed: %s", matched.name)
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


class _CalendarRequestHandler(BaseHTTPRequestHandler):
    """Request handler shared by the API server (one per bound server)."""

    manager: CalendarManager
    wifi: Optional[WifiManager] = None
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

    def _read_json(self) -> Any:
        length_header = self.headers.get("Content-Length")
        if length_header is None:
            return {}
        try:
            length = int(length_header)
        except ValueError as error:
            raise ApiError("Invalid Content-Length header.") from error
        if length < 0 or length > MAX_BODY_BYTES:
            raise ApiError("Request body is too large.", 413)
        raw = self.rfile.read(length)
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
    ):
        handler = type(
            "_BoundCalendarHandler",
            (_CalendarRequestHandler,),
            {"manager": manager, "wifi": wifi},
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
