#!/usr/bin/env bash
# Start the Oz64 setup hotspot while keeping wlan0 connected as a client.
#
# The AIC8800 radio supports concurrent managed + AP interfaces, so the clock
# can stay on the home Wi-Fi and still broadcast a setup network.  The AP lives
# on wlan0ap; the client connection remains on wlan0.
#
# Usage:
#   hotspot_setup.sh start   # called by oz64-hotspot.service
#   hotspot_setup.sh stop    # called by ExecStopPost
#   hotspot_setup.sh status
set -euo pipefail
export PATH=/usr/sbin:/sbin:/usr/bin:/bin

CONFIG_FILE="${HOTSPOT_CONFIG:-/etc/oz64-hotspot.conf}"

HOTSPOT_SSID="${HOTSPOT_SSID:-CE-PSU4250-Board}"
HOTSPOT_PASSPHRASE="${HOTSPOT_PASSPHRASE:-oz64clock}"
HOTSPOT_COUNTRY="${HOTSPOT_COUNTRY:-US}"
HOTSPOT_CHANNEL="${HOTSPOT_CHANNEL:-6}"
HOTSPOT_ADDRESS="${HOTSPOT_ADDRESS:-192.168.42.1}"
HOTSPOT_PREFIX="${HOTSPOT_PREFIX:-24}"
HOTSPOT_DHCP_START="${HOTSPOT_DHCP_START:-192.168.42.10}"
HOTSPOT_DHCP_END="${HOTSPOT_DHCP_END:-192.168.42.100}"
HOTSPOT_UPLINK="${HOTSPOT_UPLINK:-wlan0}"
HOTSPOT_AP_IFACE="${HOTSPOT_AP_IFACE:-wlan0ap}"
HOTSPOT_PHY="${HOTSPOT_PHY:-phy0}"
HOTSPOT_DNS_1="${HOTSPOT_DNS_1:-1.1.1.1}"
HOTSPOT_DNS_2="${HOTSPOT_DNS_2:-8.8.8.8}"

if [ -r "$CONFIG_FILE" ]; then
    # shellcheck disable=SC1090
    . "$CONFIG_FILE"
fi

RUN_DIR="/run/oz64-hotspot"
HOSTAPD_CONF="/etc/hostapd/oz64-hotspot.conf"
DNSMASQ_CONF="/etc/oz64-hotspot-dnsmasq.conf"
DNSMASQ_DIR="/etc/oz64-hotspot.d"
PID_FILE="$RUN_DIR/dnsmasq.pid"

log() {
    echo "[oz64-hotspot] $*"
}

wait_for_phy() {
    for _ in $(seq 1 120); do
        if [ -d "/sys/class/ieee80211/$HOTSPOT_PHY" ]; then
            return 0
        fi
        sleep 0.5
    done
    log "wireless phy $HOTSPOT_PHY was not found"
    return 1
}

wait_for_sta() {
    # Let the normal client connection settle first.  Starting the AP before
    # wpa_supplicant finishes its channel setup can leave wlan0ap in managed
    # mode on the AIC8800 even though hostapd thinks it is running.
    for _ in $(seq 1 60); do
        if ip link show "$HOTSPOT_UPLINK" >/dev/null 2>&1 \
            && wpa_cli -i "$HOTSPOT_UPLINK" status 2>/dev/null \
                | grep -q "wpa_state=COMPLETED"; then
            return 0
        fi
        sleep 0.5
    done
    log "client Wi-Fi did not connect; starting hotspot anyway"
    return 0
}

ap_is_active() {
    hostapd_cli -p "$RUN_DIR/hostapd" -i "$HOTSPOT_AP_IFACE" \
        status 2>/dev/null | grep -q "state=ENABLED" \
        && iw dev "$HOTSPOT_AP_IFACE" info 2>/dev/null | grep -q "type AP"
}

write_configs() {
    mkdir -p "$RUN_DIR" "$DNSMASQ_DIR" "$(dirname "$HOSTAPD_CONF")"
    chmod 700 "$RUN_DIR"

    {
        echo "interface=$HOTSPOT_AP_IFACE"
        echo "driver=nl80211"
        echo "ctrl_interface=$RUN_DIR/hostapd"
        echo "ctrl_interface_group=0"
        echo "ssid=$HOTSPOT_SSID"
        echo "hw_mode=g"
        echo "channel=$HOTSPOT_CHANNEL"
        echo "country_code=$HOTSPOT_COUNTRY"
        echo "ieee80211d=1"
        echo "ieee80211n=1"
        echo "wmm_enabled=1"
        echo "auth_algs=1"
        if [ -n "$HOTSPOT_PASSPHRASE" ]; then
            echo "wpa=2"
            echo "wpa_key_mgmt=WPA-PSK"
            echo "wpa_passphrase=$HOTSPOT_PASSPHRASE"
            echo "rsn_pairwise=CCMP"
        fi
    } >"$HOSTAPD_CONF"
    chmod 600 "$HOSTAPD_CONF"

    {
        echo "interface=$HOTSPOT_AP_IFACE"
        echo "bind-interfaces"
        echo "no-dhcp-interface=lo"
        echo "no-dhcp-interface=usb0"
        echo "no-dhcp-interface=end0"
        echo "dhcp-range=$HOTSPOT_DHCP_START,$HOTSPOT_DHCP_END,255.255.255.0,12h"
        echo "dhcp-option=3,$HOTSPOT_ADDRESS"
        echo "dhcp-option=6,$HOTSPOT_ADDRESS"
        echo "dhcp-leasefile=$RUN_DIR/dnsmasq.leases"
        echo "server=$HOTSPOT_DNS_1"
        echo "server=$HOTSPOT_DNS_2"
        echo "domain-needed"
        echo "bogus-priv"
        echo "dhcp-authoritative"
        echo "log-dhcp"
    } >"$DNSMASQ_CONF"
    chmod 600 "$DNSMASQ_CONF"
}

ensure_interface() {
    if ip link show "$HOTSPOT_AP_IFACE" >/dev/null 2>&1; then
        ip link set "$HOTSPOT_AP_IFACE" down 2>/dev/null || true
        iw dev "$HOTSPOT_AP_IFACE" del 2>/dev/null || true
        # Give the driver a moment to release the old AP interface.
        sleep 1
    fi
    iw phy "$HOTSPOT_PHY" interface add "$HOTSPOT_AP_IFACE" type __ap
    ip link set "$HOTSPOT_AP_IFACE" up
    # The AIC8800 needs a short settle time before hostapd sets the channel.
    sleep 2
}

assign_address() {
    # hostapd resets the AP netdev when it enables AP mode, which drops any
    # IPv4 address assigned beforehand.  Assign it after ENABLED instead.
    ip addr flush dev "$HOTSPOT_AP_IFACE" 2>/dev/null || true
    ip addr add "$HOTSPOT_ADDRESS/$HOTSPOT_PREFIX" dev "$HOTSPOT_AP_IFACE"
    ip link set "$HOTSPOT_AP_IFACE" up
}

setup_nat() {
    sysctl -w net.ipv4.ip_forward=1 >/dev/null

    iptables -t nat -N OZ64_HOTSPOT 2>/dev/null || true
    iptables -t nat -F OZ64_HOTSPOT
    iptables -t nat -A OZ64_HOTSPOT -o "$HOTSPOT_UPLINK" -j MASQUERADE
    if ! iptables -t nat -C POSTROUTING -j OZ64_HOTSPOT 2>/dev/null; then
        iptables -t nat -A POSTROUTING -j OZ64_HOTSPOT
    fi

    iptables -N OZ64_HOTSPOT_FWD 2>/dev/null || true
    iptables -F OZ64_HOTSPOT_FWD
    iptables -A OZ64_HOTSPOT_FWD \
        -i "$HOTSPOT_AP_IFACE" -o "$HOTSPOT_UPLINK" -j ACCEPT
    iptables -A OZ64_HOTSPOT_FWD \
        -i "$HOTSPOT_UPLINK" -o "$HOTSPOT_AP_IFACE" \
        -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
    if ! iptables -C FORWARD -j OZ64_HOTSPOT_FWD 2>/dev/null; then
        iptables -A FORWARD -j OZ64_HOTSPOT_FWD
    fi
}

cleanup_nat() {
    iptables -t nat -D POSTROUTING -j OZ64_HOTSPOT 2>/dev/null || true
    iptables -t nat -F OZ64_HOTSPOT 2>/dev/null || true
    iptables -t nat -X OZ64_HOTSPOT 2>/dev/null || true
    iptables -D FORWARD -j OZ64_HOTSPOT_FWD 2>/dev/null || true
    iptables -F OZ64_HOTSPOT_FWD 2>/dev/null || true
    iptables -X OZ64_HOTSPOT_FWD 2>/dev/null || true
}

stop_dnsmasq() {
    if [ -f "$PID_FILE" ]; then
        kill "$(cat "$PID_FILE")" 2>/dev/null || true
        rm -f "$PID_FILE"
    fi
    # Also catch a stale instance from a manual test with a temporary config.
    pkill -f "dnsmasq.*oz64.*dnsmasq" 2>/dev/null || true
}

start_dnsmasq() {
    stop_dnsmasq
    dnsmasq --no-daemon \
        --conf-file="$DNSMASQ_CONF" \
        --conf-dir="$DNSMASQ_DIR" &
    echo $! >"$PID_FILE"
}

start() {
    wait_for_phy
    wait_for_sta

    # Remove stale instances left by a previous run or a manual test.
    pkill -x hostapd 2>/dev/null || true
    stop_dnsmasq
    sleep 1

    ensure_interface
    write_configs
    setup_nat

    log "starting '$HOTSPOT_SSID' on $HOTSPOT_ADDRESS/$HOTSPOT_PREFIX"
    hostapd "$HOSTAPD_CONF" &
    local hostapd_pid=$!

    # Wait until the kernel has accepted the AP channel before starting DHCP.
    # The AIC8800 sometimes needs several seconds for its country/channel update.
    local ready=0
    for _ in $(seq 1 60); do
        if ap_is_active; then
            ready=1
            break
        fi
        if ! kill -0 "$hostapd_pid" 2>/dev/null; then
            log "hostapd exited during startup"
            exit 1
        fi
        sleep 0.5
    done
    if [ "$ready" -ne 1 ]; then
        log "hostapd did not reach ENABLED within 30 seconds"
        kill "$hostapd_pid" 2>/dev/null || true
        wait 2>/dev/null || true
        exit 1
    fi

    assign_address
    start_dnsmasq
    local dnsmasq_pid
    dnsmasq_pid="$(cat "$PID_FILE")"

    # Supervise both processes from one systemd service.  If either dies, leave
    # with a failure so systemd restarts the whole hotspot.
    trap 'kill "$hostapd_pid" "$dnsmasq_pid" 2>/dev/null || true; wait 2>/dev/null || true; exit 0' TERM INT
    while kill -0 "$hostapd_pid" 2>/dev/null \
        && kill -0 "$dnsmasq_pid" 2>/dev/null; do
        if ! ap_is_active; then
            log "AP interface left AP mode; restarting the hotspot"
            break
        fi
        sleep 5
    done
    log "hostapd, dnsmasq, or the AP interface stopped; restarting"
    kill "$hostapd_pid" "$dnsmasq_pid" 2>/dev/null || true
    wait 2>/dev/null || true
    exit 1
}

stop() {
    stop_dnsmasq
    cleanup_nat
    ip link set "$HOTSPOT_AP_IFACE" down 2>/dev/null || true
    iw dev "$HOTSPOT_AP_IFACE" del 2>/dev/null || true
    log "hotspot stopped"
}

status() {
    ip -brief addr show "$HOTSPOT_AP_IFACE" 2>/dev/null || true
    iw dev "$HOTSPOT_AP_IFACE" info 2>/dev/null || true
    hostapd_cli -i "$HOTSPOT_AP_IFACE" status 2>/dev/null \
        | grep -E "state=|ssid\\[0\\]=|channel=|num_sta\\[0\\]=" || true
}

case "${1:-}" in
    start) start ;;
    stop) stop ;;
    status) status ;;
    *)
        echo "Usage: $0 {start|stop|status}" >&2
        exit 2
        ;;
esac
