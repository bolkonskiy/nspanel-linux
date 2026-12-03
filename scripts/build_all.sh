#!/usr/bin/env bash
# Full end-to-end build for Sonoff NSPanel Pro 86P (Kernel 5.10 + Buildroot Wayland Kiosk)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
"$SCRIPT_DIR/fetch_sources.sh"
"$SCRIPT_DIR/build_kernel.sh"
"$SCRIPT_DIR/build_rootfs.sh"
"$SCRIPT_DIR/build_recovery.sh"
