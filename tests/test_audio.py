import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src.audio import (
    ALARM_SOUND_NAMES,
    ALSA_DEVICE,
    DAC_MUTE_CONTROL,
    DAC_POWER_CONTROL,
    AlsaMixer,
    SoundPreview,
    ToneAlarm,
)
from src.sounds import SoundLibrary


class AlsaMixerTests(unittest.TestCase):
    def test_power_on_unmutes_after_powering_up(self):
        mixer = AlsaMixer(command=["amixer", "-c", "test"])
        with mock.patch("src.audio.subprocess.run") as run:
            mixer.set_enabled(True)
        calls = [call.args[0] for call in run.call_args_list]
        self.assertEqual(calls[0][-3:], ["sset", DAC_POWER_CONTROL, "on"])
        self.assertEqual(calls[1][-3:], ["sset", DAC_MUTE_CONTROL, "off"])

    def test_power_off_mutes_before_powering_down(self):
        mixer = AlsaMixer(command=["amixer", "-c", "test"])
        with mock.patch("src.audio.subprocess.run") as run:
            mixer.set_enabled(False)
        calls = [call.args[0] for call in run.call_args_list]
        self.assertEqual(calls[0][-3:], ["sset", DAC_MUTE_CONTROL, "on"])
        self.assertEqual(calls[1][-3:], ["sset", DAC_POWER_CONTROL, "off"])

    def test_missing_amixer_is_a_noop(self):
        mixer = AlsaMixer()
        with mock.patch("src.audio.shutil.which", return_value=None), \
                mock.patch("src.audio.subprocess.run") as run:
            mixer.set_enabled(True)
        run.assert_not_called()

    def test_volume_sets_the_dac_mixer_percentage(self):
        mixer = AlsaMixer(command=["amixer", "-c", "test"])
        with mock.patch("src.audio.subprocess.run") as run:
            mixer.set_volume(40)
            mixer.set_volume(100)
        calls = [call.args[0] for call in run.call_args_list]
        self.assertEqual(calls[0][-3:], ["sset", "DAC", "12"])
        self.assertEqual(calls[1][-3:], ["sset", "DAC", "31"])
        with self.assertRaises(ValueError):
            mixer.set_volume(101)
        with self.assertRaises(ValueError):
            mixer.set_volume(True)

    def test_tone_alarm_applies_volume_through_its_mixer(self):
        mixer = mock.Mock()
        alarm = ToneAlarm(command=["true"], mixer=mixer)
        alarm.set_volume(55)
        mixer.set_volume.assert_called_once_with(55)

    def test_tone_alarm_powers_the_speakers_off_when_it_stops(self):
        mixer = mock.Mock()
        alarm = ToneAlarm(command=["true"], mixer=mixer)
        mixer.set_enabled.assert_any_call(False)
        alarm.stop()
        self.assertEqual(
            mixer.set_enabled.call_args_list[-1], mock.call(False)
        )


class AlarmMp3Tests(unittest.TestCase):
    def test_builtin_sounds_are_shipped_as_mp3_files(self):
        library = SoundLibrary()
        self.assertEqual(
            tuple(name for name in ALARM_SOUND_NAMES if library.exists(name)),
            ALARM_SOUND_NAMES,
        )
        for name in ALARM_SOUND_NAMES:
            path = library.path_for(name)
            self.assertIsNotNone(path)
            self.assertEqual(path.suffix.lower(), ".mp3")
            self.assertGreater(path.stat().st_size, 1000)

    def test_default_player_targets_the_oz64_dac(self):
        alarm = ToneAlarm(command=None)
        with mock.patch("src.audio.shutil.which", return_value="/usr/bin/mpg123"):
            command = alarm._resolved_command()
        self.assertEqual(
            command, ["mpg123", "-q", "-r", "16000", "-a", ALSA_DEVICE]
        )

    def test_missing_mpg123_is_silent_but_not_fatal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "beep.mp3").write_bytes(b"ID3" + b"\x00" * 200)
            alarm = ToneAlarm(sounds=SoundLibrary(root))
            with mock.patch("src.audio.shutil.which", return_value=None):
                alarm.start()
                alarm.stop()
            alarm.close()

    def test_unknown_sound_falls_back_to_the_beep_mp3(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "beep.mp3").write_bytes(b"ID3" + b"\x00" * 200)
            alarm = ToneAlarm(sounds=SoundLibrary(root))
            with mock.patch("src.audio.shutil.which", return_value="/usr/bin/mpg123"):
                captured = {}

                def fake_thread(target, args, name, daemon):
                    captured["args"] = args
                    thread = mock.Mock()
                    thread.is_alive.return_value = False
                    return thread

                with mock.patch("src.audio.threading.Thread", side_effect=fake_thread):
                    alarm.start("does_not_exist")
            self.assertEqual(
                captured["args"][0],
                ["mpg123", "-q", "-r", "16000", "-a", ALSA_DEVICE],
            )
            self.assertEqual(captured["args"][1], root / "beep.mp3")


class SoundPreviewTests(unittest.TestCase):
    def _preview(self, root):
        with mock.patch("src.audio.ToneAlarm") as alarm_cls, \
                mock.patch("src.audio.threading.Timer") as timer_cls:
            alarm = alarm_cls.return_value
            alarm.sounds = SoundLibrary(root)
            timer = timer_cls.return_value
            preview = SoundPreview(sounds=alarm.sounds)
            return preview, alarm, timer, timer_cls

    def test_short_sound_loops_to_reach_five_seconds(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "beep.mp3").write_bytes(b"ID3" + b"\x00" * 200)
            with mock.patch("src.audio.ToneAlarm") as alarm_cls, \
                    mock.patch("src.audio.threading.Timer") as timer_cls, \
                    mock.patch("src.audio.sound_duration_seconds", return_value=2.0):
                alarm = alarm_cls.return_value
                alarm.sounds = SoundLibrary(root)
                timer = timer_cls.return_value
                preview = SoundPreview(sounds=alarm.sounds)
                name = preview.play("beep", seconds=5.0)
                self.assertEqual(name, "beep")
                alarm.start.assert_called_once_with("beep", plays=3)
                self.assertEqual(preview.last_playback_seconds, 6.0)
                self.assertEqual(timer_cls.call_args.args[0], 7.0)
                self.assertTrue(timer.daemon)
                timer.start.assert_called_once()
                alarm.stop.reset_mock()
                callback = timer_cls.call_args.args[1]
                generation = timer_cls.call_args.kwargs["args"][0]
                callback(generation)
                alarm.stop.assert_called_once()

    def test_long_sound_plays_once_in_full(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "custom").mkdir()
            (root / "custom" / "long.mp3").write_bytes(b"ID3" + b"\x00" * 200)
            with mock.patch("src.audio.ToneAlarm") as alarm_cls, \
                    mock.patch("src.audio.threading.Timer") as timer_cls, \
                    mock.patch("src.audio.sound_duration_seconds", return_value=12.5):
                alarm = alarm_cls.return_value
                alarm.sounds = SoundLibrary(root)
                preview = SoundPreview(sounds=alarm.sounds)
                preview.play("long", seconds=5.0)
                alarm.start.assert_called_once_with("long", plays=1)
                self.assertEqual(preview.last_playback_seconds, 12.5)
                self.assertEqual(timer_cls.call_args.args[0], 13.5)

    def test_new_play_replaces_old_timer_generation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "beep.mp3").write_bytes(b"ID3" + b"\x00" * 200)
            generators = []

            class FakeTimer:
                def __init__(self, delay, callback, args=()):
                    self.delay = delay
                    self.callback = callback
                    self.args = args
                    generators.append(self)
                    self.daemon = False
                def start(self):
                    pass
                def cancel(self):
                    pass

            with mock.patch("src.audio.ToneAlarm") as alarm_cls, \
                    mock.patch("src.audio.threading.Timer", FakeTimer), \
                    mock.patch("src.audio.sound_duration_seconds", return_value=1.0):
                alarm = alarm_cls.return_value
                alarm.sounds = SoundLibrary(root)
                preview = SoundPreview(sounds=alarm.sounds)
                preview.play("beep", 5.0)
                preview.play("beep", 5.0)
                alarm.stop.reset_mock()
                generators[0].callback(*generators[0].args)
                alarm.stop.assert_not_called()
                generators[1].callback(*generators[1].args)
                alarm.stop.assert_called()


if __name__ == "__main__":
    unittest.main()
