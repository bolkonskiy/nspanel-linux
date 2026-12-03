#!/bin/sh
# Keep Wi-Fi (wlan0) up and reassociate if AP/mesh temporarily restarts
set -u

if ! ip link show wlan0 >/dev/null 2>&1; then
    modprobe 8723ds 2>/dev/null || true
    sleep 2
fi

rfkill unblock wifi 2>/dev/null || true
ip link set wlan0 up 2>/dev/null || true
iw dev wlan0 set power_save off 2>/dev/null || true

STATE=$(wpa_cli -i wlan0 status 2>/dev/null | sed -n 's/^wpa_state=//p')
if [ "$STATE" != "COMPLETED" ]; then
    wpa_cli -i wlan0 reconnect >/dev/null 2>&1 || systemctl restart nspanel-wlan0.service || true
fi
