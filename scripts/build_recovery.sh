#!/usr/bin/env bash
# Step 3: Build recovery.img for p7 — RAM flashing environment with the on-screen
# Wi-Fi picker, USB gadget network, SSH (root/toor) and dd access to every partition.
# Depends on artifacts from build_kernel.sh (Image, resource.img, kmod-staging).
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
KSRC="${KSRC:-/work/src/rk-kernel-5.10}"
BR_SRC="${BR_SRC:-/work/src/buildroot}"
OUT_DIR="${OUT_DIR:-/work/out/86p}"
BR_OUT="${OUT_DIR}/recovery-build"

# The recovery partition is 64 MiB; the image must fit with margin.
RECOVERY_PARTITION_BYTES=$((64 * 1024 * 1024))

export NSPANEL_SECRETS_DIR="${NSPANEL_SECRETS_DIR:-/work/secrets}"
export NSPANEL_KMOD_STAGING="${OUT_DIR}/kmod-staging"
export FORCE_UNSAFE_CONFIGURE=1

for req in "$OUT_DIR/Image" "$OUT_DIR/resource.img"; do
    if [ ! -f "$req" ]; then
        echo "[recovery] ERROR: $req missing — run scripts/build_kernel.sh first" >&2
        exit 1
    fi
done
if ! find "$NSPANEL_KMOD_STAGING" -name '8723ds.ko' | grep -q 8723ds; then
    echo "[recovery] ERROR: 8723ds.ko missing in $NSPANEL_KMOD_STAGING — run build_kernel.sh first" >&2
    exit 1
fi

mkdir -p "$OUT_DIR" "$BR_OUT"

echo "[recovery] Configuring Buildroot (nspanel_86p_recovery_defconfig)..."
make -C "$BR_SRC" O="$BR_OUT" BR2_EXTERNAL="$REPO_DIR/buildroot-external" nspanel_86p_recovery_defconfig

echo "[recovery] Building recovery rootfs (cpio.gz)..."
make -C "$BR_SRC" O="$BR_OUT" BR2_EXTERNAL="$REPO_DIR/buildroot-external"

CPIO="$BR_OUT/images/rootfs.cpio.gz"
ls -lh "$CPIO"

echo "[recovery] Packing recovery.img (stock PX30 Android boot offsets, no root=)..."
python3 "$KSRC/scripts/mkbootimg" \
    --kernel "$OUT_DIR/Image" \
    --ramdisk "$CPIO" \
    --second "$OUT_DIR/resource.img" \
    --base 0x0 \
    --kernel_offset 0x10008000 \
    --ramdisk_offset 0x12000000 \
    --second_offset 0x10f00000 \
    --pagesize 2048 \
    --cmdline "earlycon=uart8250,mmio32,0xff160000 console=ttyFIQ0 loglevel=4 vt.global_cursor_default=0 net.ifnames=0 nspanel_via=p7-recovery" \
    -o "$OUT_DIR/recovery.img"

size=$(stat -c %s "$OUT_DIR/recovery.img")
if [ "$size" -gt "$RECOVERY_PARTITION_BYTES" ]; then
    echo "[recovery] ERROR: recovery.img is $size bytes, partition holds $RECOVERY_PARTITION_BYTES" >&2
    exit 1
fi

echo "[recovery] recovery.img: $size of $RECOVERY_PARTITION_BYTES bytes ($(( size * 100 / RECOVERY_PARTITION_BYTES ))% of p7)"
ls -lh "$OUT_DIR/recovery.img"
if [ -f "$OUT_DIR/SHA256SUMS.txt" ]; then
    grep -v 'recovery.img' "$OUT_DIR/SHA256SUMS.txt" > "$OUT_DIR/SHA256SUMS.tmp" || true
    mv "$OUT_DIR/SHA256SUMS.tmp" "$OUT_DIR/SHA256SUMS.txt"
fi
(cd "$OUT_DIR" && sha256sum recovery.img >> SHA256SUMS.txt)
echo "[recovery] SUCCESS."
