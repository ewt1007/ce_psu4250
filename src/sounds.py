"""MP3 alarm sound library shared by the clock and its LAN web API.

Every alarm sound is stored as an MP3 file.  The six built-in profiles live in
``media/sounds/<name>.mp3``; sounds imported from the website live in
``media/sounds/custom/<name>.mp3`` (ignored by Git).  No WAV files are written
at runtime.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SOUNDS_DIR = REPO_ROOT / "media" / "sounds"
BUILTIN_SOUND_NAMES = ("beep", "chime", "pulse", "rise", "bell", "siren")
SOUND_NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
MAX_SOUND_BYTES = 10 * 1024 * 1024


class SoundError(ValueError):
    """An invalid sound operation that maps to an HTTP status."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def normalize_sound_name(value: object) -> str:
    """Turn a user-facing sound name into a safe lowercase identifier."""
    if not isinstance(value, str):
        raise ValueError("Sound name is required.")
    name = value.strip().lower()
    if not name:
        raise ValueError("Sound name is required.")
    slug = re.sub(r"[^a-z0-9]+", "_", name).strip("_")
    if not slug:
        raise ValueError("Sound name must contain letters or numbers.")
    if len(slug) > 64:
        raise ValueError("Sound name is too long (max 64 characters).")
    if not SOUND_NAME_PATTERN.fullmatch(slug):
        raise ValueError("Sound name contains invalid characters.")
    return slug


def sound_label(name: str) -> str:
    return name.replace("_", " ").replace("-", " ").title()


def _looks_like_mp3(data: bytes) -> bool:
    if len(data) < 4:
        return False
    if data.startswith(b"ID3"):
        return True
    # MPEG audio frame sync: eleven set bits (0xFFE0).
    return data[0] == 0xFF and (data[1] & 0xE0) == 0xE0


class SoundLibrary:
    """List, validate, store, and remove MP3 alarm sounds."""

    def __init__(self, root: str | Path = DEFAULT_SOUNDS_DIR):
        self.root = Path(root)
        self.custom_dir = self.root / "custom"
        self.builtin_names = tuple(
            name
            for name in BUILTIN_SOUND_NAMES
            if (self.root / f"{name}.mp3").is_file()
        )

    def _custom_files(self) -> dict[str, Path]:
        try:
            entries = list(self.custom_dir.iterdir())
        except OSError:
            return {}
        files: dict[str, Path] = {}
        for path in entries:
            if not path.is_file() or path.suffix.lower() != ".mp3":
                continue
            name = path.stem.lower()
            if SOUND_NAME_PATTERN.fullmatch(name):
                files[name] = path
        return files

    def _payload(self, name: str, path: Path, builtin: bool) -> dict[str, Any]:
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        return {
            "name": name,
            "label": sound_label(name),
            "builtin": builtin,
            "size": size,
            "filename": f"{name}.mp3",
        }

    def list(self) -> list[dict[str, Any]]:
        sounds: list[dict[str, Any]] = []
        for name in self.builtin_names:
            sounds.append(
                self._payload(name, self.root / f"{name}.mp3", True)
            )
        custom = self._custom_files()
        for name in sorted(custom):
            if name in self.builtin_names:
                continue
            sounds.append(self._payload(name, custom[name], False))
        return sounds

    def names(self) -> list[str]:
        return [sound["name"] for sound in self.list()]

    def path_for(self, name: str) -> Optional[Path]:
        try:
            normalized = normalize_sound_name(name)
        except ValueError:
            return None
        builtin = self.root / f"{normalized}.mp3"
        if normalized in self.builtin_names and builtin.is_file():
            return builtin
        custom = self._custom_files().get(normalized)
        return custom

    def exists(self, name: str) -> bool:
        return self.path_for(name) is not None

    def add(self, raw_name: object, data: bytes) -> dict[str, Any]:
        try:
            name = normalize_sound_name(raw_name)
        except ValueError as error:
            raise SoundError(str(error)) from error
        if name in self.builtin_names:
            raise SoundError(
                f"A built-in sound named '{name}' already exists.", 409
            )
        if name in self._custom_files():
            raise SoundError(
                f"A sound named '{name}' already exists.", 409
            )
        if not isinstance(data, (bytes, bytearray)) or not data:
            raise SoundError("MP3 file is empty.")
        if len(data) > MAX_SOUND_BYTES:
            raise SoundError(
                f"MP3 file is too large (max {MAX_SOUND_BYTES // (1024 * 1024)} MB).",
                413,
            )
        if not _looks_like_mp3(bytes(data[:16])):
            raise SoundError("Uploaded file is not a valid MP3 audio file.")
        self.custom_dir.mkdir(parents=True, exist_ok=True)
        target = self.custom_dir / f"{name}.mp3"
        temporary = self.custom_dir / f".{name}.mp3.tmp"
        descriptor = os.open(
            temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644
        )
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o644)
        os.replace(temporary, target)
        return self._payload(name, target, False)

    def delete(self, raw_name: object) -> str:
        try:
            name = normalize_sound_name(raw_name)
        except ValueError as error:
            raise SoundError(str(error)) from error
        if name in self.builtin_names:
            raise SoundError(
                "Built-in sounds cannot be removed.", 409
            )
        target = self._custom_files().get(name)
        if target is None:
            raise SoundError("Sound not found.", 404)
        try:
            target.unlink()
        except OSError as error:
            raise SoundError(
                "Could not remove the sound file.", 500
            ) from error
        return name


def resolve_sound_path(
    sound: Optional[str],
    library: Optional[SoundLibrary] = None,
) -> tuple[str, Optional[Path]]:
    """Return the effective sound name and MP3 path, falling back to beep."""
    sounds = library or SoundLibrary()
    try:
        name = normalize_sound_name(sound) if sound else "beep"
    except ValueError:
        name = "beep"
    path = sounds.path_for(name)
    if path is not None:
        return name, path
    fallback = sounds.path_for("beep")
    if fallback is None:
        return "beep", None
    return "beep", fallback

_MP3_BITRATES_MPEG1_LAYER3 = (
    0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0,
)
_MP3_BITRATES_MPEG2_LAYER3 = (
    0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0,
)
_MP3_SAMPLE_RATES = {
    3: (44100, 48000, 32000, 0),
    2: (22050, 24000, 16000, 0),
    0: (11025, 12000, 8000, 0),
}


def _mp3_duration_fallback(path: Path) -> Optional[float]:
    """Estimate MP3 duration by walking frame headers without ffprobe."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    offset = 0
    if data.startswith(b"ID3") and len(data) >= 10:
        size = 0
        for byte in data[6:10]:
            size = (size << 7) | (byte & 0x7F)
        offset = 10 + size
        if data[5] & 0x10:
            offset += 10
    total_seconds = 0.0
    frames = 0
    length = len(data)
    while offset + 4 <= length:
        if data[offset : offset + 3] == b"TAG":
            break
        if data[offset] != 0xFF or (data[offset + 1] & 0xE0) != 0xE0:
            offset += 1
            continue
        b1 = data[offset + 1]
        b2 = data[offset + 2]
        version = (b1 >> 3) & 0x03
        layer = (b1 >> 1) & 0x03
        bitrate_index = (b2 >> 4) & 0x0F
        sample_index = (b2 >> 2) & 0x03
        padding = (b2 >> 1) & 0x01
        if version not in _MP3_SAMPLE_RATES or layer != 1:
            offset += 1
            continue
        sample_rate = _MP3_SAMPLE_RATES[version][sample_index]
        if not sample_rate:
            offset += 1
            continue
        if version == 3:
            bitrate = _MP3_BITRATES_MPEG1_LAYER3[bitrate_index] * 1000
            samples = 1152
        else:
            bitrate = _MP3_BITRATES_MPEG2_LAYER3[bitrate_index] * 1000
            samples = 576
        if not bitrate:
            offset += 1
            continue
        frame_length = (144 if version == 3 else 72) * bitrate // sample_rate + padding
        if frame_length < 4:
            offset += 1
            continue
        total_seconds += samples / sample_rate
        frames += 1
        offset += frame_length
    if not frames:
        return None
    return total_seconds


def sound_duration_seconds(path: str | Path) -> Optional[float]:
    """Return the duration of an MP3 file in seconds, if it can be determined."""
    sound_path = Path(path)
    # The pure-Python frame walk is instant; ffprobe on the Oz64 can take
    # several seconds and would delay the test sound from starting.
    duration = _mp3_duration_fallback(sound_path)
    if duration is not None and duration > 0:
        return duration
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        try:
            result = subprocess.run(
                [
                    ffprobe,
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    str(sound_path),
                ],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if result.returncode == 0:
                duration = float((result.stdout or "").strip().splitlines()[0])
                if duration > 0:
                    return duration
        except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
            pass
    return _mp3_duration_fallback(sound_path)

