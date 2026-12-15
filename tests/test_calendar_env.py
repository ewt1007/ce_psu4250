import os
import stat
import tempfile
import unittest
from pathlib import Path

from src.calendar_env import (
    delete_env_value,
    env_file_keys,
    set_env_value,
)


class CalendarEnvFileTests(unittest.TestCase):
    def test_set_update_and_delete_preserve_unrelated_lines(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "oz64-clock.env"
            path.write_text(
                "# clock secrets\n"
                "OTHER=keep\n"
                "CLASS_ICS_URL=https://example.com/old.ics\n"
            )
            set_env_value(path, "CLASS_ICS_URL", "https://example.com/new.ics")
            set_env_value(path, "STUDY_ICS_URL", "https://example.com/study.ics")
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(
                env_file_keys(path),
                {"OTHER", "CLASS_ICS_URL", "STUDY_ICS_URL"},
            )
            text = path.read_text()
            self.assertIn("# clock secrets", text)
            self.assertIn("OTHER=keep", text)
            self.assertIn(
                "CLASS_ICS_URL=https://example.com/new.ics", text
            )
            self.assertNotIn("old.ics", text)

            delete_env_value(path, "CLASS_ICS_URL")
            text = path.read_text()
            self.assertNotIn("CLASS_ICS_URL", text)
            self.assertIn("OTHER=keep", text)
            self.assertIn(
                "STUDY_ICS_URL=https://example.com/study.ics", text
            )

    def test_delete_missing_key_does_not_create_or_change_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing.env"
            delete_env_value(path, "CLASS_ICS_URL")
            self.assertFalse(path.exists())

    def test_bad_names_and_values_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "oz64-clock.env"
            with self.assertRaises(ValueError):
                set_env_value(path, "BAD-NAME", "https://example.com/a.ics")
            with self.assertRaises(ValueError):
                set_env_value(path, "CLASS_ICS_URL", "https://example.com/a b.ics")
            with self.assertRaises(ValueError):
                set_env_value(
                    path, "CLASS_ICS_URL", "https://example.com/a.ics\nINJECT=1"
                )
            with self.assertRaises(ValueError):
                delete_env_value(path, "BAD NAME")


if __name__ == "__main__":
    unittest.main()
