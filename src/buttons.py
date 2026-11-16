"""GPIO push-button input for the alarm clock.

The Oz64 exposes buttons through the Linux GPIO character device.  This module
speaks the GPIO v2 uAPI directly so the clock does not need libgpiod Python
bindings or any third-party package.  Buttons are wired active-low: one side
to the GPIO line, the other to ground, with an external 10 kOhm pull-up.
"""

from __future__ import annotations

import argparse
import ctypes
import errno
import fcntl
import logging
import os
import struct
import time
from enum import Enum
from pathlib import Path
from typing import Mapping, Optional, Protocol, Sequence

LOG = logging.getLogger(__name__)


class Button(str, Enum):
    """The physical buttons on the clock."""

    SNOOZE = "snooze"
    TOGGLE = "toggle"
    SCHEDULE = "schedule"


class ButtonError(RuntimeError):
    """Raised when a GPIO button device cannot be used."""


# Linux GPIO v2 uAPI constants (include/uapi/linux/gpio.h).
GPIO_MAX_NAME_SIZE = 32
GPIO_V2_LINES_MAX = 64
GPIO_V2_LINE_NUM_ATTRS_MAX = 10

GPIO_V2_LINE_FLAG_ACTIVE_LOW = 1 << 1
GPIO_V2_LINE_FLAG_INPUT = 1 << 2
GPIO_V2_LINE_FLAG_BIAS_PULL_UP = 1 << 8

GPIO_GET_CHIPINFO_IOCTL = 0x8044B401
GPIO_V2_GET_LINE_IOCTL = 0xC250B407
GPIO_V2_LINE_GET_VALUES_IOCTL = 0xC010B40E


class _ChipInfo(ctypes.Structure):
    _fields_ = [
        ("name", ctypes.c_char * GPIO_MAX_NAME_SIZE),
        ("label", ctypes.c_char * GPIO_MAX_NAME_SIZE),
        ("lines", ctypes.c_uint32),
    ]


class _LineAttribute(ctypes.Structure):
    _fields_ = [
        ("id", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
        ("values", ctypes.c_uint64),
    ]


class _LineConfigAttribute(ctypes.Structure):
    _fields_ = [
        ("attr", _LineAttribute),
        ("mask", ctypes.c_uint64),
    ]


class _LineConfig(ctypes.Structure):
    _fields_ = [
        ("flags", ctypes.c_uint64),
        ("num_attrs", ctypes.c_uint32),
        ("padding", ctypes.c_uint32 * 5),
        ("attrs", _LineConfigAttribute * GPIO_V2_LINE_NUM_ATTRS_MAX),
    ]


class _LineRequest(ctypes.Structure):
    _fields_ = [
        ("offsets", ctypes.c_uint32 * GPIO_V2_LINES_MAX),
        ("consumer", ctypes.c_char * GPIO_MAX_NAME_SIZE),
        ("config", _LineConfig),
        ("num_lines", ctypes.c_uint32),
        ("event_buffer_size", ctypes.c_uint32),
        ("padding", ctypes.c_uint32 * 5),
        ("fd", ctypes.c_int32),
    ]


class _LineValues(ctypes.Structure):
    _fields_ = [
        ("bits", ctypes.c_uint64),
        ("mask", ctypes.c_uint64),
    ]


# Sanity-check the ctypes layouts against the kernel ABI.  A mismatch here is
# a programming error, not a hardware problem.
assert ctypes.sizeof(_ChipInfo) == 68
assert ctypes.sizeof(_LineRequest) == 592
assert ctypes.sizeof(_LineValues) == 16


class LineReader(Protocol):
    """Raw line states used by :class:`DebouncedButtonReader`."""

    def read(self) -> Mapping[Button, bool]:
        ...

    def close(self) -> None:
        ...


class ButtonPoller(Protocol):
    """Debounced button events."""

    def poll(self) -> list[Button]:
        ...

    def close(self) -> None:
        ...


def _chip_path(chip: str) -> str:
    path = str(chip)
    if path.startswith("/"):
        return path
    if path.startswith("gpiochip"):
        return f"/dev/{path}"
    if path.isdigit():
        return f"/dev/gpiochip{path}"
    return path


class GpioChipLineReader:
    """Read active-low buttons from a Linux GPIO character device."""

    def __init__(
        self,
        chip: str,
        offsets: Mapping[Button, int],
        consumer: str = "oz64-clock",
        bias_pull_up: bool = True,
    ):
        if not offsets:
            raise ButtonError("No GPIO lines were configured")
        if len(set(offsets.values())) != len(offsets):
            raise ButtonError("Each button must use a different GPIO line")

        self.path = _chip_path(chip)
        self.offsets: dict[Button, int] = {
            Button(name): int(offset) for name, offset in offsets.items()
        }
        self.consumer = consumer[: GPIO_MAX_NAME_SIZE - 1]
        self.chip_name = ""
        self.chip_label = ""
        self._fd: Optional[int] = None
        self._line_fd: Optional[int] = None

        if not Path(self.path).exists():
            raise ButtonError(
                f"GPIO chip {self.path} does not exist; check the 'buttons.chip' setting"
            )

        try:
            self._fd = os.open(self.path, os.O_RDWR | os.O_CLOEXEC)
        except OSError as error:
            raise ButtonError(f"Could not open {self.path}: {error}") from error

        try:
            self._read_chip_info()
            self._request_lines(bias_pull_up=bias_pull_up)
        except Exception:
            self.close()
            raise

    def _read_chip_info(self) -> None:
        assert self._fd is not None
        info = _ChipInfo()
        try:
            fcntl.ioctl(self._fd, GPIO_GET_CHIPINFO_IOCTL, info)
        except OSError as error:
            raise ButtonError(f"Could not read GPIO chip info: {error}") from error
        self.chip_name = info.name.decode("ascii", "replace")
        self.chip_label = info.label.decode("ascii", "replace")
        largest = max(self.offsets.values())
        if largest >= info.lines:
            raise ButtonError(
                f"{self.path} has {info.lines} lines, but line {largest} was requested"
            )

    def _request_lines(self, bias_pull_up: bool) -> None:
        assert self._fd is not None
        request = _LineRequest()
        for index, offset in enumerate(self.offsets.values()):
            request.offsets[index] = offset
        request.consumer = self.consumer.encode("ascii", "replace")
        request.num_lines = len(self.offsets)
        request.event_buffer_size = 0

        flags = GPIO_V2_LINE_FLAG_INPUT | GPIO_V2_LINE_FLAG_ACTIVE_LOW
        if bias_pull_up:
            flags |= GPIO_V2_LINE_FLAG_BIAS_PULL_UP
        request.config.flags = flags

        try:
            fcntl.ioctl(self._fd, GPIO_V2_GET_LINE_IOCTL, request)
        except OSError as error:
            if bias_pull_up:
                # The SG2000 pinctrl driver in this kernel accepts the request
                # but does not always apply internal bias.  External 10 kOhm
                # resistors are the documented wiring; retry without bias so an
                # older kernel can still use the buttons.
                LOG.debug("GPIO pull-up request failed (%s); retrying without bias", error)
                self._request_lines(bias_pull_up=False)
                return
            raise ButtonError(f"Could not request GPIO lines: {error}") from error

        self._line_fd = request.fd

    def read(self) -> dict[Button, bool]:
        if self._line_fd is None:
            raise ButtonError("GPIO lines are not open")
        values = _LineValues()
        values.mask = (1 << len(self.offsets)) - 1
        try:
            fcntl.ioctl(self._line_fd, GPIO_V2_LINE_GET_VALUES_IOCTL, values)
        except OSError as error:
            raise ButtonError(f"Could not read GPIO lines: {error}") from error
        return {
            button: bool((values.bits >> index) & 1)
            for index, button in enumerate(self.offsets)
        }

    def close(self) -> None:
        if self._line_fd is not None:
            try:
                os.close(self._line_fd)
            except OSError:
                pass
            self._line_fd = None
        if self._fd is not None:
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = None

    def __enter__(self) -> "GpioChipLineReader":
        return self

    def __exit__(self, *_exc_info: object) -> None:
        self.close()


class DebouncedButtonReader:
    """Turn raw active-low line states into debounced press events.

    ``samples`` is the number of consecutive identical polls required before a
    new state is accepted.  With the default 20 ms poll and 60 ms debounce,
    that is three samples (about 60 ms).
    """

    def __init__(self, reader: LineReader, samples: int = 3):
        self.reader = reader
        self.samples = max(1, int(samples))
        self._stable = {button: False for button in Button}
        self._candidate = dict(self._stable)
        self._counts = {button: 0 for button in Button}
        self._first_poll = True
        self._error_logged = False

    def poll(self) -> list[Button]:
        try:
            raw = self.reader.read()
        except (ButtonError, OSError) as error:
            if not self._error_logged:
                LOG.warning("Could not read buttons: %s", error)
                self._error_logged = True
            return []

        pressed: list[Button] = []
        for button in Button:
            down = bool(raw.get(button, False))

            if self._first_poll:
                self._stable[button] = down
                self._candidate[button] = down
                self._counts[button] = 0
                continue

            if down == self._candidate[button]:
                self._counts[button] += 1
            else:
                self._candidate[button] = down
                self._counts[button] = 1

            if (
                self._counts[button] >= self.samples
                and down != self._stable[button]
            ):
                self._stable[button] = down
                if down:
                    pressed.append(button)

        self._first_poll = False
        return pressed

    def close(self) -> None:
        self.reader.close()


def debounce_samples(debounce_ms: int, poll_ms: int) -> int:
    """Convert a debounce time into a number of polls."""
    if poll_ms <= 0:
        return 1
    return max(1, (debounce_ms + poll_ms - 1) // poll_ms)


def open_button_reader(
    chip: str,
    offsets: Mapping[Button, int],
    debounce_ms: int = 60,
    poll_ms: int = 20,
) -> DebouncedButtonReader:
    """Open the configured GPIO lines and return a debounced reader."""
    raw = GpioChipLineReader(chip, offsets)
    LOG.info(
        "Buttons on %s (%s): snooze=%s toggle=%s schedule=%s",
        raw.path,
        raw.chip_name or raw.chip_label or "unknown",
        raw.offsets[Button.SNOOZE],
        raw.offsets[Button.TOGGLE],
        raw.offsets[Button.SCHEDULE],
    )
    return DebouncedButtonReader(raw, debounce_samples(debounce_ms, poll_ms))


def _main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Watch the Oz64 clock buttons and print press events."
    )
    parser.add_argument("--chip", default="/dev/gpiochip1")
    parser.add_argument("--snooze", type=int, default=11)
    parser.add_argument("--toggle", type=int, default=12)
    parser.add_argument(
        "--schedule",
        "--cancel",
        dest="schedule",
        type=int,
        default=22,
        help="GPIO line for the blue schedule button (--cancel is an alias)",
    )
    parser.add_argument("--debounce-ms", type=int, default=60)
    parser.add_argument("--poll-ms", type=int, default=20)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    offsets = {
        Button.SNOOZE: args.snooze,
        Button.TOGGLE: args.toggle,
        Button.SCHEDULE: args.schedule,
    }
    try:
        reader = open_button_reader(
            args.chip, offsets, args.debounce_ms, args.poll_ms
        )
    except ButtonError as error:
        LOG.error("%s", error)
        return 1

    print("Watching buttons; press Ctrl+C to stop.")
    try:
        while True:
            for button in reader.poll():
                print(time.strftime("%H:%M:%S"), button.value.upper(), flush=True)
            time.sleep(max(0.005, args.poll_ms / 1000))
    except KeyboardInterrupt:
        return 0
    finally:
        reader.close()


if __name__ == "__main__":
    raise SystemExit(_main())
