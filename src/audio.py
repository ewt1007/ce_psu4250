"""Generate and play the alarm tone with the system audio tools.

The Oz64 image exposes the SG2000 DAC as an ALSA playback device.  ``aplay``
from ``alsa-utils`` is used to play a small generated WAV file on a loop.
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
import wave
from pathlib import Path
from typing import Optional, Sequence

LOG = logging.getLogger(__name__)

# The SG2000 DAC on this image accepts 8 kHz, 16 kHz, and 48 kHz playback.
# 22.05 kHz and 44.1 kHz open successfully but fail at the first write, so use
# 16 kHz mono for a small, reliable alarm file.
SAMPLE_RATE = 16000
# The board's ALSA "default" points at the capture-only ADC.  Name the DAC
# explicitly so playback works without editing /etc/asound.conf.
ALSA_DEVICE = "plughw:CARD=cv182xadac,DEV=0"
ALARM_PATTERN = (
    (880.0, 0.18),
    (0.0, 0.08),
    (880.0, 0.18),
    (0.0, 0.08),
    (660.0, 0.22),
    (0.0, 0.70),
)
FADE_SECONDS = 0.01


def write_alarm_wav(path: str | Path) -> Path:
    """Write a short two-beep alarm pattern and return the path."""
    output = Path(path)
    frames = bytearray()
    for frequency, duration in ALARM_PATTERN:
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
            frames.extend(struct.pack("<h", sample))

    with wave.open(str(output), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(bytes(frames))
    return output


class ToneAlarm:
    """Loop a generated WAV through ``aplay`` until stopped."""

    def __init__(
        self,
        command: Optional[Sequence[str]] = None,
        wav_path: Optional[str | Path] = None,
    ):
        self.command = list(command) if command is not None else None
        self.wav_path = (
            Path(wav_path)
            if wav_path is not None
            else Path(tempfile.gettempdir()) / f"oz64-alarm-{os.getpid()}.wav"
        )
        self._thread: Optional[threading.Thread] = None
        self._process: Optional[subprocess.Popen[bytes]] = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._prepared = False
        self._startup_warning = False

    def _resolved_command(self) -> Optional[list[str]]:
        if self.command is not None:
            return self.command
        if shutil.which("aplay"):
            return ["aplay", "-q", "-D", ALSA_DEVICE]
        return None

    def _prepare(self) -> None:
        if not self._prepared:
            write_alarm_wav(self.wav_path)
            self._prepared = True

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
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
                self._prepare()
            except OSError as error:
                LOG.warning("Could not create alarm sound: %s", error)
                return
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._run, args=(command,), name="alarm-sound", daemon=True
            )
            self._thread.start()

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
                    return
            self._stop.wait(0.15)

    def stop(self) -> None:
        self._stop.set()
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

    def close(self) -> None:
        self.stop()
        try:
            self.wav_path.unlink()
        except OSError:
            pass
