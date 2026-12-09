#!/usr/bin/env bash
# Configure the Oz64 backlight PWM at boot. Run as root.
#
# Header pin 12 is XGPIOB[19].  The pinmux below selects PWM[2], and the
# display's BL input is expected to be moved from +3V3 to physical pin 12.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "Run this script with sudo: sudo bash scripts/backlight_setup.sh" >&2
    exit 1
fi

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONFIG_PATH="${CONFIG_PATH:-$REPO_DIR/config/settings.json}"
PWM_ROOT="${PWM_ROOT:-/sys/class/pwm}"

# The values below match the tracked configuration.  They are replaced by the
# settings file when it can be read, so changing config/settings.json is enough.
PWM_CHIP="pwmchip0"
PWM_CHANNEL="2"
FREQUENCY_HZ="1000"
BRIGHTNESS="100"

if settings_line="$(
    PYTHONPATH="$REPO_DIR" python3 - "$CONFIG_PATH" <<'PY'
import sys

from src.settings import load_settings

backlight = load_settings(sys.argv[1]).backlight
print(
    backlight.pwm_chip,
    backlight.pwm_channel,
    backlight.frequency_hz,
    backlight.brightness,
)
PY
)"; then
    read -r PWM_CHIP PWM_CHANNEL FREQUENCY_HZ BRIGHTNESS <<< "$settings_line"
else
    echo "Warning: could not read backlight settings; using defaults." >&2
fi

# The vendor image ships the PWM controller as a module.  Try the common names
# and ignore failures when the driver is already built in or not available.
if command -v modprobe >/dev/null 2>&1; then
    for module in cv180x_pwm cv181x_pwm pwm-cvitek pwm_cvitek \
        pwm_cv1800 pwm_sophgo_sg2042 pwm-sophgo-sg2042 soph_pwm; do
        modprobe "$module" 2>/dev/null || true
    done
fi

# The scpcom/NatTuck image keeps extra vendor modules under /mnt/system/ko
# instead of /lib/modules.  Load the PWM module directly if modprobe missed it.
if [ ! -d "$PWM_ROOT/pwmchip0" ] && [ ! -d "$PWM_ROOT/pwmprocessor0" ] \
    && command -v insmod >/dev/null 2>&1; then
    for module in /mnt/system/ko/*/cv180x_pwm.ko \
        /mnt/system/ko/*/cv181x_pwm.ko \
        /mnt/system/ko/*/pwm-cvitek.ko \
        /mnt/system/ko/*/pwm_cvitek.ko \
        /mnt/system/ko/cv180x_pwm.ko \
        /mnt/system/ko/cv181x_pwm.ko \
        /mnt/system/ko/pwm-cvitek.ko \
        /mnt/system/ko/pwm_cvitek.ko; do
        if [ -f "$module" ]; then
            insmod "$module" 2>/dev/null || true
        fi
    done
fi

# The button inputs are active-low.  The kernel's bias request is unreliable
# on this image, and a floating blue line can look permanently pressed, so
# enable the pad pull-ups directly: bit 2 = pull-up, bit 3 = pull-down.
# These are VIVO_D10/B11, VIVO_D9/B12, and VIVO_CLK/B22.
if [ "${SET_BUTTON_PULLUPS:-1}" = "1" ] \
    && command -v devmem >/dev/null 2>&1; then
    for reg in 0x03001c00 0x03001c04 0x03001c2c; do
        current="$(devmem "$reg" 32)"
        value=$(( (current & ~0x8) | 0x4 ))
        devmem "$reg" 32 "$value" >/dev/null
    done
fi

# VIVO_D2 (XGPIOB[19], physical pin 12) function 6 is PWM[2].
# Skip this with SET_PINMUX=0 if you use a different PWM pin.
FMUX_REG="${FMUX_REG:-0x03001154}"
FMUX_PWM2="${FMUX_PWM2:-6}"
if [ "${SET_PINMUX:-1}" = "1" ]; then
    if command -v devmem >/dev/null 2>&1; then
        current="$(devmem "$FMUX_REG" 32)"
        value=$(( (current & ~0x7) | FMUX_PWM2 ))
        devmem "$FMUX_REG" 32 "$value" >/dev/null
    else
        python3 - "$FMUX_REG" "$FMUX_PWM2" <<'PY'
import mmap
import os
import struct
import sys

address = int(sys.argv[1], 0)
function = int(sys.argv[2], 0)
page_size = os.sysconf("SC_PAGE_SIZE")
base = address & ~(page_size - 1)
offset = address - base

with open("/dev/mem", "r+b", buffering=0) as memory:
    with mmap.mmap(memory.fileno(), page_size, offset=base) as mapping:
        value = struct.unpack_from("<I", mapping, offset)[0]
        value = (value & ~0x7) | function
        struct.pack_into("<I", mapping, offset, value)
PY
    fi
fi

chip_path="$PWM_ROOT/$PWM_CHIP"
if [ ! -d "$chip_path" ] && [[ "$PWM_CHIP" == pwmchip* ]]; then
    alias_path="$PWM_ROOT/pwmprocessor${PWM_CHIP#pwmchip}"
    [ -d "$alias_path" ] && chip_path="$alias_path"
fi
if [ ! -d "$chip_path" ] && [[ "$PWM_CHIP" == pwmprocessor* ]]; then
    alias_path="$PWM_ROOT/pwmchip${PWM_CHIP#pwmprocessor}"
    [ -d "$alias_path" ] && chip_path="$alias_path"
fi
channel_path="$chip_path/pwm$PWM_CHANNEL"
if [ ! -d "$chip_path" ]; then
    echo "PWM chip not found: $chip_path" >&2
    echo "Available PWM chips:" >&2
    ls "$PWM_ROOT" >&2 2>/dev/null || true
    echo "Check the PWM module with: dmesg | grep -i pwm" >&2
    exit 1
fi

if [ ! -d "$channel_path" ]; then
    if [ ! -w "$chip_path/export" ]; then
        echo "PWM channel $channel_path is not exported and" \
            "$chip_path/export is not writable." >&2
        exit 1
    fi
    echo "$PWM_CHANNEL" > "$chip_path/export"
    for _ in $(seq 1 50); do
        [ -d "$channel_path" ] && break
        sleep 0.02
    done
fi

if [ ! -d "$channel_path" ]; then
    echo "PWM channel $channel_path did not appear after export." >&2
    exit 1
fi

period_ns=$((1000000000 / FREQUENCY_HZ))
[ "$period_ns" -lt 2 ] && period_ns=2
duty_ns=$((period_ns * BRIGHTNESS / 100))
[ "$duty_ns" -ge "$period_ns" ] && duty_ns=$((period_ns - 1))
[ "$duty_ns" -lt 1 ] && duty_ns=1

echo 0 > "$channel_path/enable" 2>/dev/null || true
echo "$period_ns" > "$channel_path/period"
echo "$duty_ns" > "$channel_path/duty_cycle"
echo 1 > "$channel_path/enable"

# Let the service user update brightness without root.  The udev rule handles
# newly exported channels; this covers the channel exported above.
pwm_files=(
    "$channel_path/period"
    "$channel_path/duty_cycle"
    "$channel_path/enable"
)
if getent group gpio >/dev/null 2>&1; then
    chgrp gpio "${pwm_files[@]}" 2>/dev/null || true
fi
chmod 0660 "${pwm_files[@]}" 2>/dev/null || true

echo "Backlight PWM: $channel_path at ${BRIGHTNESS}% (${FREQUENCY_HZ} Hz)"
