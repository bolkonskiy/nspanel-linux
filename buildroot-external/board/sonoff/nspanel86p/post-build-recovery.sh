#!/usr/bin/env bash
# Buildroot post-build for the NSPanel Pro 86P RECOVERY initramfs (p7).
set -euo pipefail

TARGET_DIR="$1"
SECRETS_DIR="${NSPANEL_SECRETS_DIR:-/work/secrets}"
KMOD_STAGING="${NSPANEL_KMOD_STAGING:-/work/out/86p/kmod-staging}"
SHARED="$(cd "$(dirname "$0")/../../../overlay" && pwd)"

echo "[post-build-recovery] Permissions on init and helper scripts..."
chmod 755 \
    "$TARGET_DIR/init" \
    "$TARGET_DIR/usr/local/bin/nspanel-recovery.py" \
    "$TARGET_DIR/usr/share/udhcpc/default.script"

echo "[post-build-recovery] Copying shared tools from the main overlay (single source of truth)..."
mkdir -p "$TARGET_DIR/usr/local/lib/nspanel" "$TARGET_DIR/usr/local/bin" "$TARGET_DIR/usr/local/sbin"
cp "$SHARED/usr/local/lib/nspanel/nspanel_fb.py" "$TARGET_DIR/usr/local/lib/nspanel/nspanel_fb.py"
touch "$TARGET_DIR/usr/local/lib/nspanel/__init__.py"
cp "$SHARED/usr/local/bin/nspanel-osd.py" "$TARGET_DIR/usr/local/bin/nspanel-osd.py"
cp "$SHARED/usr/local/sbin/nspanel-reboot.sh" "$TARGET_DIR/usr/local/sbin/nspanel-reboot.sh"
cp "$SHARED/usr/local/sbin/nspanel-usb-gadget.sh" "$TARGET_DIR/usr/local/sbin/nspanel-usb-gadget.sh"
chmod 755 \
    "$TARGET_DIR/usr/local/bin/nspanel-osd.py" \
    "$TARGET_DIR/usr/local/sbin/nspanel-reboot.sh" \
    "$TARGET_DIR/usr/local/sbin/nspanel-usb-gadget.sh"

# Stale bytecode must not survive into a RAM rootfs
find "$TARGET_DIR/usr/local" -depth -type d -name '__pycache__' -exec rm -rf {} +
find "$TARGET_DIR/usr/local" -name '*.pyc' -delete

echo "[post-build-recovery] Installing the Wi-Fi module only (deps are built into the kernel)..."
wifi_ko="$(find "$KMOD_STAGING" -name '8723ds.ko' -print -quit 2>/dev/null || true)"
if [ -z "$wifi_ko" ]; then
    echo "[post-build-recovery] ERROR: 8723ds.ko missing in $KMOD_STAGING (run build_kernel.sh first)" >&2
    exit 1
fi
mkdir -p "$TARGET_DIR/lib/modules"
cp "$wifi_ko" "$TARGET_DIR/lib/modules/8723ds.ko"

# SSH: fixed root/toor (from the defconfig) + optional key from the build host
mkdir -p "$TARGET_DIR/root/.ssh"
chmod 700 "$TARGET_DIR/root/.ssh"
if [ -f "$SECRETS_DIR/authorized_keys" ]; then
    echo "[post-build-recovery] Installing /root/.ssh/authorized_keys..."
    cp "$SECRETS_DIR/authorized_keys" "$TARGET_DIR/root/.ssh/authorized_keys"
    chmod 600 "$TARGET_DIR/root/.ssh/authorized_keys"
fi

# udhcpc writes nameservers here; /run is a tmpfs mounted by /init
mkdir -p "$TARGET_DIR/etc"
: > "$TARGET_DIR/etc/resolv.conf"

echo "[post-build-recovery] Completed successfully."
