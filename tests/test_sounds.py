import stat
import tempfile
import unittest
from pathlib import Path

from src.sounds import SoundError, SoundLibrary, normalize_sound_name


MP3_BYTES = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\xff\xfb\x90\x00" + b"\x00" * 256


class SoundLibraryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        for name in ("beep", "chime"):
            (self.root / f"{name}.mp3").write_bytes(MP3_BYTES)
        self.library = SoundLibrary(self.root)

    def tearDown(self):
        self.directory.cleanup()

    def test_lists_builtins_then_imported_mp3s(self):
        sound = self.library.add("Thunder Clap", MP3_BYTES)
        self.assertEqual(sound["name"], "thunder_clap")
        self.assertFalse(sound["builtin"])
        names = [item["name"] for item in self.library.list()]
        self.assertEqual(names, ["beep", "chime", "thunder_clap"])
        self.assertTrue((self.root / "custom" / "thunder_clap.mp3").is_file())
        self.assertEqual(
            stat.S_IMODE((self.root / "custom" / "thunder_clap.mp3").stat().st_mode),
            0o644,
        )

    def test_rejects_non_mp3_duplicates_and_bad_names(self):
        with self.assertRaisesRegex(SoundError, "not a valid MP3"):
            self.library.add("Bad", b"not an mp3 file at all")
        with self.assertRaisesRegex(SoundError, "built-in"):
            self.library.add("Beep", MP3_BYTES)
        self.library.add("Alarm", MP3_BYTES)
        with self.assertRaisesRegex(SoundError, "already exists"):
            self.library.add("alarm", MP3_BYTES)
        with self.assertRaises(ValueError):
            normalize_sound_name("!!!")

    def test_delete_only_removes_imported_sounds(self):
        self.library.add("Alarm", MP3_BYTES)
        with self.assertRaisesRegex(SoundError, "Built-in"):
            self.library.delete("beep")
        self.assertEqual(self.library.delete("alarm"), "alarm")
        self.assertFalse(self.library.exists("alarm"))
        with self.assertRaisesRegex(SoundError, "not found"):
            self.library.delete("alarm")


class SoundDurationTests(unittest.TestCase):
    def test_manual_builtin_duration_is_fast_and_positive(self):
        from src.sounds import sound_duration_seconds
        path = Path(__file__).resolve().parent.parent / "media" / "sounds" / "beep.mp3"
        duration = sound_duration_seconds(path)
        self.assertIsNotNone(duration)
        self.assertGreater(duration, 1.0)
        self.assertLess(duration, 2.0)


if __name__ == "__main__":
    unittest.main()
