import struct
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from src.audio import (
    ALARM_SOUND_NAMES,
    ALSA_DEVICE,
    DAC_MUTE_CONTROL,
    DAC_POWER_CONTROL,
    SAMPLE_RATE,
    AlsaMixer,
    ToneAlarm,
    write_alarm_wav,
)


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

    def test_tone_alarm_powers_the_speakers_off_when_it_stops(self):
        mixer = mock.Mock()
        alarm = ToneAlarm(command=["true"], mixer=mixer)
        mixer.set_enabled.assert_any_call(False)
        alarm.stop()
        self.assertEqual(
            mixer.set_enabled.call_args_list[-1], mock.call(False)
        )


class AlarmWavTests(unittest.TestCase):
    def test_generated_wav_is_valid_stereo_pcm(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "alarm.wav"
            write_alarm_wav(path)
            with wave.open(str(path), "rb") as wav:
                self.assertEqual(wav.getnchannels(), 2)
                self.assertEqual(wav.getsampwidth(), 2)
                self.assertEqual(wav.getframerate(), SAMPLE_RATE)
                self.assertGreater(wav.getnframes(), SAMPLE_RATE)
                self.assertEqual(
                    wav.getnframes(),
                    len(wav.readframes(wav.getnframes())) // 4,
                )
            self.assertGreater(path.stat().st_size, 44)

    def test_both_channels_carry_the_same_alarm_samples(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "alarm.wav"
            write_alarm_wav(path)
            with wave.open(str(path), "rb") as wav:
                frames = wav.readframes(wav.getnframes())
        samples = struct.unpack(f"<{len(frames) // 2}h", frames)
        left = samples[0::2]
        right = samples[1::2]
        self.assertEqual(left, right)
        self.assertTrue(any(left))

    def test_each_alarm_sound_has_a_distinct_profile(self):
        data = {}
        with tempfile.TemporaryDirectory() as directory:
            for name in ALARM_SOUND_NAMES:
                path = Path(directory) / f"{name}.wav"
                write_alarm_wav(path, name)
                with wave.open(str(path), "rb") as wav:
                    data[name] = wav.readframes(wav.getnframes())
        self.assertEqual(len(data), len(ALARM_SOUND_NAMES))
        self.assertEqual(len(set(data.values())), len(data))

    def test_default_player_targets_the_oz64_dac(self):
        alarm = ToneAlarm()
        with mock.patch("src.audio.shutil.which", return_value="/usr/bin/aplay"):
            command = alarm._resolved_command()
        self.assertEqual(command[:3], ["aplay", "-q", "-D"])
        self.assertIn("cv182xadac", command[3])
        self.assertEqual(ALSA_DEVICE, command[3])

    def test_missing_aplay_is_silent_but_not_fatal(self):
        with tempfile.TemporaryDirectory() as directory:
            alarm = ToneAlarm(
                wav_path=Path(directory) / "alarm.wav",
            )
            with mock.patch("src.audio.shutil.which", return_value=None):
                alarm.start()
                alarm.stop()
            self.assertFalse((Path(directory) / "alarm.wav").exists())
            alarm.close()

    def test_close_removes_the_wav_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "alarm.wav"
            alarm = ToneAlarm(wav_path=path)
            alarm._prepare("chime")
            self.assertTrue(path.exists())
            alarm.close()
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
