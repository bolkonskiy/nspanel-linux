#!/bin/sh
# Launch Cage + WPEWebKit Cog with CPU/GPU performance mode and visible /dev/fb0 OSD status feedback
set -eu

CFG="/data/etc/panel.json"
[ -f "$CFG" ] || CFG="/etc/nspanel/panel.json"

URL=$(jq -r '.ha_url // empty' "$CFG" 2>/dev/null || true)
case "$URL" in ""|null) URL="" ;; esac

export XDG_RUNTIME_DIR="/run/kiosk"
export XDG_CACHE_HOME="/data/wpe-cache"
export XDG_DATA_HOME="/data/wpe"
export WLR_LIBINPUT_NO_DEVICES=1
export COG_PLATFORM_NAME=wl
export GIO_USE_TLS=openssl
export SSL_CERT_FILE="/etc/ssl/certs/ca-certificates.crt"
export WEBKIT_NICOSIA_PAINTING_THREADS=2
mkdir -p "$XDG_RUNTIME_DIR" "$XDG_CACHE_HOME" "$XDG_DATA_HOME"
chmod 700 "$XDG_RUNTIME_DIR"

# Keep CPU (1.51 GHz) & Mali-G31 GPU (480 MHz) in performance mode for snappy UI scrolling & taps
for g in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do
    [ -e "$g" ] && echo performance > "$g" || true
done
for d in /sys/class/devfreq/*/governor; do
    [ -e "$d" ] && echo performance > "$d" || true
done

# Ensure backlight is unblanked on kiosk start
for bl in /sys/class/backlight/*; do
    [ -e "$bl/bl_power" ] && echo 0 > "$bl/bl_power" || true
done

has_default_route() {
    ip route show default 2>/dev/null | grep -q "default"
}

wait_for_wlan() {
    # Wait until wlan0 exists and wpa_supplicant answers — before any setup UI / scan.
    max="$1"
    i=0
    /bin/systemctl start nspanel-wlan0.service 2>/dev/null || true
    while [ "$i" -lt "$max" ]; do
        if ip link show wlan0 >/dev/null 2>&1 \
            && wpa_cli -i wlan0 ping >/dev/null 2>&1; then
            return 0
        fi
        i=$((i + 1))
        PCT=$((5 + (i * 15) / max))
        /usr/bin/python3 /usr/local/bin/nspanel-osd.py "STARTING WIFI" "INIT WLAN ($i S)" --progress "$PCT" --accent blue || true
        sleep 1
    done
    ip link show wlan0 >/dev/null 2>&1
}

wait_for_net() {
    max="$1"
    label="${2:-WAITING FOR NETWORK}"
    i=0
    while [ "$i" -lt "$max" ]; do
        if has_default_route; then
            return 0
        fi
        i=$((i + 1))
        PCT=$((20 + (i * 50) / max))
        /usr/bin/python3 /usr/local/bin/nspanel-osd.py "CONNECTING WIFI" "$label ($i S)" --progress "$PCT" --accent blue || true
        sleep 1
    done
    has_default_route
}

reread_url() {
    CFG="/data/etc/panel.json"
    [ -f "$CFG" ] || CFG="/etc/nspanel/panel.json"
    URL=$(jq -r '.ha_url // empty' "$CFG" 2>/dev/null || true)
    case "$URL" in ""|null) URL="" ;; esac
}

open_settings() {
    reason="$1"
    /usr/bin/python3 /usr/local/bin/nspanel-osd.py "$reason" "OPENING SETTINGS..." --progress 55 --accent amber || true
    /usr/bin/python3 /usr/local/bin/nspanel-setup.py --ui || true
    reread_url
}

time_synced() {
    # systemd advances clock to *build* time before NTP — epoch alone is not enough.
    timedatectl show -p NTPSynchronized --value 2>/dev/null | grep -qx yes
}

clock_ok() {
    # 2026-01-01 00:00 UTC. Image build clock is Jun 2025 and fails current TLS certs.
    # RK809 RTC keeps a real time across DEV_OFF, so a later clock can open HTTPS now.
    now=$(date +%s 2>/dev/null || echo 0)
    [ "$now" -ge 1767225600 ]
}

ha_token_cached() {
    # LocalStorage already has hassTokens — a second cogctl open just reloads the dashboard.
    grep -a -q hassTokens /data/wpe/wpe/storage/*/*/LocalStorage/localstorage.sqlite3 2>/dev/null
}

wait_for_time() {
    # Avoid Cog TLS "activation time in the future" (RTC empty → Jun 2025 build time).
    max="$1"
    i=0
    /bin/systemctl start systemd-timesyncd.service 2>/dev/null || true
    while [ "$i" -lt "$max" ]; do
        if time_synced; then
            return 0
        fi
        i=$((i + 1))
        PCT=$((70 + (i * 15) / max))
        /usr/bin/python3 /usr/local/bin/nspanel-osd.py "SYNCING TIME" "WAITING FOR NTP ($i S)" --progress "$PCT" --accent blue || true
        sleep 1
    done
    time_synced
}

# 1) Wi-Fi stack first — settings/scan need wpa_supplicant
wait_for_wlan 20 || true

# 2) Manual gate only (never auto-wizard here)
/usr/bin/python3 /usr/local/bin/nspanel-setup.py --gate 5 || true
reread_url

# 3) Auto settings only when there is no default route.
#    A saved /data network still connects; setup_done=false alone does not open the wizard.
if ! wait_for_net 30 "WAITING FOR NETWORK"; then
    open_settings "NO NETWORK"
    wait_for_net 20 "CHECKING WIFI AGAIN" || true
fi

# 4) NTP only when the clock is still the Jun 2025 build time.
#    A live RK809 RTC is already past cert notBefore; timesyncd finishes in the background.
if has_default_route && ! clock_ok; then
    wait_for_time 15 || true
fi

if [ -z "$URL" ]; then
    open_settings "NO DASHBOARD"
fi
if [ -z "$URL" ]; then
    /usr/bin/python3 /usr/local/bin/nspanel-osd.py "NO HA URL" "SET THE DASHBOARD IN SETTINGS" --progress 50 --accent amber || true
    exit 1
fi

/usr/bin/python3 /usr/local/bin/nspanel-osd.py "STARTING BROWSER" "OPENING HOME ASSISTANT..." --progress 85 --accent green || true

# Headless HA login only when LocalStorage has no token yet.
(
    if ha_token_cached; then
        exit 0
    fi
    i=0
    while [ "$i" -lt 40 ]; do
        if cogctl -y ping >/dev/null 2>&1; then
            break
        fi
        i=$((i + 1))
        sleep 0.25
    done
    HA_USER=$(jq -r '.ha_username // empty' "$CFG" 2>/dev/null || true)
    HA_PASS=$(jq -r '.ha_password // empty' "$CFG" 2>/dev/null || true)
    HA_URL=$(jq -r '.ha_url // empty' "$CFG" 2>/dev/null || true)
    if [ -n "$HA_USER" ] && [ -n "$HA_PASS" ] && [ -n "$HA_URL" ]; then
        /usr/local/bin/nspanel-ha-login --username "$HA_USER" --password "$HA_PASS" --url "$HA_URL" >/dev/null 2>&1 || true
    fi
) &

exec cage -d -s -- cog \
    --platform=wl \
    --enable-page-cache=1 \
    --enable-smooth-scrolling=1 \
    --enable-2d-canvas-acceleration=1 \
    --enable-webgl=1 \
    --web-mem-limit=512 \
    --webprocess-failure=restart \
    "$URL"
