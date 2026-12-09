#!/usr/bin/env bash
# Reload the clock's GPIO button reader without rebooting the board.
# Run on the Oz64 with sudo.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "Run this script with sudo: sudo bash scripts/refresh_buttons.sh" >&2
    exit 1
fi

if systemctl reload oz64-clock.service; then
    echo "Buttons reloaded; the clock kept its in-memory alarm overrides."
else
    echo "Reload failed; restarting the clock service instead." >&2
    systemctl restart oz64-clock.service
    echo "Clock service restarted."
fi

systemctl --no-pager --full status oz64-clock.service | head -12 || true
