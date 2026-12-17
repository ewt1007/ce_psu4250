import json
import tempfile
import unittest
from datetime import time
from pathlib import Path
from unittest import mock

from src.settings import (
    BacklightSettings,
    ButtonSettings,
    CalendarSetting,
    DefaultAlarmSetting,
    Settings,
    LocationSetting,
    SettingsError,
    load_settings,
    sync_night_times,
    parse_time,
    save_settings,
    settings_payload,
)


class SettingsTests(unittest.TestCase):
    def _write(self, directory: str, payload: object) -> Path:
        path = Path(directory) / "settings.json"
        path.write_text(json.dumps(payload))
        return path

    def test_defaults_when_file_is_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = load_settings(Path(directory) / "missing.json")
        self.assertEqual(settings, Settings())

    def test_loads_timezone_rotation_and_refresh_interval(self):
        payload = {
            "timezone": "America/New_York",
            "rotation": 270,
            "calendar_refresh_minutes": 30,
        }
        with tempfile.TemporaryDirectory() as directory:
            settings = load_settings(self._write(directory, payload))
        self.assertEqual(settings.timezone, "America/New_York")
        self.assertEqual(settings.rotation, 270)
        self.assertEqual(settings.calendar_refresh_minutes, 30)

    def test_calendars_are_loaded_with_their_alarm_rules(self):
        payload = {
            "calendars": [
                {
                    "name": "Class",
                    "url_env": "CLASS_CALENDAR_URL",
                    "minutes_before": 45,
                    "auto_alarm": True,
                    "sound": "Chime",
                },
                {
                    "name": "Study",
                    "url": "https://example.com/study.ics",
                    "minutes_before": 15,
                    "auto_alarm": False,
                },
            ]
        }
        with tempfile.TemporaryDirectory() as directory:
            settings = load_settings(self._write(directory, payload))
        self.assertEqual(
            settings.calendars,
            (
                CalendarSetting(
                    name="Class",
                    url_env="CLASS_CALENDAR_URL",
                    minutes_before=45,
                    auto_alarm=True,
                    sound="chime",
                ),
                CalendarSetting(
                    name="Study",
                    url="https://example.com/study.ics",
                    minutes_before=15,
                    auto_alarm=False,
                    sound="beep",
                ),
            ),
        )
        self.assertEqual(settings.calendars[0].event_type, "class")
        self.assertEqual(settings.calendars[1].event_type, "study")

    def test_calendar_defaults_are_useful(self):
        payload = {
            "calendars": [
                {"name": "Army", "url_env": "ARMY_CALENDAR_URL"}
            ]
        }
        with tempfile.TemporaryDirectory() as directory:
            settings = load_settings(self._write(directory, payload))
        calendar = settings.calendars[0]
        self.assertEqual(calendar.minutes_before, 15)
        self.assertTrue(calendar.auto_alarm)
        self.assertEqual(calendar.sound, "beep")

    def test_calendar_validation(self):
        payloads = (
            {"calendars": {"name": "Class"}},
            {"calendars": [{"name": "Class"}]},
            {"calendars": [{"url": "https://example.com/a.ics"}]},
            {
                "calendars": [
                    {
                        "name": "Class",
                        "url": "https://example.com/a.ics",
                        "url_env": "A_URL",
                    }
                ]
            },
            {"calendars": [{"name": "Class", "url_env": "BAD-NAME"}]},
            {
                "calendars": [
                    {"name": "A", "url": "https://example.com/a.ics"},
                    {"name": "B", "url": "https://example.com/a.ics"},
                ]
            },
            {
                "calendars": [
                    {"name": "Class", "url": "https://example.com/a.ics"},
                    {"name": "class", "url": "https://example.com/b.ics"},
                ]
            },
            {
                "calendars": [
                    {
                        "name": "Class",
                        "url_env": "CLASS_URL",
                        "minutes_before": -1,
                    }
                ]
            },
            {
                "calendars": [
                    {
                        "name": "Class",
                        "url_env": "CLASS_URL",
                        "minutes_before": 721,
                    }
                ]
            },
            {
                "calendars": [
                    {
                        "name": "Class",
                        "url_env": "CLASS_URL",
                        "auto_alarm": 1,
                    }
                ]
            },
            {
                "calendars": [
                    {
                        "name": "Class",
                        "url_env": "CLASS_URL",
                        "sound": "!!!",
                    }
                ]
            },
        )
        for payload in payloads:
            with self.subTest(payload=payload):
                with tempfile.TemporaryDirectory() as directory:
                    path = self._write(directory, payload)
                    with self.assertRaises(SettingsError):
                        load_settings(path)

    def test_calendar_url_env_resolution(self):
        source = CalendarSetting(
            name="Class",
            url_env="CLASS_CALENDAR_URL",
        )
        with mock.patch.dict(
            "os.environ", {"CLASS_CALENDAR_URL": "https://example.com/c.ics"}
        ):
            self.assertEqual(
                source.resolved_url(), "https://example.com/c.ics"
            )

    def test_audio_volume_and_font_are_loaded(self):
        payload = {"audio_volume": 40, "font": "Wide"}
        with tempfile.TemporaryDirectory() as directory:
            settings = load_settings(self._write(directory, payload))
        self.assertEqual(settings.audio_volume, 40)
        self.assertEqual(settings.font, "dejavu_serif")

    def test_invalid_audio_volume_and_font_are_rejected(self):
        payloads = (
            {"audio_volume": -1},
            {"audio_volume": 101},
            {"audio_volume": True},
            {"audio_volume": "50"},
            {"font": "comic"},
            {"font": 3},
        )
        for payload in payloads:
            with self.subTest(payload=payload):
                with tempfile.TemporaryDirectory() as directory:
                    with self.assertRaises(SettingsError):
                        load_settings(self._write(directory, payload))

    def test_location_and_night_auto_are_loaded_and_synced(self):
        payload = {
            "timezone": "America/New_York",
            "latitude": 40.7128,
            "longitude": -74.006,
            "night_auto": True,
        }
        with tempfile.TemporaryDirectory() as directory:
            settings = load_settings(self._write(directory, payload))
        self.assertEqual(settings.latitude, 40.7128)
        self.assertEqual(settings.longitude, -74.006)
        self.assertTrue(settings.night_auto)
        synced = sync_night_times(settings)
        self.assertNotEqual(synced.backlight.night_start, time(22, 0))
        self.assertNotEqual(synced.backlight.night_end, time(7, 0))
        night_auto_off = Settings(
            timezone="America/New_York",
            latitude=40.7128,
            longitude=-74.006,
            night_auto=False,
        )
        self.assertEqual(
            sync_night_times(night_auto_off).backlight.night_start,
            time(22, 0),
        )

    def test_location_names_are_loaded(self):
        payload = {
            "city": " New York ",
            "state": "New York",
            "country": "United States",
        }
        with tempfile.TemporaryDirectory() as directory:
            settings = load_settings(self._write(directory, payload))
        self.assertEqual(settings.city, "New York")
        self.assertEqual(settings.state, "New York")
        self.assertEqual(settings.country, "United States")

    def test_saved_locations_are_loaded_and_round_trip(self):
        payload = {
            "locations": [
                {
                    "city": "Plymouth",
                    "state": "Massachusetts",
                    "country": "United States",
                    "latitude": 41.9584,
                    "longitude": -70.6673,
                    "timezone": "America/New_York",
                }
            ]
        }
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(directory, payload)
            settings = load_settings(path)
            self.assertEqual(
                settings.locations,
                (
                    LocationSetting(
                        city="Plymouth",
                        state="Massachusetts",
                        country="United States",
                        latitude=41.9584,
                        longitude=-70.6673,
                        timezone="America/New_York",
                    ),
                ),
            )
            save_settings(settings, path)
            reloaded = load_settings(path)
        self.assertEqual(reloaded.locations, settings.locations)

    def test_invalid_saved_locations_are_rejected(self):
        for locations in (
            {"city": "Plymouth"},
            [{"city": "", "latitude": 1, "longitude": 2}],
            [{"city": "Plymouth", "latitude": 1}],
            [{"city": "Plymouth", "latitude": 91, "longitude": 0}],
            [{"city": "Plymouth", "latitude": 1, "longitude": 2, "timezone": "Bad/Zone"}],
        ):
            with self.subTest(locations=locations):
                with tempfile.TemporaryDirectory() as directory:
                    with self.assertRaises(SettingsError):
                        load_settings(self._write(directory, {"locations": locations}))

    def test_invalid_location_is_rejected(self):
        for payload in (
            {"latitude": 91},
            {"longitude": -181},
            {"latitude": "40"},
            {"night_auto": 1},
        ):
            with self.subTest(payload=payload):
                with tempfile.TemporaryDirectory() as directory:
                    with self.assertRaises(SettingsError):
                        load_settings(self._write(directory, payload))

    def test_default_alarm_defaults_to_disabled_0730(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = load_settings(Path(directory) / "missing.json")
        self.assertEqual(
            settings.default_alarm,
            DefaultAlarmSetting(at=time(7, 30), enabled=False),
        )

    def test_default_alarm_is_loaded(self):
        payload = {
            "default_alarm": {
                "time": "06:45",
                "enabled": True,
                "sound": "Bell",
            }
        }
        with tempfile.TemporaryDirectory() as directory:
            settings = load_settings(self._write(directory, payload))
        self.assertEqual(
            settings.default_alarm,
            DefaultAlarmSetting(
                at=time(6, 45), enabled=True, sound="bell"
            ),
        )

    def test_legacy_standard_alarm_key_is_still_accepted(self):
        payload = {
            "standard_alarm": {"time": "06:45", "enabled": True}
        }
        with tempfile.TemporaryDirectory() as directory:
            settings = load_settings(self._write(directory, payload))
        self.assertEqual(
            settings.default_alarm,
            DefaultAlarmSetting(at=time(6, 45), enabled=True),
        )

    def test_invalid_default_alarm_is_rejected(self):
        payloads = (
            {"default_alarm": {"enabled": True}},
            {"default_alarm": {"time": "7:30"}},
            {"default_alarm": {"time": "07:60"}},
            {"default_alarm": {"time": "07:30", "enabled": 1}},
            {"default_alarm": {"time": "07:30", "sound": "!!!"}},
            {"default_alarm": {"time": "07:30", "sound": 1}},
        )
        for payload in payloads:
            with self.subTest(payload=payload):
                with tempfile.TemporaryDirectory() as directory:
                    path = self._write(directory, payload)
                    with self.assertRaises(SettingsError):
                        load_settings(path)

    def test_invalid_alarm_time_is_rejected(self):
        for value in ("7:30", "24:00", "07:60", "0730", 730):
            with self.subTest(value=value):
                with self.assertRaises(SettingsError):
                    parse_time(value)

    def test_invalid_rotation_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(directory, {"rotation": 45})
            with self.assertRaises(SettingsError):
                load_settings(path)

    def test_invalid_timezone_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(directory, {"timezone": "Mars/Olympus"})
            with self.assertRaises(SettingsError):
                load_settings(path)

    def test_invalid_refresh_interval_is_rejected(self):
        for value in (0, 1441, "15", True):
            with self.subTest(value=value):
                with tempfile.TemporaryDirectory() as directory:
                    path = self._write(
                        directory, {"calendar_refresh_minutes": value}
                    )
                    with self.assertRaises(SettingsError):
                        load_settings(path)

    def test_invalid_json_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text("{not json")
            with self.assertRaises(SettingsError):
                load_settings(path)

    def test_non_object_config_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(directory, ["not", "an", "object"])
            with self.assertRaises(SettingsError):
                load_settings(path)

    def test_button_and_behaviour_settings_are_loaded(self):
        payload = {
            "buttons": {
                "chip": "/dev/gpiochip1",
                "snooze": 11,
                "toggle": 12,
                "schedule": 22,
                "debounce_ms": 80,
                "poll_ms": 25,
            },
            "snooze_minutes": 7,
            "summary_seconds": 20,
            "sound": False,
        }
        with tempfile.TemporaryDirectory() as directory:
            settings = load_settings(self._write(directory, payload))
        self.assertEqual(
            settings.buttons,
            ButtonSettings(
                chip="/dev/gpiochip1",
                snooze=11,
                toggle=12,
                schedule=22,
                debounce_ms=80,
                poll_ms=25,
            ),
        )
        self.assertEqual(settings.snooze_minutes, 7)
        self.assertEqual(settings.summary_seconds, 20)
        self.assertFalse(settings.sound)

    def test_legacy_cancel_key_still_configures_the_blue_button(self):
        payload = {"buttons": {"snooze": 11, "toggle": 12, "cancel": 22}}
        with tempfile.TemporaryDirectory() as directory:
            settings = load_settings(self._write(directory, payload))
        self.assertEqual(settings.buttons.schedule, 22)

    def test_duplicate_button_lines_are_rejected(self):
        payload = {"buttons": {"snooze": 11, "toggle": 11, "schedule": 22}}
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(directory, payload)
            with self.assertRaises(SettingsError):
                load_settings(path)

    def test_invalid_button_settings_are_rejected(self):
        payloads = (
            {"buttons": {"snooze": 64}},
            {"buttons": {"schedule": -1}},
            {"buttons": {"toggle": "12"}},
            {"buttons": {"chip": "  "}},
            {"buttons": {"poll_ms": 1}},
            {"buttons": {"debounce_ms": 5000}},
            {"snooze_minutes": 0},
            {"snooze_minutes": 61},
            {"summary_seconds": -1},
            {"summary_seconds": 301},
            {"sound": 1},
        )
        for payload in payloads:
            with self.subTest(payload=payload):
                with tempfile.TemporaryDirectory() as directory:
                    path = self._write(directory, payload)
                    with self.assertRaises(SettingsError):
                        load_settings(path)

    def test_backlight_defaults_to_disabled(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = load_settings(Path(directory) / "missing.json")
        self.assertEqual(settings.backlight, BacklightSettings())
        self.assertFalse(settings.backlight.enabled)

    def test_backlight_settings_are_loaded_and_validated(self):
        payload = {
            "backlight": {
                "enabled": True,
                "pwm_chip": 0,
                "pwm_channel": 2,
                "frequency_hz": 2000,
                "brightness": 80,
                "night_brightness": 5,
                "night_start": "21:30",
                "night_end": "06:45",
                "wake_seconds": 20,
            }
        }
        with tempfile.TemporaryDirectory() as directory:
            settings = load_settings(self._write(directory, payload))
        self.assertEqual(
            settings.backlight,
            BacklightSettings(
                enabled=True,
                pwm_chip="pwmchip0",
                pwm_channel=2,
                frequency_hz=2000,
                brightness=80,
                night_brightness=5,
                night_start=time(21, 30),
                night_end=time(6, 45),
                wake_seconds=20,
            ),
        )

    def test_invalid_backlight_settings_are_rejected(self):
        payloads = (
            {"backlight": {"enabled": 1}},
            {"backlight": {"pwm_chip": "pwmchip0/../x"}},
            {"backlight": {"pwm_chip": 16}},
            {"backlight": {"pwm_channel": -1}},
            {"backlight": {"pwm_channel": "2"}},
            {"backlight": {"frequency_hz": 50}},
            {"backlight": {"brightness": 0}},
            {"backlight": {"night_brightness": 101}},
            {"backlight": {"night_start": "24:00"}},
            {"backlight": {"wake_seconds": 301}},
        )
        for payload in payloads:
            with self.subTest(payload=payload):
                with tempfile.TemporaryDirectory() as directory:
                    path = self._write(directory, payload)
                    with self.assertRaises(SettingsError):
                        load_settings(path)

    def test_save_and_load_round_trip(self):
        original = Settings(
            timezone="America/New_York",
            rotation=270,
            calendar_refresh_minutes=30,
            default_alarm=DefaultAlarmSetting(
                at=time(6, 45), enabled=True, sound="bell"
            ),
            backlight=BacklightSettings(
                enabled=True,
                pwm_chip="pwmchip0",
                pwm_channel=2,
                frequency_hz=1500,
                brightness=85,
                night_brightness=5,
                night_start=time(21, 15),
                night_end=time(6, 30),
                wake_seconds=10,
            ),
            snooze_minutes=12,
            summary_seconds=5,
            sound=False,
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            save_settings(original, path)
            loaded = load_settings(path)
        self.assertEqual(loaded, original)

    def test_payload_writes_calendars_and_buttons(self):
        payload = settings_payload(
            Settings(
                default_alarm=DefaultAlarmSetting(
                    at=time(6, 45), enabled=True, sound="chime"
                ),
                calendars=(
                    CalendarSetting(
                        name="Class",
                        url_env="CLASS_CALENDAR_URL",
                        minutes_before=45,
                        auto_alarm=True,
                        sound="bell",
                    ),
                ),
            )
        )
        self.assertNotIn("alarm", payload)
        self.assertNotIn("skip_date", payload)
        self.assertNotIn("event_alarms", payload)
        self.assertNotIn("calendar_url", payload)
        # All calendars now live in calendars.local.json, not settings.json.
        self.assertNotIn("calendars", payload)
        self.assertEqual(payload["calendar_refresh_minutes"], 15)
        self.assertEqual(payload["audio_volume"], 75)
        self.assertEqual(payload["font"], "dejavu_sans")
        self.assertEqual(
            payload["default_alarm"],
            {"time": "06:45", "enabled": True, "sound": "chime"},
        )
        self.assertIn("buttons", payload)
        self.assertEqual(payload["buttons"]["snooze"], 11)
        self.assertEqual(payload["buttons"]["schedule"], 22)
        self.assertNotIn("cancel", payload["buttons"])


if __name__ == "__main__":
    unittest.main()
