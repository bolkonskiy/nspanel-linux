#!/bin/sh
# Mount persistent /data on partition 20 (userdata = /dev/mmcblk0p20).
# On very first Linux boot (when /dev/mmcblk0p20 still carries stock Android userdata without label 'nspanel-data'),
# format it cleanly as ext4 labeled 'nspanel-data'.
set -eu

DEV="/dev/mmcblk0p20"
MNT="/data"

mkdir -p "$MNT" 2>/dev/null || true
if [ ! -b "$DEV" ]; then
    echo "nspanel-data: $DEV not present, using tmpfs fallback"
    mount -t tmpfs -o size=128M tmpfs "$MNT"
    exit 0
fi

LABEL=$(blkid -s LABEL -o value "$DEV" 2>/dev/null || true)
if [ "$LABEL" != "nspanel-data" ]; then
    echo "nspanel-data: initializing $DEV as ext4 (LABEL=nspanel-data)..."
    mkfs.ext4 -F -L nspanel-data -m 1 "$DEV"
fi

fsck.ext4 -p "$DEV" || true
mount -t ext4 -o noatime,commit=30 "$DEV" "$MNT"
mkdir -p "$MNT/ssh" "$MNT/wpe" "$MNT/etc"
if [ ! -f "$MNT/etc/panel.json" ] && [ -f /etc/nspanel/panel.json ]; then
    cp /etc/nspanel/panel.json "$MNT/etc/panel.json"
fi

# Apply persistent hostname from on-screen setup (MQTT device name slug)
if [ -f "$MNT/etc/hostname" ]; then
    HN=$(tr -d '\n\r' < "$MNT/etc/hostname" | tr -cd 'A-Za-z0-9.-' | cut -c1-63)
    if [ -n "$HN" ]; then
        hostname "$HN" 2>/dev/null || true
    fi
fi
