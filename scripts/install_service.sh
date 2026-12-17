#!/usr/bin/env bash
# Install and start the clock as a systemd service. Run on the Oz64 with sudo.
set -euo pipefail
export PATH=/usr/sbin:/sbin:$PATH

if [ "$(id -u)" -ne 0 ]; then
    echo "Run this script with sudo: sudo bash scripts/install_service.sh" >&2
    exit 1
fi

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CLOCK_USER="${SUDO_USER:-debian}"
SERVICE_PATH="/etc/systemd/system/oz64-clock.service"
BACKLIGHT_SERVICE_PATH="/etc/systemd/system/oz64-backlight.service"
HOTSPOT_SERVICE_PATH="/etc/systemd/system/oz64-hotspot.service"
HOTSPOT_CONFIG_PATH="/etc/oz64-hotspot.conf"
CALENDAR_ENV_PATH="/etc/oz64-clock.env"
CALENDAR_ENV_DIR="/etc/systemd/system/oz64-clock.service.d"
WIFI_HELPER_PATH="/usr/local/sbin/oz64-wifi"
WIFI_SUDOERS_PATH="/etc/sudoers.d/oz64-wifi"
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
if ! command -v mpg123 >/dev/null 2>&1 || ! command -v ffprobe >/dev/null 2>&1 || ! python3 -c "import PIL" >/dev/null 2>&1; then
    echo "Installing mpg123, ffmpeg, Pillow, and DejaVu fonts..."
    apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq mpg123 ffmpeg python3-pil fonts-dejavu-core
fi

# The setup hotspot needs hostapd, dnsmasq, iw, and iptables.  Install them if
# this is a fresh image so the service can start immediately.
MISSING_HOTSPOT_TOOLS=""
for tool in iw hostapd dnsmasq iptables; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        MISSING_HOTSPOT_TOOLS="$MISSING_HOTSPOT_TOOLS $tool"
    fi
done
if [ -n "$MISSING_HOTSPOT_TOOLS" ]; then
    echo "Installing hotspot packages:$MISSING_HOTSPOT_TOOLS"
    apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq $MISSING_HOTSPOT_TOOLS
fi

# Install the narrow root helper used by the website to reorder saved Wi-Fi
# networks.  The helper is root-owned; the clock user may run only this exact
# command through sudo.
test -f "$REPO_DIR/scripts/wifi_manager.py" || {
    echo "Could not find scripts/wifi_manager.py" >&2
    exit 1
}
install -o root -g root -m 0755 \
    "$REPO_DIR/scripts/wifi_manager.py" "$WIFI_HELPER_PATH"
cat > "$WIFI_SUDOERS_PATH" <<EOF
$CLOCK_USER ALL=(root) NOPASSWD: $WIFI_HELPER_PATH
EOF
chmod 440 "$WIFI_SUDOERS_PATH"
visudo -cf "$WIFI_SUDOERS_PATH" >/dev/null

# Keep the user-editable hotspot settings out of the tracked repository.
if [ ! -f "$HOTSPOT_CONFIG_PATH" ]; then
    cat > "$HOTSPOT_CONFIG_PATH" <<'EOF'
# Oz64 setup hotspot. Edit and run: sudo systemctl restart oz64-hotspot
HOTSPOT_SSID="CE-PSU4250-Board"
HOTSPOT_PASSPHRASE="oz64clock"
HOTSPOT_COUNTRY="US"
HOTSPOT_CHANNEL=6
HOTSPOT_ADDRESS="192.168.42.1"
HOTSPOT_PREFIX=24
HOTSPOT_DHCP_START="192.168.42.10"
HOTSPOT_DHCP_END="192.168.42.100"
HOTSPOT_UPLINK="wlan0"
HOTSPOT_AP_IFACE="wlan0ap"
HOTSPOT_PHY="phy0"
HOTSPOT_DNS_1="1.1.1.1"
HOTSPOT_DNS_2="8.8.8.8"
EOF
    chmod 600 "$HOTSPOT_CONFIG_PATH"
fi

# The hotspot runs its own dnsmasq instance.  The distribution service would
# claim port 53 and conflict, so keep it disabled.
systemctl disable --now dnsmasq.service 2>/dev/null || true

cat > "$HOTSPOT_SERVICE_PATH" <<EOF
[Unit]
Description=Oz64 setup Wi-Fi hotspot (client + AP)
After=network-pre.target
Wants=network-pre.target
StartLimitIntervalSec=0

[Service]
Type=simple
ExecStart=/usr/bin/env bash $REPO_DIR/scripts/hotspot_setup.sh start
ExecStopPost=/usr/bin/env bash $REPO_DIR/scripts/hotspot_setup.sh stop
Restart=on-failure
RestartSec=3
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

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

# Secret calendar URLs live only on the clock, never in the repository.  The
# clock user owns the file (mode 600) so the LAN calendar API can add/remove
# feeds; systemd still loads it as root.
if [ ! -f "$CALENDAR_ENV_PATH" ]; then
    install -o "$CLOCK_USER" -g "$CLOCK_USER" -m 0600 /dev/null "$CALENDAR_ENV_PATH"
fi
chown "$CLOCK_USER:$CLOCK_USER" "$CALENDAR_ENV_PATH"
chmod 0600 "$CALENDAR_ENV_PATH"
install -d -m 0755 "$CALENDAR_ENV_DIR"
cat > "$CALENDAR_ENV_DIR/calendar.conf" <<EOF
[Service]
EnvironmentFile=$CALENDAR_ENV_PATH
EOF
chmod 0644 "$CALENDAR_ENV_DIR/calendar.conf"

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
systemctl enable oz64-hotspot.service
systemctl enable oz64-clock.service

if [ -x "$REPO_DIR/scripts/backlight_setup.sh" ]; then
    if ! "$REPO_DIR/scripts/backlight_setup.sh"; then
        echo "Warning: backlight setup failed; see hardware/wiring.md." >&2
    fi
fi

systemctl restart oz64-hotspot.service || true
sleep 2
if ! systemctl is-active --quiet oz64-hotspot.service; then
    echo "Warning: the Wi-Fi hotspot did not start; see: journalctl -u oz64-hotspot" >&2
fi

systemctl restart oz64-clock.service
sleep 1
systemctl --no-pager --full status oz64-clock.service || true
if systemctl is-active --quiet oz64-hotspot.service; then
    echo "Hotspot: active (SSID and password are in $HOTSPOT_CONFIG_PATH)."
else
    echo "Hotspot: not active (check journalctl -u oz64-hotspot)."
fi

echo
echo "Button access: $CLOCK_USER is now in the gpio group."
echo "PWM access: $CLOCK_USER is now in the gpio group for the backlight."
echo "Log out and back in (or run 'newgrp gpio') before using python3 -m src.buttons."
