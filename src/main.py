"""Application entry point for the Oz64 framebuffer clock."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional, Sequence

from .alarm import AlarmController, NullAlarmSound
from .app import ClockApp
from .audio import SoundPreview, ToneAlarm
from .backlight import (
    BacklightError,
    BacklightSchedule,
    PwmBacklight,
    brightness_for_time,
)
from .buttons import Button, ButtonError, open_button_reader
from .calendar_env import DEFAULT_CALENDAR_ENV_PATH
from .calendar_sync import CalendarSync
from .clock import Clock, FixedClock, resolve_timezone
from .display import Canvas, DisplayError, FramebufferDevice, swap_red_blue
from .settings import (
    DEFAULT_CONFIG_PATH,
    REPO_ROOT,
    SettingsError,
    load_settings,
    sync_night_times,
)
from .sounds import SoundLibrary
from .webapi import CalendarManager, ClockWebServer, SettingsManager
from .wifi import WifiManager


def _write_ppm(canvas: Canvas, path: str | Path) -> None:
    """Write the canvas as a binary PPM for previewing off the board."""
    pixels = canvas.pixels
    rgb = bytearray(canvas.width * canvas.height * 3)
    index = 0
    for offset in range(0, len(pixels), 2):
        value = swap_red_blue(pixels[offset] | (pixels[offset + 1] << 8))
        rgb[index] = ((value >> 11) & 0x1F) * 255 // 31
        rgb[index + 1] = ((value >> 5) & 0x3F) * 255 // 63
        rgb[index + 2] = (value & 0x1F) * 255 // 31
        index += 3
    header = f"P6\n{canvas.width} {canvas.height}\n255\n".encode("ascii")
    Path(path).write_bytes(header + bytes(rgb))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Show a large, NTP-synchronised clock on the Oz64 ST7796 framebuffer.",
    )
    parser.add_argument(
        "--config",
        default=str(DEFAULT_CONFIG_PATH),
        help=f"settings file (default: {DEFAULT_CONFIG_PATH})",
    )
    parser.add_argument(
        "--fb",
        default="/dev/fb0",
        help="framebuffer device (default: /dev/fb0)",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="draw one frame and exit",
    )
    parser.add_argument(
        "--frames",
        type=int,
        default=None,
        metavar="N",
        help="draw N frames and exit",
    )
    parser.add_argument(
        "--at",
        default=None,
        metavar="ISO_TIME",
        help="preview a fixed local time, for example 2026-11-13T14:30:00",
    )
    parser.add_argument(
        "--snapshot",
        default=None,
        metavar="FILE.ppm",
        help="write one frame to a PPM preview and exit",
    )
    parser.add_argument(
        "--screen",
        choices=("normal", "alarm", "summary", "schedule", "manual"),
        default="normal",
        help="screen to use for --snapshot (default: normal)",
    )
    parser.add_argument(
        "--no-fb",
        action="store_true",
        help="draw without opening the framebuffer (use with --snapshot)",
    )
    parser.add_argument(
        "--no-buttons",
        action="store_true",
        help="run without opening the GPIO buttons",
    )
    parser.add_argument(
        "--no-sound",
        action="store_true",
        help="run the alarm without trying to play a sound",
    )
    parser.add_argument(
        "--no-backlight",
        action="store_true",
        help="leave the display backlight alone",
    )
    parser.add_argument(
        "--no-web",
        action="store_true",
        help="run without the LAN calendar-management API",
    )
    parser.add_argument(
        "--sync-calendar",
        action="store_true",
        help="fetch the configured calendars once, cache them, and exit",
    )
    parser.add_argument(
        "--test-alarm",
        action="store_true",
        help="ring the next event alarm immediately (or a test alarm)",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="enable debug logging",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    config_path = Path(args.config)
    local_calendars_path = config_path.with_name("calendars.local.json")
    calendar_env_path = Path(
        os.environ.get(
            "OZ64_CLOCK_ENV_FILE", str(DEFAULT_CALENDAR_ENV_PATH)
        )
    )
    try:
        settings = load_settings(config_path, local_calendars_path)
    except SettingsError as error:
        logging.error("%s", error)
        return 2
    settings = sync_night_times(settings)

    timezone = resolve_timezone(settings.timezone)
    clock: Clock | FixedClock = Clock(timezone)
    if args.at:
        try:
            fixed = datetime.fromisoformat(args.at)
        except ValueError:
            logging.error("Could not parse --at value: %s", args.at)
            return 2
        if fixed.tzinfo is None:
            fixed = fixed.replace(tzinfo=timezone) if timezone else fixed.astimezone()
        clock = FixedClock(fixed)

    preview = args.snapshot is not None
    calendar_timezone = timezone or datetime.now().astimezone().tzinfo
    calendar_sources = tuple(settings.calendars)

    calendar_sync: Optional[CalendarSync] = None
    initial_events = ()
    # A normal run always creates the sync object, even with no calendars yet,
    # so the web API can add the first feed without restarting the service.
    if not preview or calendar_sources or args.sync_calendar:
        cache_path = REPO_ROOT / "data" / "calendar_events.json"
        calendar_sync = CalendarSync(
            calendar_sources,
            calendar_timezone,
            cache_path,
            refresh_seconds=settings.calendar_refresh_minutes * 60,
        )

    if args.sync_calendar:
        if not calendar_sources:
            logging.error(
                "No calendar sources configured. Add entries to 'calendars'."
            )
            return 2
        events = calendar_sync.refresh_once()
        if events is None:
            return 2
        print(f"Synced {len(events)} calendar events")
        for event in events:
            kind = f" [{event.event_type}]" if event.event_type else ""
            print(
                f"{event.start:%a %Y-%m-%d %H:%M}-"
                f"{event.end:%H:%M} {event.name}{kind}"
            )
        return 0

    if not preview and calendar_sync is not None:
        cached = calendar_sync.cached_events
        initial_events = cached if cached is not None else ()
        if not args.at:
            calendar_sync.start()

    use_sound = settings.sound and not args.no_sound and not preview
    sound_library = SoundLibrary()
    sound = (
        ToneAlarm(sounds=sound_library)
        if use_sound
        else NullAlarmSound()
    )
    if isinstance(sound, ToneAlarm):
        sound.set_volume(settings.audio_volume)
    sound_preview: Optional[SoundPreview] = (
        SoundPreview(sounds=sound_library) if use_sound else None
    )
    if sound_preview is not None:
        sound_preview.set_volume(settings.audio_volume)
    controller = AlarmController(
        settings,
        sound=sound,
        now=clock.now(),
    )

    buttons = None
    if not args.no_buttons and not preview:
        offsets = {
            Button.SNOOZE: settings.buttons.snooze,
            Button.TOGGLE: settings.buttons.toggle,
            Button.SCHEDULE: settings.buttons.schedule,
        }
        try:
            buttons = open_button_reader(
                settings.buttons.chip,
                offsets,
                settings.buttons.debounce_ms,
                settings.buttons.poll_ms,
            )
        except ButtonError as error:
            logging.warning("Buttons are unavailable: %s", error)
            logging.warning(
                "Use the install_service.sh udev rule or run as root to test them."
            )

    framebuffer: Optional[FramebufferDevice] = None
    if not args.no_fb:
        try:
            framebuffer = FramebufferDevice(args.fb, rotation=settings.rotation)
        except DisplayError as error:
            logging.error("%s", error)
            controller.close()
            if buttons is not None:
                buttons.close()
            return 1

    backlight: Optional[PwmBacklight] = None
    if (
        settings.backlight.enabled
        and not args.no_backlight
        and not preview
    ):
        try:
            initial_brightness = brightness_for_time(
                clock.now(),
                BacklightSchedule(
                    brightness=settings.backlight.brightness,
                    night_brightness=settings.backlight.night_brightness,
                    night_start=settings.backlight.night_start,
                    night_end=settings.backlight.night_end,
                ),
            )
            backlight = PwmBacklight(
                chip=settings.backlight.pwm_chip,
                channel=settings.backlight.pwm_channel,
                frequency_hz=settings.backlight.frequency_hz,
                initial_brightness=initial_brightness,
            )
        except (BacklightError, ValueError) as error:
            logging.warning("Backlight dimming is unavailable: %s", error)
            logging.warning(
                "Run scripts/backlight_setup.sh and see hardware/wiring.md. "
                "If BL is already on pin 12, the display will stay dark "
                "until the PWM channel is available."
            )

    app: Optional[ClockApp] = None
    web_server: Optional[ClockWebServer] = None
    try:
        app = ClockApp(
            framebuffer,
            settings,
            clock,
            alarm_controller=controller,
            buttons=buttons,
            events=initial_events,
            settings_path=args.config,
            calendar_sync=calendar_sync,
            backlight=backlight,
        )

        if args.snapshot:
            moment = clock.now()
            if args.screen == "alarm":
                app.preview_ringing(moment)
            elif args.screen == "summary":
                app.preview_summary(moment)
            elif args.screen == "schedule":
                app.preview_schedule(moment)
            elif args.screen == "manual":
                app.preview_manual_alarm(moment)
            else:
                app.render(moment)
            app.present()
            _write_ppm(app.canvas, args.snapshot)
            logging.info("Wrote %s preview to %s", args.screen, args.snapshot)
            return 0

        frames = 1 if args.once else args.frames
        if frames is not None and frames < 1:
            logging.error("--frames must be at least 1")
            return 2

        if (
            settings.web.enabled
            and not args.no_web
            and not args.at
            and not args.once
            and args.frames is None
        ):
            manager = CalendarManager(
                settings.calendars,
                local_calendars_path,
                env_path=calendar_env_path,
                sounds=sound_library,
                on_change=app.set_calendars,
                sync=calendar_sync,
            )

            def apply_clock_settings(updated_settings):
                if hasattr(sound, "set_volume"):
                    sound.set_volume(updated_settings.audio_volume)
                if sound_preview is not None:
                    sound_preview.set_volume(updated_settings.audio_volume)
                app.apply_settings(updated_settings)

            settings_manager = SettingsManager(
                Path(args.config),
                settings,
                sounds=sound_library,
                on_change=apply_clock_settings,
                settings_provider=lambda: app.settings,
            )
            try:
                web_server = ClockWebServer(
                    manager,
                    host=settings.web.host,
                    port=settings.web.port,
                    wifi=WifiManager(),
                    sound_preview=sound_preview,
                    settings_manager=settings_manager,
                )
                web_server.start()
                logging.info(
                    "Calendar web API listening on %s", web_server.address
                )
            except OSError as error:
                web_server = None
                logging.warning(
                    "Calendar web API unavailable on %s:%s: %s",
                    settings.web.host,
                    settings.web.port,
                    error,
                )

        if args.test_alarm:
            controller.force_ring(clock.now())

        logging.info(
            "Clock running: timezone=%s, rotation=%s, calendars=%s, "
            "buttons=%s, sound=%s, backlight=%s, web=%s",
            settings.timezone or "local",
            settings.rotation,
            len(settings.calendars),
            "on" if buttons is not None else "off",
            "on" if use_sound else "off",
            "dimmed" if backlight is not None else "fixed",
            web_server.address if web_server is not None else "off",
        )
        app.run(max_frames=frames)
        return 0
    except (DisplayError, ValueError) as error:
        logging.error("%s", error)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        if web_server is not None:
            web_server.close()
        if sound_preview is not None:
            sound_preview.close()
        if calendar_sync is not None:
            calendar_sync.stop()
        if app is not None:
            app.close()
        else:
            if buttons is not None:
                buttons.close()
            if backlight is not None:
                backlight.close()
            controller.close()
        if framebuffer is not None:
            framebuffer.close()


if __name__ == "__main__":
    raise SystemExit(main())
