#!/usr/bin/env python3
"""Root-owned helper for listing, adding, and reordering saved Wi-Fi networks.

The clock service runs as the unprivileged ``debian`` user and cannot access
the wpa_supplicant control socket or write ``/etc/wpa_supplicant.conf``.  This
script is installed as ``/usr/local/sbin/oz64-wifi`` with a narrow sudo rule.
It is invoked with a JSON request on stdin:

    {"action": "list"}
    {"action": "add", "ssid": "Home", "password": "secret"}
    {"action": "order", "order": [1, 0, 2, 3]}

Only the SSID, network id, priority, and flags are returned.  PSKs are never
read or printed back.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

WPA_CLI = (
    os.environ.get("OZ64_WPA_CLI")
    or shutil.which("wpa_cli")
    or "/usr/sbin/wpa_cli"
)
INTERFACE = os.environ.get("OZ64_WIFI_INTERFACE", "wlan0")
CONFIG_PATH = Path("/etc/wpa_supplicant.conf")
BACKUP_PATH = Path("/etc/wpa_supplicant.conf.oz64-backup")
MAX_INPUT_BYTES = 64 * 1024
MAX_NETWORKS = 64
COMMAND_TIMEOUT_SECONDS = 10


class WifiError(Exception):
    """A user-facing Wi-Fi management error."""


@dataclass(frozen=True)
class Network:
    id: int
    ssid: str
    priority: int
    current: bool
    disabled: bool


def _run_wpa(*arguments: str) -> str:
    try:
        result = subprocess.run(
            [WPA_CLI, "-i", INTERFACE, *arguments],
            capture_output=True,
            text=True,
            timeout=COMMAND_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise WifiError(f"Could not run wpa_cli: {error}") from error

    output = (result.stdout or "").strip()
    if result.returncode != 0:
        message = output or (result.stderr or "").strip()
        raise WifiError(message or "wpa_cli failed")
    return output


def parse_network_list(output: str) -> list[tuple[int, str, str]]:
    """Parse the tab-separated ``wpa_cli list_networks`` output."""
    networks: list[tuple[int, str, str]] = []
    for raw_line in output.splitlines():
        line = raw_line.strip("\r")
        if (
            not line
            or line.startswith("network id /")
            or line.startswith("Selected interface")
        ):
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        try:
            network_id = int(parts[0].strip())
        except ValueError:
            continue
        ssid = parts[1].strip()
        flags = parts[3].strip() if len(parts) > 3 else ""
        networks.append((network_id, ssid, flags))
    return networks


def read_networks() -> list[Network]:
    """Return saved networks sorted by priority, highest first."""
    listed = parse_network_list(_run_wpa("list_networks"))
    networks: list[Network] = []
    for network_id, ssid, flags in listed:
        priority_text = _run_wpa(
            "get_network", str(network_id), "priority"
        ).strip()
        try:
            priority = int(priority_text.splitlines()[0].strip())
        except (IndexError, ValueError):
            priority = 0
        networks.append(
            Network(
                id=network_id,
                ssid=ssid,
                priority=priority,
                current="[CURRENT]" in flags,
                disabled="[DISABLED]" in flags,
            )
        )
    networks.sort(key=lambda network: (-network.priority, network.id))
    return networks


def public_networks(networks: list[Network]) -> list[dict[str, Any]]:
    """Return only the fields the website is allowed to see."""
    return [
        {
            "id": network.id,
            "ssid": network.ssid,
            "priority": network.priority,
            "current": network.current,
            "disabled": network.disabled,
        }
        for network in networks
    ]


def validate_order(raw: Any, networks: list[Network]) -> list[int]:
    if not isinstance(raw, list) or not raw:
        raise WifiError("'order' must be a non-empty list of network ids")
    if len(raw) > MAX_NETWORKS:
        raise WifiError("Too many networks")

    order: list[int] = []
    for value in raw:
        if isinstance(value, bool):
            raise WifiError("'order' must contain integer network ids")
        try:
            order.append(int(value))
        except (TypeError, ValueError) as error:
            raise WifiError(
                "'order' must contain integer network ids"
            ) from error

    if len(order) != len(set(order)):
        raise WifiError("'order' contains duplicate network ids")
    if set(order) != {network.id for network in networks}:
        raise WifiError(
            "'order' must contain every saved network exactly once"
        )
    return order


def assign_priorities(
    order: list[int], networks: list[Network]
) -> dict[int, int]:
    """Reassign the existing priority values to the new order.

    The set of values stays the same, so reordering does not change the scale
    used by the current configuration.  If every saved network has the same
    priority, fall back to a distinct descending set.
    """
    values = sorted(
        (network.priority for network in networks), reverse=True
    )
    if len(values) != len(set(values)):
        values = [
            (len(order) - index) * 10 for index in range(len(order))
        ]
    return {
        network_id: values[index]
        for index, network_id in enumerate(order)
    }


def _secure_permissions(path: Path) -> None:
    """Keep the Wi-Fi config and its backup owner-only."""
    try:
        os.chmod(path, 0o600)
    except OSError as error:
        raise WifiError(
            f"Could not secure permissions on {path}: {error}"
        ) from error


def _save_backup() -> None:
    try:
        shutil.copy2(CONFIG_PATH, BACKUP_PATH)
    except OSError as error:
        raise WifiError(
            f"Could not back up {CONFIG_PATH}: {error}"
        ) from error
    _secure_permissions(BACKUP_PATH)


def apply_order(raw_order: Any) -> list[Network]:
    networks = read_networks()
    order = validate_order(raw_order, networks)
    priorities = assign_priorities(order, networks)

    for network_id in order:
        _run_wpa(
            "set_network",
            str(network_id),
            "priority",
            str(priorities[network_id]),
        )

    _save_backup()
    _run_wpa("save_config")
    _secure_permissions(CONFIG_PATH)
    return read_networks()


def validate_new_network(
    raw_ssid: Any, raw_password: Any, networks: list[Network]
) -> tuple[str, str]:
    if not isinstance(raw_ssid, str):
        raise WifiError("Network name is required")
    ssid = raw_ssid.strip()
    if not ssid:
        raise WifiError("Network name is required")
    if len(ssid.encode("utf-8")) > 32:
        raise WifiError("Network name is too long (max 32 bytes)")
    if any(ord(ch) < 32 or ch in '"\\' for ch in ssid):
        raise WifiError("Network name contains unsupported characters")
    if any(network.ssid == ssid for network in networks):
        raise WifiError(f"The network '{ssid}' is already saved")

    if raw_password is None:
        raw_password = ""
    if not isinstance(raw_password, str):
        raise WifiError("Password must be text")
    password = raw_password
    if password:
        if any(ord(ch) < 32 or ch in '"\\' for ch in password):
            raise WifiError("Password contains unsupported characters")
        is_hex_psk = len(password) == 64 and bool(
            re.fullmatch(r"[0-9a-fA-F]{64}", password)
        )
        if not is_hex_psk and not 8 <= len(password) <= 63:
            raise WifiError("Password must be 8 to 63 characters")
    return ssid, password


def _expect_ok(output: str, action: str) -> None:
    lines = [line.strip() for line in (output or "").splitlines() if line.strip()]
    if not lines or lines[-1] != "OK":
        raise WifiError(f"Could not {action} on the clock")


def add_network(raw_ssid: Any, raw_password: Any) -> list[Network]:
    networks = read_networks()
    ssid, password = validate_new_network(raw_ssid, raw_password, networks)

    added = _run_wpa("add_network").strip().splitlines()
    network_id = added[-1].strip() if added else ""
    if not network_id.isdigit():
        raise WifiError("Could not allocate a saved network entry")

    try:
        _expect_ok(
            _run_wpa(
                "set_network", network_id, "ssid", f'"{ssid}"'
            ),
            "save the network name",
        )
        if password:
            _expect_ok(
                _run_wpa(
                    "set_network", network_id, "psk", f'"{password}"'
                ),
                "save the network password",
            )
        else:
            _expect_ok(
                _run_wpa(
                    "set_network", network_id, "key_mgmt", "NONE"
                ),
                "save the open network",
            )
        priorities = [network.priority for network in networks]
        if priorities:
            lowest = min(priorities)
            priority = lowest - 10 if lowest > 0 else lowest - 1
        else:
            priority = 0
        _expect_ok(
            _run_wpa(
                "set_network", network_id, "priority", str(priority)
            ),
            "save the network order",
        )
    except WifiError:
        try:
            _run_wpa("remove_network", network_id)
        except Exception:
            pass
        raise

    _save_backup()
    _expect_ok(_run_wpa("save_config"), "save the Wi-Fi configuration")
    _secure_permissions(CONFIG_PATH)
    return read_networks()


def _read_request() -> dict[str, Any]:
    raw = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
    if len(raw) > MAX_INPUT_BYTES:
        raise WifiError("Request is too large")
    try:
        request = json.loads(raw.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise WifiError("Invalid JSON request") from error
    if not isinstance(request, dict):
        raise WifiError("Invalid JSON request")
    return request


def main() -> int:
    try:
        request = _read_request()
        action = request.get("action")
        if action == "list":
            networks = read_networks()
        elif action == "add":
            networks = add_network(
                request.get("ssid"), request.get("password", "")
            )
        elif action == "order":
            networks = apply_order(request.get("order"))
        else:
            raise WifiError("Unknown action")
        print(json.dumps({"ok": True, "networks": public_networks(networks)}))
        return 0
    except (WifiError, OSError, ValueError) as error:
        print(json.dumps({"ok": False, "error": str(error)}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
