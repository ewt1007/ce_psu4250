"""Client for the clock's root-owned Wi-Fi network helper.

The helper is installed as ``/usr/local/sbin/oz64-wifi`` and allows three
actions: list saved networks, add a saved network, and reorder priorities.  It runs as root so
it can talk to wpa_supplicant and rewrite ``/etc/wpa_supplicant.conf``; the
clock service itself remains unprivileged.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from typing import Any, Optional, Sequence

HELPER_COMMAND = ("sudo", "-n", "/usr/local/sbin/oz64-wifi")
MAX_ORDER = 64
HELPER_TIMEOUT_SECONDS = 20


class WifiError(RuntimeError):
    """Raised when the Wi-Fi helper cannot complete a request."""


@dataclass(frozen=True)
class WifiNetwork:
    """One saved Wi-Fi network, without any password material."""

    id: int
    ssid: str
    priority: int
    current: bool = False
    disabled: bool = False

    def payload(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "ssid": self.ssid,
            "priority": self.priority,
            "current": self.current,
            "disabled": self.disabled,
        }


def _parse_networks(value: Any) -> tuple[WifiNetwork, ...]:
    if not isinstance(value, list):
        raise WifiError("The Wi-Fi helper returned an invalid network list.")
    networks: list[WifiNetwork] = []
    for item in value:
        if not isinstance(item, dict):
            raise WifiError("The Wi-Fi helper returned an invalid network.")
        try:
            networks.append(
                WifiNetwork(
                    id=int(item["id"]),
                    ssid=str(item["ssid"]),
                    priority=int(item["priority"]),
                    current=bool(item.get("current", False)),
                    disabled=bool(item.get("disabled", False)),
                )
            )
        except (KeyError, TypeError, ValueError) as error:
            raise WifiError(
                "The Wi-Fi helper returned an invalid network."
            ) from error
    return tuple(networks)


class WifiManager:
    """Call the root helper through the narrow sudo rule."""

    def __init__(
        self,
        command: Optional[Sequence[str]] = None,
        timeout: int = HELPER_TIMEOUT_SECONDS,
    ):
        self.command = list(command) if command is not None else list(
            HELPER_COMMAND
        )
        self.timeout = timeout

    def _call(self, request: dict[str, Any]) -> tuple[WifiNetwork, ...]:
        try:
            result = subprocess.run(
                self.command,
                input=json.dumps(request),
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise WifiError(
                "Could not run the Wi-Fi helper on the clock."
            ) from error

        data: Any = None
        text = (result.stdout or "").strip()
        if text:
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                data = None

        if result.returncode != 0 or not isinstance(data, dict) or not data.get(
            "ok"
        ):
            message = ""
            if isinstance(data, dict):
                message = str(data.get("error") or "")
            if not message:
                message = (result.stderr or "").strip()
            raise WifiError(
                message or "The clock could not update Wi-Fi priorities."
            )
        return _parse_networks(data.get("networks"))

    def list_networks(self) -> tuple[WifiNetwork, ...]:
        return self._call({"action": "list"})

    def add_network(
        self, ssid: str, password: str = ""
    ) -> tuple[WifiNetwork, ...]:
        if not isinstance(ssid, str) or not ssid.strip():
            raise WifiError("Network name is required.")
        if not isinstance(password, str):
            raise WifiError("Password must be text.")
        return self._call(
            {"action": "add", "ssid": ssid.strip(), "password": password}
        )

    def reorder(self, order: Sequence[int]) -> tuple[WifiNetwork, ...]:
        if not order or len(order) > MAX_ORDER:
            raise WifiError("Invalid network order.")
        try:
            ids = [int(value) for value in order]
        except (TypeError, ValueError) as error:
            raise WifiError("Invalid network order.") from error
        return self._call({"action": "order", "order": ids})
