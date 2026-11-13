#!/usr/bin/env bash
# Install and start the clock as a systemd service. Run on the Oz64 with sudo.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "Run this script with sudo: sudo bash scripts/install_service.sh" >&2
    exit 1
fi

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CLOCK_USER="${SUDO_USER:-debian}"
SERVICE_PATH="/etc/systemd/system/oz64-clock.service"

test -f "$REPO_DIR/src/main.py" || {
    echo "Could not find src/main.py under $REPO_DIR" >&2
    exit 1
}
test -e /dev/fb0 || {
    echo "Warning: /dev/fb0 does not exist yet; the service will retry after boot." >&2
}

cat > "$SERVICE_PATH" <<EOF
[Unit]
Description=Oz64 framebuffer clock
After=local-fs.target
Wants=local-fs.target

[Service]
Type=simple
User=$CLOCK_USER
SupplementaryGroups=video
WorkingDirectory=$REPO_DIR
Environment=PYTHONUNBUFFERED=1
ExecStart=/usr/bin/python3 -m src.main --config $REPO_DIR/config/settings.json
Restart=always
RestartSec=2
Nice=5
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable oz64-clock.service
systemctl restart oz64-clock.service
sleep 1
systemctl --no-pager --full status oz64-clock.service || true
