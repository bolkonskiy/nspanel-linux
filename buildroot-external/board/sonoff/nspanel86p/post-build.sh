#!/usr/bin/env bash
# Buildroot post-build script for Sonoff NSPanel Pro 86P
set -euo pipefail

TARGET_DIR="$1"
SECRETS_DIR="${NSPANEL_SECRETS_DIR:-/work/secrets}"
KMOD_STAGING="${NSPANEL_KMOD_STAGING:-/work/out/86p/kmod-staging}"

echo "[post-build] Setting permissions on helper scripts..."
chmod 755 \
    "$TARGET_DIR/usr/local/sbin/nspanel-mount-data.sh" \
    "$TARGET_DIR/usr/local/sbin/nspanel-sshd-prep.sh" \
    "$TARGET_DIR/usr/local/sbin/nspanel-usb-gadget.sh" \
    "$TARGET_DIR/usr/local/sbin/nspanel-wifi-watchdog.sh" \
    "$TARGET_DIR/usr/local/sbin/nspanel-wifi-conf.sh" \
    "$TARGET_DIR/usr/local/sbin/nspanel-reboot.sh" \
    "$TARGET_DIR/usr/local/sbin/nspanel-bootloader.sh" \
    "$TARGET_DIR/usr/local/sbin/nspanel-root-passwd.sh" \
    "$TARGET_DIR/usr/local/bin/nspanel-kiosk.sh" \
    "$TARGET_DIR/usr/local/bin/nspanel-ha-login" \
    "$TARGET_DIR/usr/local/bin/nspanel-osd.py" \
    "$TARGET_DIR/usr/local/bin/nspanel-setup.py" \
    "$TARGET_DIR/usr/local/bin/nspanel-mqttd.py"

# Ensure shared Python package is importable
mkdir -p "$TARGET_DIR/usr/local/lib/nspanel"
touch "$TARGET_DIR/usr/local/lib/nspanel/__init__.py"

# Rootfs is read-only. A stale .pyc from an older overlay copy keeps old
# constants (dashboard URL, MQTT host) even after the .py is replaced.
find "$TARGET_DIR/usr/local" -depth -type d -name '__pycache__' -exec rm -rf {} +
find "$TARGET_DIR/usr/local" -name '*.pyc' -delete

mkdir -p "$TARGET_DIR/data"

# Install kernel modules (8723ds.ko etc.) built by scripts/build_kernel.sh
if [ -d "$KMOD_STAGING/lib/modules" ]; then
    echo "[post-build] Copying kernel modules into target /lib/modules..."
    mkdir -p "$TARGET_DIR/lib/modules"
    rsync -a --delete "$KMOD_STAGING/lib/modules/" "$TARGET_DIR/lib/modules/"
fi

# Install the PDM driver built with the same kernel as this image.
pdm_ko="$(find "$KMOD_STAGING" -name 'snd-soc-rockchip-pdm.ko' -print -quit)"
if [ -z "$pdm_ko" ]; then
    echo "[post-build] ERROR: snd-soc-rockchip-pdm.ko is missing from $KMOD_STAGING" >&2
    exit 1
fi
install -D -m 644 "$pdm_ko" "$TARGET_DIR/usr/lib/snd-soc-rockchip-pdm.ko"

# Do not copy $SECRETS_DIR/wpa_supplicant-wlan0.conf. A flashable image has no
# home SSID or passphrase. The wizard stores those under /data.
if [ ! -f "$TARGET_DIR/etc/wpa_supplicant/wpa_supplicant-wlan0.conf" ]; then
    echo "[post-build] ERROR: overlay wpa_supplicant-wlan0.conf is missing" >&2
    exit 1
fi
chmod 600 "$TARGET_DIR/etc/wpa_supplicant/wpa_supplicant-wlan0.conf"
if grep -q '^[[:space:]]*ssid=' "$TARGET_DIR/etc/wpa_supplicant/wpa_supplicant-wlan0.conf"; then
    echo "[post-build] ERROR: system image wpa config must not contain a network" >&2
    exit 1
fi

# Inject SSH authorized_keys for root
mkdir -p "$TARGET_DIR/root/.ssh"
chmod 700 "$TARGET_DIR/root/.ssh"
if [ -f "$SECRETS_DIR/authorized_keys" ]; then
    echo "[post-build] Installing /root/.ssh/authorized_keys..."
    cp "$SECRETS_DIR/authorized_keys" "$TARGET_DIR/root/.ssh/authorized_keys"
    chmod 600 "$TARGET_DIR/root/.ssh/authorized_keys"
fi

# Point /etc/resolv.conf to systemd-resolved runtime stub (safe on read-only /)
ln -sf ../run/systemd/resolve/stub-resolv.conf "$TARGET_DIR/etc/resolv.conf"

# Create /init -> /sbin/init symlink so kernel boots identically whether U-Boot passes init=/init or default
ln -sf /sbin/init "$TARGET_DIR/init"

# Enable systemd services cleanly via symlinks
WANTS_MULTI="$TARGET_DIR/etc/systemd/system/multi-user.target.wants"
WANTS_SYSINIT="$TARGET_DIR/etc/systemd/system/sysinit.target.wants"
WANTS_REBOOT="$TARGET_DIR/etc/systemd/system/reboot.target.wants"
WANTS_POWEROFF="$TARGET_DIR/etc/systemd/system/poweroff.target.wants"
WANTS_LOCALFS="$TARGET_DIR/etc/systemd/system/local-fs.target.wants"
WANTS_TIMERS="$TARGET_DIR/etc/systemd/system/timers.target.wants"
WANTS_GETTY="$TARGET_DIR/etc/systemd/system/getty.target.wants"
mkdir -p "$WANTS_MULTI" "$WANTS_SYSINIT" "$WANTS_REBOOT" "$WANTS_POWEROFF" "$WANTS_LOCALFS" "$WANTS_TIMERS" "$WANTS_GETTY"

ln -sf ../nspanel-bootsplash.service "$WANTS_SYSINIT/nspanel-bootsplash.service"
ln -sf ../nspanel-amp-off.service "$WANTS_SYSINIT/nspanel-amp-off.service"
ln -sf ../nspanel-shutdown-splash.service "$WANTS_REBOOT/nspanel-shutdown-splash.service"
ln -sf ../nspanel-shutdown-splash.service "$WANTS_POWEROFF/nspanel-shutdown-splash.service"
ln -sf ../nspanel-data.service "$WANTS_LOCALFS/nspanel-data.service"
ln -sf ../nspanel-usb-gadget.service "$WANTS_MULTI/nspanel-usb-gadget.service"
ln -sf ../nspanel-wlan0.service "$WANTS_MULTI/nspanel-wlan0.service"
ln -sf ../nspanel-kiosk.service "$WANTS_MULTI/nspanel-kiosk.service"
ln -sf ../nspanel-mqttd.service "$WANTS_MULTI/nspanel-mqttd.service"
ln -sf ../nspanel-pdm.service "$WANTS_MULTI/nspanel-pdm.service"
ln -sf ../nspanel-root-passwd.service "$WANTS_MULTI/nspanel-root-passwd.service"
ln -sf ../nspanel-wifi-watchdog.timer "$WANTS_TIMERS/nspanel-wifi-watchdog.timer"
ln -sf /usr/lib/systemd/system/systemd-networkd.service "$WANTS_MULTI/systemd-networkd.service"
ln -sf /usr/lib/systemd/system/systemd-resolved.service "$WANTS_MULTI/systemd-resolved.service"
ln -sf /usr/lib/systemd/system/systemd-timesyncd.service "$WANTS_MULTI/systemd-timesyncd.service"
ln -sf /usr/lib/systemd/system/sshd.service "$WANTS_MULTI/sshd.service"
ln -sf /usr/lib/systemd/system/serial-getty@.service "$WANTS_GETTY/serial-getty@ttyGS0.service"
ln -sf /usr/lib/systemd/system/serial-getty@.service "$WANTS_GETTY/serial-getty@ttyFIQ0.service"

# Mask sshd-keygen and unconfigured dbus wpa_supplicant/dhcpcd so nspanel-wlan0 + systemd-networkd own wlan0/usb0 cleanly
ln -sf /dev/null "$TARGET_DIR/etc/systemd/system/sshd-keygen.service"
ln -sf /dev/null "$TARGET_DIR/etc/systemd/system/wpa_supplicant.service"
ln -sf /dev/null "$TARGET_DIR/etc/systemd/system/dhcpcd.service"

echo "[post-build] Completed successfully."
