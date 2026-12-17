"""Play MP3 alarm sounds through the SG2000 DAC.

Every alarm sound is an MP3 file managed by :mod:`src.sounds`.  The Oz64 image
exposes the SG2000 DAC as an ALSA playback device; ``mpg123`` is used to play
and loop the selected MP3 through that device.  Nothing here is required for
the clock to run: if ``mpg123`` or the sound card is missing, the alarm still
flashes the screen and logs a warning.
"""

from __future__ import annotations

import logging
import math
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional, Sequence

from .sounds import (
    BUILTIN_SOUND_NAMES,
    SoundLibrary,
    normalize_sound_name,
    resolve_sound_path,
    sound_duration_seconds,
)

LOG = logging.getLogger(__name__)

_ACTIVE_PLAYBACK_LOCK = threading.Lock()
_ACTIVE_PLAYBACKS = 0


def _begin_playback() -> None:
    global _ACTIVE_PLAYBACKS
    with _ACTIVE_PLAYBACK_LOCK:
        _ACTIVE_PLAYBACKS += 1


def _end_playback() -> None:
    global _ACTIVE_PLAYBACKS
    with _ACTIVE_PLAYBACK_LOCK:
        _ACTIVE_PLAYBACKS = max(0, _ACTIVE_PLAYBACKS - 1)


def _has_active_playback() -> bool:
    with _ACTIVE_PLAYBACK_LOCK:
        return _ACTIVE_PLAYBACKS > 0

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
DAC_VOLUME_CONTROL = "DAC"
# The SG2000 DAC mixer accepts 0-32, but writing the top raw value 32 can mute
# or break playback, so map 100% to raw 31.
DAC_VOLUME_MAX = 31
FADE_SECONDS = 0.01
# Let the DAC settle after powering it back up before the first sample plays.
DAC_SETTLE_SECONDS = 0.05
DEFAULT_ALARM_SOUND = "beep"

ALARM_SOUND_NAMES = BUILTIN_SOUND_NAMES


def alarm_sound_name(sound: Optional[str]) -> str:
    """Return a valid sound identifier, falling back to the default."""
    try:
        return normalize_sound_name(sound or DEFAULT_ALARM_SOUND)
    except ValueError:
        LOG.warning(
            "Unknown alarm sound %r; using %s", sound, DEFAULT_ALARM_SOUND
        )
        return DEFAULT_ALARM_SOUND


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

    def set_volume(self, percent: int) -> None:
        """Set the DAC playback volume to 0-100 percent."""
        if isinstance(percent, bool) or not isinstance(percent, int):
            raise ValueError("Volume must be an integer percentage")
        if not 0 <= percent <= 100:
            raise ValueError("Volume must be between 0 and 100")
        raw = int(round(percent * DAC_VOLUME_MAX / 100))
        with self._lock:
            self._run("sset", DAC_VOLUME_CONTROL, str(raw))


class ToneAlarm:
    """Loop an MP3 alarm sound through ``mpg123`` until stopped."""

    def __init__(
        self,
        command: Optional[Sequence[str]] = None,
        mixer: Optional[AlsaMixer] = None,
        sounds: Optional[SoundLibrary] = None,
    ):
        self.command = list(command) if command is not None else None
        self.sounds = sounds if sounds is not None else SoundLibrary()
        # Only touch real hardware for the default player command.  Tests and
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
        self._sound_name: Optional[str] = None
        self._sound_path: Optional[Path] = None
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
        if shutil.which("mpg123"):
            # The SG2000 DAC fails at 44.1 kHz/22.05 kHz; resample to 16 kHz.
            return ["mpg123", "-q", "-r", "16000", "-a", ALSA_DEVICE]
        return None

    def start(
        self, sound: Optional[str] = None, plays: Optional[int] = None
    ) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                resolved = resolve_sound_path(sound, self.sounds)[0]
                if self._sound_name == resolved:
                    return
                self.stop()
            command = self._resolved_command()
            if command is None:
                if not self._startup_warning:
                    LOG.warning(
                        "mpg123 is not installed; the alarm will be visual only. "
                        "Install mpg123 to enable sound."
                    )
                    self._startup_warning = True
                return
            name, path = resolve_sound_path(sound, self.sounds)
            if path is None:
                LOG.warning("No alarm MP3 sound file is available")
                return
            if self._mixer is not None:
                self._mixer.set_enabled(True)
                time.sleep(DAC_SETTLE_SECONDS)
            self._stop.clear()
            self._playing.set()
            self._sound_name = name
            self._sound_path = path
            self._thread = threading.Thread(
                target=self._run,
                args=(command, path, plays),
                name="alarm-sound",
                daemon=True,
            )
            _begin_playback()
            try:
                self._thread.start()
            except Exception:
                _end_playback()
                raise

    def _power_off(self) -> None:
        if self._mixer is not None:
            self._mixer.set_enabled(False)

    def _guard_idle_output(self) -> None:
        while not self._closed.is_set():
            with self._lock:
                if not self._playing.is_set() and not _has_active_playback():
                    self._power_off()
            self._closed.wait(5.0)

    def _run(
        self,
        command: list[str],
        path: Path,
        plays: Optional[int] = None,
    ) -> None:
        failures = 0
        completed = 0
        try:
            while not self._stop.is_set():
                try:
                    process = subprocess.Popen(
                        command + [str(path)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                except OSError as error:
                    LOG.warning("Could not start alarm sound: %s", error)
                    self._playing.clear()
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
                            "mpg123 exited with status %s; the alarm will be visual only",
                            process.returncode,
                        )
                        self._playing.clear()
                        return
                else:
                    completed += 1
                    if plays is not None and completed >= plays:
                        self._playing.clear()
                        return
                self._stop.wait(0.15)
        finally:
            _end_playback()
            if not self._playing.is_set() and not _has_active_playback():
                self._power_off()

    def set_volume(self, percent: int) -> None:
        if self._mixer is not None:
            self._mixer.set_volume(percent)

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
        self._sound_path = None
        if not _has_active_playback():
            self._power_off()

    def close(self) -> None:
        self._closed.set()
        self.stop()
        guard = self._guard_thread
        if guard is not None and guard.is_alive():
            guard.join(timeout=2)
        self._guard_thread = None

class SoundPreview:
    """Play one MP3 sound for a short preview and stop it automatically."""

    def __init__(
        self,
        sounds: Optional[SoundLibrary] = None,
        command: Optional[Sequence[str]] = None,
        mixer: Optional[AlsaMixer] = None,
    ):
        self._alarm = ToneAlarm(
            command=command, mixer=mixer, sounds=sounds
        )
        self._lock = threading.Lock()
        self._timer: Optional[threading.Timer] = None
        self._generation = 0
        self.last_playback_seconds = 0.0

    def play(self, sound: str, seconds: float = 5.0) -> str:
        """Start a preview; returns the resolved sound name.

        Sounds shorter than ``seconds`` are repeated enough times to reach at
        least that duration.  Sounds at least that long play once in full.
        """
        name, path = resolve_sound_path(sound, self._alarm.sounds)
        if path is None:
            raise ValueError("Sound not found")
        duration = sound_duration_seconds(path)
        if not duration or duration <= 0:
            duration = float(seconds)
        if duration >= seconds:
            plays = 1
            total_seconds = duration
        else:
            plays = max(
                1, int(math.ceil(seconds / duration - 1e-9))
            )
            total_seconds = duration * plays
        with self._lock:
            self._generation += 1
            generation = self._generation
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            self._alarm.stop()
            self._alarm.start(name, plays=plays)
            self.last_playback_seconds = total_seconds
            timer = threading.Timer(
                total_seconds + 1.0,
                self._stop_after,
                args=(generation,),
            )
            timer.daemon = True
            self._timer = timer
            timer.start()
        return name

    def _stop_after(self, generation: int) -> None:
        with self._lock:
            if generation != self._generation:
                return
            self._alarm.stop()
            self._timer = None

    def set_volume(self, percent: int) -> None:
        self._alarm.set_volume(percent)

    def stop(self) -> None:
        with self._lock:
            self._generation += 1
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            self._alarm.stop()

    def close(self) -> None:
        self.stop()
        self._alarm.close()

