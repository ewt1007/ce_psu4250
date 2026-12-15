import unittest
from datetime import date
from zoneinfo import ZoneInfo

from src.sun import sunrise_sunset


class SunTests(unittest.TestCase):
    def test_new_york_summer_solstice(self):
        sunrise, sunset = sunrise_sunset(
            date(2026, 6, 21), 40.7128, -74.006, ZoneInfo("America/New_York")
        )
        self.assertEqual(sunrise.strftime("%H:%M"), "05:24")
        self.assertEqual(sunset.strftime("%H:%M"), "20:30")

    def test_new_york_winter_solstice(self):
        sunrise, sunset = sunrise_sunset(
            date(2026, 12, 21), 40.7128, -74.006, ZoneInfo("America/New_York")
        )
        self.assertEqual(sunrise.strftime("%H:%M"), "07:16")
        self.assertEqual(sunset.strftime("%H:%M"), "16:31")

    def test_invalid_coordinates_are_rejected(self):
        with self.assertRaises(ValueError):
            sunrise_sunset(date(2026, 6, 21), 91, 0, ZoneInfo("UTC"))
        with self.assertRaises(ValueError):
            sunrise_sunset(date(2026, 6, 21), 0, 181, ZoneInfo("UTC"))


if __name__ == "__main__":
    unittest.main()
