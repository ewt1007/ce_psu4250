"""Generate and play alarm sounds through the system audio tools.

The Oz64 image exposes the SG2000 DAC as an ALSA playback device.  ``aplay``
from ``alsa-utils`` is used to loop a small generated WAV file.  The WAV is
stereo so both channels of the PAM8403 drive the two 40 mm speakers.

Several tone profiles are available and each alarm can select one by name.
Nothing here is required for the clock to run: if ``aplay`` or the sound card
is missing, the alarm still flashes the screen and logs a warning.
"""

from __future__ import annotations

import logging
import math
import os
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Optional, Sequence

LOG = logging.getLogger(__name__)

# The SG2000 DAC on this image accepts 8 kHz, 16 kHz, and 48 kHz playback.
# 22.05 kHz and 44.1 kHz open successfully but fail at the first write, so use
# 16 kHz for a small, reliable alarm file.
SAMPLE_RATE = 16000
# The board's ALSA "default" points at the capture-only ADC.  Name the DAC
# explicitly so playback works without editing /etc/asound.conf.
ALSA_DEVICE = "plughw:CARD=cv182xadac,DEV=0"
ALSA_CARD = "cv182xadac"
DAC_POWER_CONTROL = "DAC Playback Power Up/Down"
DAC_MUTE_CONTROL = "DAC Playback MUTE"
FADE_SECONDS = 0.01
# Let the DAC settle after powering it back up before the first sample plays.
DAC_SETTLE_SECONDS = 0.05
DEFAULT_ALARM_SOUND = "beep"

# Each pattern is a sequence of (frequency, seconds); frequency 0 is silence.
ALARM_SOUND_PATTERNS = {
    "beep": (
        (880.0, 0.18),
        (0.0, 0.08),
        (880.0, 0.18),
        (0.0, 0.08),
        (660.0, 0.22),
        (0.0, 0.70),
    ),
    "chime": (
        (523.25, 0.24),
        (0.0, 0.04),
        (659.25, 0.24),
        (0.0, 0.04),
        (783.99, 0.38),
        (0.0, 0.58),
    ),
    "pulse": (
        (660.0, 0.08),
        (0.0, 0.06),
        (660.0, 0.08),
        (0.0, 0.06),
        (660.0, 0.08),
        (0.0, 0.06),
        (660.0, 0.08),
        (0.0, 0.06),
        (660.0, 0.08),
        (0.0, 0.82),
    ),
    "rise": (
        (392.0, 0.16),
        (523.25, 0.16),
        (659.25, 0.16),
        (783.99, 0.30),
        (0.0, 0.58),
    ),
    "bell": (
        (1046.5, 0.42),
        (0.0, 0.10),
        (1318.5, 0.46),
        (0.0, 0.66),
    ),
    "siren": (
        (700.0, 0.22),
        (1000.0, 0.22),
        (700.0, 0.22),
        (1000.0, 0.22),
        (0.0, 0.66),
    ),
}
ALARM_SOUND_NAMES = tuple(ALARM_SOUND_PATTERNS)


def alarm_sound_name(sound: Optional[str]) -> str:
    """Return a valid profile name, falling back to the default."""
    name = (sound or DEFAULT_ALARM_SOUND).strip().lower()
    if name not in ALARM_SOUND_PATTERNS:
        LOG.warning("Unknown alarm sound %r; using %s", sound, DEFAULT_ALARM_SOUND)
        return DEFAULT_ALARM_SOUND
    return name


def write_alarm_wav(
    path: str | Path, sound: str = DEFAULT_ALARM_SOUND
) -> Path:
    """Write a short stereo alarm pattern and return the path."""
    output = Path(path)
    pattern = ALARM_SOUND_PATTERNS[alarm_sound_name(sound)]
    frames = bytearray()
    for frequency, duration in pattern:
        sample_count = max(1, int(SAMPLE_RATE * duration))
        fade_samples = max(1, int(SAMPLE_RATE * FADE_SECONDS))
        for index in range(sample_count):
            if frequency <= 0:
                sample = 0
            else:
                envelope = min(
                    1.0,
                    index / fade_samples,
                    (sample_count - index) / fade_samples,
                )
                sample = int(
                    0.32
                    * 32767
                    * envelope
                    * math.sin(2 * math.pi * frequency * index / SAMPLE_RATE)
                )
            frames.extend(struct.pack("<hh", sample, sample))

    with wave.open(str(output), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(bytes(frames))
    return output


class AlsaMixer:
    """Power the SG2000 DAC down when no alarm is playing.

    The DAC is left powered up by default, which keeps the PAM8403 input
    active and produces an audible hiss even in silence.  These two ALSA
    controls let the clock power the DAC down between alarms and bring it back
    up only while a tone is playing.
    """

    def __init__(
        self,
        card: str = ALSA_CARD,
        command: Optional[Sequence[str]] = None,
    ):
        self.card = card
        self._command = list(command) if command is not None else None
        self._available: Optional[bool] = None
        self._lock = threading.Lock()

    def _base_command(self) -> Optional[list[str]]:
        if self._command is not None:
            return self._command
        if self._available is None:
            card_present = False
            try:
                card_present = self.card in Path("/proc/asound/cards").read_text()
            except OSError:
                pass
            self._available = (
                shutil.which("amixer") is not None and card_present
            )
        if not self._available:
            return None
        return ["amixer", "-q", "-c", self.card]

    @property
    def available(self) -> bool:
        """Return whether a usable mixer command is available."""
        return self._base_command() is not None

    def _run(self, *arguments: str) -> None:
        base = self._base_command()
        if base is None:
            return
        try:
            subprocess.run(
                base + list(arguments),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=2,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            # Audio is optional; never let a mixer problem stop the clock.
            pass

    def set_enabled(self, enabled: bool) -> None:
        """Power the DAC up and unmute, or mute it and power it down."""
        with self._lock:
            if enabled:
                self._run("sset", DAC_POWER_CONTROL, "on")
                self._run("sset", DAC_MUTE_CONTROL, "off")
            else:
                self._run("sset", DAC_MUTE_CONTROL, "on")
                self._run("sset", DAC_POWER_CONTROL, "off")


class ToneAlarm:
    """Loop a generated WAV through ``aplay`` until stopped."""

    def __init__(
        self,
        command: Optional[Sequence[str]] = None,
        wav_path: Optional[str | Path] = None,
        mixer: Optional[AlsaMixer] = None,
    ):
        self.command = list(command) if command is not None else None
        self.wav_path = (
            Path(wav_path)
            if wav_path is not None
            else Path(tempfile.gettempdir()) / f"oz64-alarm-{os.getpid()}.wav"
        )
        # Only touch real hardware for the default aplay command.  Tests and
        # custom players should not run amixer as a side effect.
        self._mixer = (
            mixer
            if mixer is not None
            else (AlsaMixer() if command is None else None)
        )
        self._thread: Optional[threading.Thread] = None
        self._process: Optional[subprocess.Popen[bytes]] = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._closed = threading.Event()
        self._playing = threading.Event()
        self._guard_thread: Optional[threading.Thread] = None
        self._prepared_sound: Optional[str] = None
        self._sound_name: Optional[str] = None
        self._startup_warning = False

        if self._mixer is not None:
            self._mixer.set_enabled(False)
            # The driver can restore its own defaults when the card is opened
            # or reset.  Keep re-applying the idle state while no alarm plays.
            if (
                self.command is None
                and isinstance(self._mixer, AlsaMixer)
                and self._mixer.available
            ):
                self._guard_thread = threading.Thread(
                    target=self._guard_idle_output,
                    name="speaker-idle",
                    daemon=True,
                )
                self._guard_thread.start()

    def _resolved_command(self) -> Optional[list[str]]:
        if self.command is not None:
            return self.command
        if shutil.which("aplay"):
            return ["aplay", "-q", "-D", ALSA_DEVICE]
        return None

    def _prepare(self, sound: str = DEFAULT_ALARM_SOUND) -> None:
        name = alarm_sound_name(sound)
        if self._prepared_sound != name or not self.wav_path.exists():
            write_alarm_wav(self.wav_path, name)
            self._prepared_sound = name

    def start(self, sound: Optional[str] = None) -> None:
        name = alarm_sound_name(sound)
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                if self._sound_name == name:
                    return
                self.stop()
            command = self._resolved_command()
            if command is None:
                if not self._startup_warning:
                    LOG.warning(
                        "aplay is not installed; the alarm will be visual only. "
                        "Install alsa-utils to enable sound."
                    )
                    self._startup_warning = True
                return
            try:
                self._prepare(name)
            except OSError as error:
                LOG.warning("Could not create alarm sound: %s", error)
                return
            if self._mixer is not None:
                self._mixer.set_enabled(True)
                time.sleep(DAC_SETTLE_SECONDS)
            self._stop.clear()
            self._playing.set()
            self._sound_name = name
            self._thread = threading.Thread(
                target=self._run,
                args=(command,),
                name="alarm-sound",
                daemon=True,
            )
            self._thread.start()

    def _power_off(self) -> None:
        if self._mixer is not None:
            self._mixer.set_enabled(False)

    def _guard_idle_output(self) -> None:
        while not self._closed.is_set():
            with self._lock:
                if not self._playing.is_set():
                    self._power_off()
            self._closed.wait(5.0)

    def _run(self, command: list[str]) -> None:
        failures = 0
        while not self._stop.is_set():
            try:
                process = subprocess.Popen(
                    command + [str(self.wav_path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError as error:
                LOG.warning("Could not start alarm sound: %s", error)
                self._playing.clear()
                self._power_off()
                return
            self._process = process

            while process.poll() is None:
                if self._stop.wait(0.05):
                    process.terminate()
                    try:
                        process.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        process.kill()
                    return

            if process.returncode != 0:
                failures += 1
                if failures >= 2:
                    LOG.warning(
                        "aplay exited with status %s; the alarm will be visual only",
                        process.returncode,
                    )
                    self._playing.clear()
                    self._power_off()
                    return
            self._stop.wait(0.15)

    def stop(self) -> None:
        self._stop.set()
        self._playing.clear()
        process = self._process
        if process is not None and process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2)
        self._thread = None
        self._process = None
        self._sound_name = None
        self._power_off()

    def close(self) -> None:
        self._closed.set()
        self.stop()
        guard = self._guard_thread
        if guard is not None and guard.is_alive():
            guard.join(timeout=2)
        self._guard_thread = None
        try:
            self.wav_path.unlink()
        except OSError:
            pass
        self._prepared_sound = None
