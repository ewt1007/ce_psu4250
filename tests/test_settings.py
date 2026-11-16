import json
import tempfile
import unittest
from datetime import time
from pathlib import Path

from src.settings import (
    ButtonSettings,
    EventAlarmSetting,
    Settings,
    SettingsError,
    DefaultAlarmSetting,
    load_settings,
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

    def test_loads_timezone_and_rotation(self):
        payload = {
            "timezone": "America/New_York",
            "rotation": 270,
        }
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(directory, payload)
            settings = load_settings(path)
        self.assertEqual(settings.timezone, "America/New_York")
        self.assertEqual(settings.rotation, 270)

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
            {"default_alarm": {"time": "07:30", "sound": "nope"}},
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

    def test_event_alarm_rules_are_loaded(self):
        payload = {
            "event_alarms": [
                {"name": "Class", "minutes_before": 45, "sound": "Chime"},
                {
                    "name": "gym",
                    "minutes_before": 30,
                    "auto_alarm": False,
                    "sound": "rise",
                },
            ]
        }
        with tempfile.TemporaryDirectory() as directory:
            settings = load_settings(self._write(directory, payload))
        self.assertEqual(
            settings.event_alarms,
            (
                EventAlarmSetting(
                    name="CLASS",
                    minutes_before=45,
                    auto_alarm=True,
                    sound="chime",
                ),
                EventAlarmSetting(
                    name="GYM",
                    minutes_before=30,
                    auto_alarm=False,
                    sound="rise",
                ),
            ),
        )

    def test_event_alarm_defaults_are_useful(self):
        payload = {"event_alarms": [{"name": "CLASS"}]}
        with tempfile.TemporaryDirectory() as directory:
            settings = load_settings(self._write(directory, payload))
        self.assertEqual(
            settings.event_alarms,
            (EventAlarmSetting(name="CLASS"),),
        )
        self.assertEqual(settings.event_alarms[0].minutes_before, 15)
        self.assertTrue(settings.event_alarms[0].auto_alarm)
        self.assertEqual(settings.event_alarms[0].sound, "beep")

    def test_duplicate_event_alarm_types_are_rejected(self):
        payload = {
            "event_alarms": [
                {"name": "CLASS"},
                {"name": " class "},
            ]
        }
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(directory, payload)
            with self.assertRaises(SettingsError):
                load_settings(path)

    def test_invalid_event_alarm_rules_are_rejected(self):
        payloads = (
            {"event_alarms": {"name": "CLASS"}},
            {"event_alarms": ["CLASS"]},
            {"event_alarms": [{}]},
            {"event_alarms": [{"name": "  "}]},
            {"event_alarms": [{"name": "CLASS", "minutes_before": -1}]},
            {"event_alarms": [{"name": "CLASS", "minutes_before": 721}]},
            {"event_alarms": [{"name": "CLASS", "minutes_before": True}]},
            {"event_alarms": [{"name": "CLASS", "minutes_before": "45"}]},
            {"event_alarms": [{"name": "CLASS", "auto_alarm": 1}]},
            {"event_alarms": [{"name": "CLASS", "sound": "nope"}]},
            {"event_alarms": [{"name": "CLASS", "sound": 1}]},
        )
        for payload in payloads:
            with self.subTest(payload=payload):
                with tempfile.TemporaryDirectory() as directory:
                    path = self._write(directory, payload)
                    with self.assertRaises(SettingsError):
                        load_settings(path)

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

    def test_save_and_load_round_trip(self):
        original = Settings(
            timezone="America/New_York",
            rotation=270,
            default_alarm=DefaultAlarmSetting(
                at=time(6, 45), enabled=True, sound="chime"
            ),
            event_alarms=(
                EventAlarmSetting(
                    name="CLASS",
                    minutes_before=45,
                    auto_alarm=True,
                    sound="bell",
                ),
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

    def test_payload_writes_event_alarms_and_buttons(self):
        payload = settings_payload(
            Settings(
                default_alarm=DefaultAlarmSetting(
                    at=time(6, 45), enabled=True, sound="chime"
                ),
                event_alarms=(
                    EventAlarmSetting("CLASS", 45, sound="bell"),
                ),
            )
        )
        self.assertNotIn("alarm", payload)
        self.assertNotIn("skip_date", payload)
        self.assertEqual(
            payload["default_alarm"],
            {"time": "06:45", "enabled": True, "sound": "chime"},
        )
        self.assertEqual(
            payload["event_alarms"],
            [
                {
                    "name": "CLASS",
                    "minutes_before": 45,
                    "auto_alarm": True,
                    "sound": "bell",
                }
            ],
        )
        self.assertIn("buttons", payload)
        self.assertEqual(payload["buttons"]["snooze"], 11)
        self.assertEqual(payload["buttons"]["schedule"], 22)
        self.assertNotIn("cancel", payload["buttons"])


if __name__ == "__main__":
    unittest.main()
