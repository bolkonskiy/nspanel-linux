#!/bin/sh
# Resolve wpa_supplicant config: prefer persistent /data override from on-screen setup.
set -eu

DATA_CONF="/data/etc/wpa_supplicant-wlan0.conf"
SYS_CONF="/etc/wpa_supplicant/wpa_supplicant-wlan0.conf"

if [ -f "$DATA_CONF" ]; then
    printf '%s\n' "$DATA_CONF"
else
    printf '%s\n' "$SYS_CONF"
fi
