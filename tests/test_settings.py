import json
import tempfile
import unittest
from datetime import time
from pathlib import Path

from src.settings import (
    AlarmSetting,
    Settings,
    SettingsError,
    load_settings,
    parse_time,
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

    def test_loads_timezone_rotation_and_alarm(self):
        payload = {
            "timezone": "America/New_York",
            "rotation": 270,
            "alarm": {"time": "07:30", "label": "Class", "enabled": True},
        }
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(directory, payload)
            settings = load_settings(path)
        self.assertEqual(settings.timezone, "America/New_York")
        self.assertEqual(settings.rotation, 270)
        self.assertEqual(
            settings.alarm, AlarmSetting(at=time(7, 30), label="Class", enabled=True)
        )

    def test_invalid_rotation_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(directory, {"rotation": 45})
            with self.assertRaises(SettingsError):
                load_settings(path)

    def test_disabled_alarm_is_preserved(self):
        payload = {"alarm": {"time": "06:00", "enabled": False}}
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(directory, payload)
            settings = load_settings(path)
        self.assertIsNotNone(settings.alarm)
        self.assertFalse(settings.alarm.enabled)

    def test_invalid_timezone_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(directory, {"timezone": "Mars/Olympus"})
            with self.assertRaises(SettingsError):
                load_settings(path)

    def test_invalid_alarm_time_is_rejected(self):
        for value in ("7:30", "24:00", "07:60", "0730", 730):
            with self.subTest(value=value):
                with self.assertRaises(SettingsError):
                    parse_time(value)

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


if __name__ == "__main__":
    unittest.main()
