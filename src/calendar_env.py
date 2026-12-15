"""Read and update the clock's secret calendar URL environment file.

Calendar metadata (name, wake-up rules, and the environment variable that
holds the feed URL) lives in ``config/calendars.local.json``.  The actual
secret iCal URLs live in ``/etc/oz64-clock.env`` on the clock, owned by the
clock user with mode 600, and are loaded into the service environment by
systemd.  Nothing in this module prints or returns a URL in an error message.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Optional

DEFAULT_CALENDAR_ENV_PATH = Path("/etc/oz64-clock.env")

ENV_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ASSIGNMENT_PATTERN = re.compile(
    r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*="
)


def validate_env_name(name: object) -> str:
    if not isinstance(name, str) or not ENV_NAME_PATTERN.fullmatch(name):
        raise ValueError("environment variable name is invalid")
    return name


def validate_env_value(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError("environment variable value is empty")
    if any(character.isspace() or ord(character) < 32 for character in value):
        raise ValueError("environment variable value contains whitespace")
    return value


def _read_lines(path: Path) -> list[str]:
    try:
        text = path.read_text()
    except FileNotFoundError:
        return []
    return text.splitlines()


def env_file_keys(path: str | Path) -> set[str]:
    """Return the variable names defined in an env file, without values."""
    keys: set[str] = set()
    for line in _read_lines(Path(path)):
        match = _ASSIGNMENT_PATTERN.match(line)
        if match:
            keys.add(match.group(1))
    return keys


def _write_env_text(path: Path, text: str) -> None:
    """Write the env file with owner-only permissions.

    On the clock, ``/etc`` is not writable by the service user even though the
    env file itself is.  Prefer an atomic replace when possible, and fall back
    to truncating the existing owner-writable file when the directory denies
    temporary-file creation.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        descriptor = os.open(
            temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600
        )
        try:
            with os.fdopen(descriptor, "w") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
        except Exception:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        return
    except PermissionError:
        try:
            os.unlink(temporary)
        except OSError:
            pass

    descriptor = os.open(
        path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600
    )
    with os.fdopen(descriptor, "w") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.chmod(path, 0o600)
    except PermissionError:
        pass


def _updated_text(
    lines: list[str], name: str, value: Optional[str]
) -> str:
    output: list[str] = []
    replaced = False
    for line in lines:
        match = _ASSIGNMENT_PATTERN.match(line)
        if not match or match.group(1) != name:
            output.append(line)
            continue
        if value is not None and not replaced:
            output.append(f"{name}={value}")
            replaced = True
    if value is not None and not replaced:
        output.append(f"{name}={value}")
    if not output:
        return ""
    return "\n".join(output) + "\n"


def set_env_value(
    path: str | Path, name: str, value: str
) -> None:
    """Set ``name=value`` in an env file, preserving unrelated lines."""
    env_name = validate_env_name(name)
    env_value = validate_env_value(value)
    env_path = Path(path)
    lines = _read_lines(env_path)
    _write_env_text(env_path, _updated_text(lines, env_name, env_value))


def delete_env_value(path: str | Path, name: str) -> None:
    """Remove a variable from an env file, leaving other lines untouched."""
    env_name = validate_env_name(name)
    env_path = Path(path)
    lines = _read_lines(env_path)
    if not any(
        (match := _ASSIGNMENT_PATTERN.match(line))
        and match.group(1) == env_name
        for line in lines
    ):
        return
    _write_env_text(env_path, _updated_text(lines, env_name, None))
