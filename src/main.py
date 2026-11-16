"""Application entry point for the Oz64 framebuffer clock."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional, Sequence

from .alarm import AlarmController, NullAlarmSound
from .app import ClockApp
from .audio import ToneAlarm
from .buttons import Button, ButtonError, open_button_reader
from .clock import Clock, FixedClock, resolve_timezone
from .display import Canvas, DisplayError, FramebufferDevice, swap_red_blue
from .settings import DEFAULT_CONFIG_PATH, SettingsError, load_settings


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

    try:
        settings = load_settings(args.config)
    except SettingsError as error:
        logging.error("%s", error)
        return 2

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
    use_sound = settings.sound and not args.no_sound and not preview
    sound = ToneAlarm() if use_sound else NullAlarmSound()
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

    app: Optional[ClockApp] = None
    try:
        app = ClockApp(
            framebuffer,
            settings,
            clock,
            alarm_controller=controller,
            buttons=buttons,
            settings_path=args.config,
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

        if args.test_alarm:
            controller.force_ring(clock.now())

        logging.info(
            "Clock running: timezone=%s, rotation=%s, event_alarms=%s, buttons=%s, sound=%s",
            settings.timezone or "local",
            settings.rotation,
            len(settings.event_alarms),
            "on" if buttons is not None else "off",
            "on" if use_sound else "off",
        )
        app.run(max_frames=frames)
        return 0
    except (DisplayError, ValueError) as error:
        logging.error("%s", error)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        if app is not None:
            app.close()
        else:
            if buttons is not None:
                buttons.close()
            controller.close()
        if framebuffer is not None:
            framebuffer.close()


if __name__ == "__main__":
    raise SystemExit(main())
