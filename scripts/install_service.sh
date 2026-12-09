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
BACKLIGHT_SERVICE_PATH="/etc/systemd/system/oz64-backlight.service"
GPIO_RULE_PATH="/etc/udev/rules.d/99-oz64-gpio.rules"
PWM_RULE_PATH="/etc/udev/rules.d/99-oz64-pwm.rules"

test -f "$REPO_DIR/src/main.py" || {
    echo "Could not find src/main.py under $REPO_DIR" >&2
    exit 1
}
test -e /dev/fb0 || {
    echo "Warning: /dev/fb0 does not exist yet; the service will retry after boot." >&2
}

# The GPIO character devices are root-only on the stock image.  Give the
# service (and the login user) access through a dedicated group; the alarm
# still works without buttons, but snooze/dismiss/toggle need this.
if ! getent group gpio >/dev/null; then
    groupadd --system gpio
fi
usermod -aG gpio "$CLOCK_USER"
cat > "$GPIO_RULE_PATH" <<'EOF'
# Oz64 clock buttons on /dev/gpiochip1 (XGPIOB lines 11, 12, 22).
SUBSYSTEM=="gpio", KERNEL=="gpiochip*", GROUP="gpio", MODE="0660"
EOF
cat > "$PWM_RULE_PATH" <<'EOF'
# Oz64 clock backlight on pwmchip0 channel 2 (header pin 12).
SUBSYSTEM=="pwm", KERNEL=="pwmchip*", GROUP="gpio", MODE="0660"
SUBSYSTEM=="pwm", KERNEL=="pwm[0-9]*", GROUP="gpio", MODE="0660"
EOF
udevadm control --reload-rules
udevadm trigger --subsystem-match=gpio
# Apply the group to devices that already exist without waiting for replug.
for chip in /dev/gpiochip*; do
    if [ -e "$chip" ]; then
        chgrp gpio "$chip"
        chmod 0660 "$chip"
    fi
done

if ! command -v aplay >/dev/null 2>&1; then
    echo "Note: install alsa-utils for alarm audio: sudo apt-get install -y alsa-utils"
fi

cat > "$BACKLIGHT_SERVICE_PATH" <<EOF
[Unit]
Description=Oz64 clock backlight PWM setup
After=local-fs.target
Before=oz64-clock.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/bin/env bash $REPO_DIR/scripts/backlight_setup.sh

[Install]
WantedBy=multi-user.target
EOF

cat > "$SERVICE_PATH" <<EOF
[Unit]
Description=Oz64 framebuffer clock
After=local-fs.target network-online.target sound.target oz64-backlight.service
Wants=local-fs.target network-online.target oz64-backlight.service

[Service]
Type=simple
User=$CLOCK_USER
SupplementaryGroups=video audio gpio
WorkingDirectory=$REPO_DIR
Environment=PYTHONUNBUFFERED=1
ExecStart=/usr/bin/python3 -m src.main --config $REPO_DIR/config/settings.json
ExecReload=/bin/kill -HUP \$MAINPID
Restart=always
RestartSec=2
Nice=5
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable oz64-backlight.service
systemctl enable oz64-clock.service

if [ -x "$REPO_DIR/scripts/backlight_setup.sh" ]; then
    if ! "$REPO_DIR/scripts/backlight_setup.sh"; then
        echo "Warning: backlight setup failed; see hardware/wiring.md." >&2
    fi
fi

systemctl restart oz64-clock.service
sleep 1
systemctl --no-pager --full status oz64-clock.service || true

echo
echo "Button access: $CLOCK_USER is now in the gpio group."
echo "PWM access: $CLOCK_USER is now in the gpio group for the backlight."
echo "Log out and back in (or run 'newgrp gpio') before using python3 -m src.buttons."
