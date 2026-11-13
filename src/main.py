"""Application entry point for the Oz64 framebuffer clock."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional, Sequence

from .app import ClockApp
from .clock import Clock, FixedClock, resolve_timezone
from .display import Canvas, DisplayError, FramebufferDevice
from .settings import DEFAULT_CONFIG_PATH, SettingsError, load_settings


def _write_ppm(canvas: Canvas, path: str | Path) -> None:
    """Write the canvas as a binary PPM for previewing off the board."""
    pixels = canvas.pixels
    rgb = bytearray(canvas.width * canvas.height * 3)
    index = 0
    for offset in range(0, len(pixels), 2):
        value = pixels[offset] | (pixels[offset + 1] << 8)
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
        "--no-fb",
        action="store_true",
        help="draw without opening the framebuffer (use with --snapshot)",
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

    framebuffer: Optional[FramebufferDevice] = None
    if not args.no_fb:
        try:
            framebuffer = FramebufferDevice(args.fb, rotation=settings.rotation)
        except DisplayError as error:
            logging.error("%s", error)
            return 1

    try:
        app = ClockApp(framebuffer, settings, clock)
        if args.snapshot:
            app.render()
            app.present()
            _write_ppm(app.canvas, args.snapshot)
            logging.info("Wrote preview to %s", args.snapshot)
            return 0

        frames = 1 if args.once else args.frames
        if frames is not None and frames < 1:
            logging.error("--frames must be at least 1")
            return 2

        logging.info(
            "Clock running: timezone=%s, rotation=%s, alarm=%s",
            settings.timezone or "local",
            settings.rotation,
            settings.alarm.at.strftime("%H:%M") if settings.alarm else "none",
        )
        app.run(max_frames=frames)
        return 0
    except (DisplayError, ValueError) as error:
        logging.error("%s", error)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        if framebuffer is not None:
            framebuffer.close()


if __name__ == "__main__":
    raise SystemExit(main())
