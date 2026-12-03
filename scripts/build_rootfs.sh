#!/usr/bin/env bash
# Step 2: Build Buildroot arm64 Wayland Kiosk + Wi-Fi + SSH + MQTT rootfs (rootfs.ext4 -> 'system' partition)
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
BR_SRC="${BR_SRC:-/work/src/buildroot}"
OUT_DIR="${OUT_DIR:-/work/out/86p}"
BR_OUT="${OUT_DIR}/buildroot"

mkdir -p "$OUT_DIR" "$BR_OUT"

export NSPANEL_SECRETS_DIR="${NSPANEL_SECRETS_DIR:-/work/secrets}"
export NSPANEL_KMOD_STAGING="${OUT_DIR}/kmod-staging"
export FORCE_UNSAFE_CONFIGURE=1

echo "[rootfs] Configuring Buildroot (nspanel_86p_defconfig)..."
make -C "$BR_SRC" O="$BR_OUT" BR2_EXTERNAL="$REPO_DIR/buildroot-external" nspanel_86p_defconfig

echo "[rootfs] Starting Buildroot build..."
make -C "$BR_SRC" O="$BR_OUT" BR2_EXTERNAL="$REPO_DIR/buildroot-external" cairo
make -C "$BR_SRC" O="$BR_OUT" BR2_EXTERNAL="$REPO_DIR/buildroot-external"

cp "$BR_OUT/images/rootfs.ext4" "$OUT_DIR/system.img"
(cd "$OUT_DIR" && sha256sum boot.img resource.img system.img > SHA256SUMS.txt)
ls -lh "$OUT_DIR/boot.img" "$OUT_DIR/resource.img" "$OUT_DIR/system.img"
cat "$OUT_DIR/SHA256SUMS.txt"
echo "[rootfs] SUCCESS."
