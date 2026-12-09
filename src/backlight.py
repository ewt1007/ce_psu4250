"""Backlight brightness control for the Oz64 clock display.

The 3.5-inch ST7796 panel's ``BL`` pin drives the backlight transistor, so a
PWM signal dims the display.  On the Oz64 header, physical pin 12 is
XGPIOB[19], which the SoC can mux to PWM[2].  The PWM channel is controlled
through the standard Linux sysfs interface, so no third-party package is
needed.
"""

from __future__ import annotations

import argparse
import logging
import time as time_module
from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path
from typing import Optional, Protocol, Sequence

LOG = logging.getLogger(__name__)

DEFAULT_PWM_ROOT = Path("/sys/class/pwm")
DEFAULT_CHIP = "pwmchip0"
DEFAULT_CHANNEL = 2
DEFAULT_FREQUENCY_HZ = 1000


class BacklightError(RuntimeError):
    """Raised when the PWM backlight cannot be controlled."""


class Backlight(Protocol):
    """A display backlight whose brightness can be set in percent."""

    def set_brightness(self, percent: int) -> None:
        ...

    def close(self) -> None:
        ...


@dataclass(frozen=True)
class BacklightSchedule:
    """Day/night brightness values used to choose a level."""

    brightness: int = 100
    night_brightness: int = 10
    night_start: time = time(22, 0)
    night_end: time = time(7, 0)


def brightness_for_time(moment: datetime, schedule: BacklightSchedule) -> int:
    """Return the configured brightness for a local time.

    ``night_start`` may be later than ``night_end`` for a window that crosses
    midnight.  Equal start and end times mean the day brightness all day.
    """
    current = moment.time()
    start = schedule.night_start
    end = schedule.night_end
    if start == end:
        return schedule.brightness
    if start < end:
        night = start <= current < end
    else:
        night = current >= start or current < end
    return schedule.night_brightness if night else schedule.brightness


def _normalize_chip(chip: int | str) -> str:
    if isinstance(chip, bool):
        raise BacklightError("PWM chip must be an integer or a name such as pwmchip0")
    if isinstance(chip, int):
        if not 0 <= chip <= 15:
            raise BacklightError("PWM chip number must be between 0 and 15")
        return f"pwmchip{chip}"
    if isinstance(chip, str):
        name = chip.strip()
        if not name or "/" in name or name in (".", ".."):
            raise BacklightError("PWM chip must be a name such as pwmchip0")
        return name
    raise BacklightError("PWM chip must be an integer or a name such as pwmchip0")


class PwmBacklight:
    """Control a PWM channel through ``/sys/class/pwm``.

    The constructor exports the channel if necessary, sets the period and
    initial brightness, and enables the output.  ``close`` deliberately leaves
    the PWM running so a service restart does not blank the display.
    """

    def __init__(
        self,
        chip: int | str = DEFAULT_CHIP,
        channel: int = DEFAULT_CHANNEL,
        frequency_hz: int = DEFAULT_FREQUENCY_HZ,
        initial_brightness: int = 100,
        root: str | Path = DEFAULT_PWM_ROOT,
    ):
        if isinstance(channel, bool) or not isinstance(channel, int):
            raise BacklightError("PWM channel must be an integer")
        if not 0 <= channel <= 15:
            raise BacklightError("PWM channel must be between 0 and 15")
        if isinstance(frequency_hz, bool) or not isinstance(frequency_hz, int):
            raise BacklightError("PWM frequency must be an integer")
        if not 100 <= frequency_hz <= 50000:
            raise BacklightError("PWM frequency must be between 100 and 50000 Hz")

        self.root = Path(root)
        self.chip = _normalize_chip(chip)
        self.channel = channel
        self.frequency_hz = frequency_hz
        self.chip_path = self._find_chip_path()
        self.channel_path = self.chip_path / f"pwm{channel}"
        self.period_ns = max(2, 1_000_000_000 // frequency_hz)
        self._current: Optional[int] = None

        self._export()
        self._configure(initial_brightness)

    def _find_chip_path(self) -> Path:
        """Find the chip directory, accepting the vendor's pwmprocessor name."""
        direct = self.root / self.chip
        if direct.is_dir():
            return direct
        if self.chip.startswith("pwmchip"):
            alias = self.root / (
                "pwmprocessor" + self.chip[len("pwmchip") :]
            )
            if alias.is_dir():
                return alias
        elif self.chip.startswith("pwmprocessor"):
            alias = self.root / ("pwmchip" + self.chip[len("pwmprocessor") :])
            if alias.is_dir():
                return alias
        return direct

    def _export(self) -> None:
        if self.channel_path.is_dir():
            return
        if not self.chip_path.is_dir():
            raise BacklightError(
                f"PWM chip {self.chip_path} is missing. Load the PWM module "
                "and run scripts/backlight_setup.sh."
            )
        export = self.chip_path / "export"
        if not export.exists():
            raise BacklightError(f"PWM export file {export} is missing")
        export_error: Optional[OSError] = None
        try:
            export.write_text(f"{self.channel}\n")
        except OSError as error:
            # EBUSY means another process exported it between the check and
            # the write; the wait below will find the channel either way.
            export_error = error
            LOG.debug("PWM export write failed: %s", error)

        for _ in range(50):
            if self.channel_path.is_dir():
                return
            time_module.sleep(0.01)
        detail = f" ({export_error})" if export_error is not None else ""
        raise BacklightError(
            f"PWM channel {self.channel_path} did not appear after export{detail}; "
            "check the PWM module and pinmux."
        )

    def _configure(self, initial_brightness: int) -> None:
        # Disable and clear the duty before changing the period, so an older
        # duty cycle cannot be larger than the new period.
        try:
            self._write("enable", 0)
        except BacklightError:
            # Some kernels do not allow writing enable until period/duty exist;
            # the writes below will report the real problem.
            pass
        try:
            self._write("duty_cycle", 0)
        except BacklightError:
            pass
        self._write("period", self.period_ns)
        self._current = None
        self.set_brightness(initial_brightness)

    def _write(self, name: str, value: int) -> None:
        path = self.channel_path / name
        try:
            path.write_text(f"{int(value)}\n")
        except OSError as error:
            raise BacklightError(f"Could not write {path}: {error}") from error

    def set_brightness(self, percent: int) -> None:
        """Set the backlight to 0-100 percent, or turn it off at 0."""
        if isinstance(percent, bool) or not isinstance(percent, int):
            raise ValueError("Brightness must be an integer percentage")
        if not 0 <= percent <= 100:
            raise ValueError("Brightness must be between 0 and 100")
        if percent == self._current:
            return

        if percent == 0:
            self._write("enable", 0)
            self._current = 0
            LOG.debug("Backlight off")
            return

        duty = self.period_ns * percent // 100
        if duty <= 0:
            duty = 1
        # A 100% duty cycle is not representable on every PWM driver; one
        # nanosecond less is visually identical.
        if duty >= self.period_ns:
            duty = self.period_ns - 1
        self._write("duty_cycle", duty)
        self._write("enable", 1)
        self._current = percent
        LOG.debug(
            "Backlight brightness set to %s%% (duty %s/%s ns)",
            percent,
            duty,
            self.period_ns,
        )

    def close(self) -> None:
        """Stop using the channel without changing the hardware state."""
        self._current = None


def _main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Set the Oz64 clock backlight through the PWM sysfs interface."
    )
    parser.add_argument("--chip", default=DEFAULT_CHIP)
    parser.add_argument("--channel", type=int, default=DEFAULT_CHANNEL)
    parser.add_argument("--frequency", type=int, default=DEFAULT_FREQUENCY_HZ)
    parser.add_argument("--brightness", type=int, default=50)
    parser.add_argument("--seconds", type=float, default=0)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        backlight = PwmBacklight(
            chip=args.chip,
            channel=args.channel,
            frequency_hz=args.frequency,
            initial_brightness=args.brightness,
        )
    except (BacklightError, ValueError) as error:
        LOG.error("%s", error)
        return 1

    print(
        f"Backlight {backlight.chip} channel {backlight.channel} "
        f"at {args.brightness}% ({args.frequency} Hz)"
    )
    if args.seconds > 0:
        time_module.sleep(args.seconds)
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
