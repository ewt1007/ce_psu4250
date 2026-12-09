import tempfile
import unittest
from datetime import datetime, time
from pathlib import Path

from src.backlight import (
    BacklightError,
    BacklightSchedule,
    PwmBacklight,
    brightness_for_time,
)


class BrightnessScheduleTests(unittest.TestCase):
    def setUp(self):
        self.schedule = BacklightSchedule(
            brightness=100,
            night_brightness=10,
            night_start=time(22, 0),
            night_end=time(7, 0),
        )

    def test_daytime_returns_day_brightness(self):
        moment = datetime(2026, 11, 13, 12, 0)
        self.assertEqual(brightness_for_time(moment, self.schedule), 100)

    def test_night_before_midnight_returns_night_brightness(self):
        moment = datetime(2026, 11, 13, 23, 30)
        self.assertEqual(brightness_for_time(moment, self.schedule), 10)

    def test_night_after_midnight_returns_night_brightness(self):
        moment = datetime(2026, 11, 13, 6, 59)
        self.assertEqual(brightness_for_time(moment, self.schedule), 10)

    def test_night_window_edges_are_half_open(self):
        self.assertEqual(
            brightness_for_time(datetime(2026, 11, 13, 22, 0), self.schedule),
            10,
        )
        self.assertEqual(
            brightness_for_time(datetime(2026, 11, 13, 7, 0), self.schedule),
            100,
        )

    def test_equal_start_and_end_means_always_day(self):
        schedule = BacklightSchedule(
            brightness=80,
            night_brightness=5,
            night_start=time(22, 0),
            night_end=time(22, 0),
        )
        self.assertEqual(
            brightness_for_time(datetime(2026, 11, 13, 23, 0), schedule),
            80,
        )


class PwmBacklightTests(unittest.TestCase):
    def make_root(self, directory: str) -> tuple[Path, Path]:
        root = Path(directory)
        channel = root / "pwmchip0" / "pwm2"
        channel.mkdir(parents=True)
        (root / "pwmchip0" / "export").write_text("")
        for name in ("period", "duty_cycle", "enable"):
            (channel / name).write_text("0")
        return root, channel

    def test_initializes_period_duty_and_enable(self):
        with tempfile.TemporaryDirectory() as directory:
            root, channel = self.make_root(directory)
            PwmBacklight(
                chip=0,
                channel=2,
                frequency_hz=1000,
                initial_brightness=50,
                root=root,
            )
            self.assertEqual((channel / "period").read_text().strip(), "1000000")
            self.assertEqual((channel / "duty_cycle").read_text().strip(), "500000")
            self.assertEqual((channel / "enable").read_text().strip(), "1")

    def test_zero_disables_and_full_clamps_below_the_period(self):
        with tempfile.TemporaryDirectory() as directory:
            root, channel = self.make_root(directory)
            backlight = PwmBacklight(
                frequency_hz=1000,
                initial_brightness=50,
                root=root,
            )
            backlight.set_brightness(0)
            self.assertEqual((channel / "enable").read_text().strip(), "0")
            backlight.set_brightness(100)
            self.assertEqual((channel / "duty_cycle").read_text().strip(), "999999")
            self.assertEqual((channel / "enable").read_text().strip(), "1")

    def test_vendor_pwmprocessor_name_is_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            channel = root / "pwmprocessor0" / "pwm2"
            channel.mkdir(parents=True)
            (root / "pwmprocessor0" / "export").write_text("")
            for name in ("period", "duty_cycle", "enable"):
                (channel / name).write_text("0")
            PwmBacklight(
                chip="pwmchip0",
                channel=2,
                initial_brightness=25,
                root=root,
            )
            self.assertEqual(
                (channel / "duty_cycle").read_text().strip(), "250000"
            )

    def test_invalid_brightness_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root, _ = self.make_root(directory)
            backlight = PwmBacklight(root=root)
            for value in (-1, 101, True, "50"):
                with self.subTest(value=value):
                    with self.assertRaises(ValueError):
                        backlight.set_brightness(value)

    def test_invalid_channel_and_frequency_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root, _ = self.make_root(directory)
            for kwargs in (
                {"channel": 16},
                {"frequency_hz": 50},
                {"frequency_hz": 60000},
            ):
                with self.subTest(kwargs=kwargs):
                    with self.assertRaises(BacklightError):
                        PwmBacklight(root=root, **kwargs)

    def test_missing_pwm_chip_reports_an_actionable_error(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(BacklightError) as caught:
                PwmBacklight(root=Path(directory))
        self.assertIn("backlight_setup.sh", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
