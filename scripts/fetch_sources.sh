#!/usr/bin/env bash
# Clone the upstream trees a rebuild needs, at the commits this image was built from.
# Our DTS, kernel patches and Buildroot overlay stay in this repo. These checkouts do not.
set -euo pipefail

SRC_ROOT="${SRC_ROOT:-/work/src}"
KERNEL_URL="https://github.com/rockchip-linux/kernel.git"
KERNEL_REV="95a3ad83f7f90e0e672b9c99b0858b4964318667"
KERNEL_BRANCH="develop-5.10"
BUILDROOT_URL="https://github.com/buildroot/buildroot.git"
BUILDROOT_REV="7ce1b3ce0234fee7825373784d55b8abe247a550"
BUILDROOT_BRANCH="2025.02.x"
RTL_URL="https://github.com/benetti-engineering/rtl8723ds.git"
RTL_REV="52e593e8c889b68ba58bd51cbdbcad7fe71362e4"

mkdir -p "$SRC_ROOT"

ensure() {
    local url="$1" dest="$2" rev="$3" branch="$4"
    if [ ! -d "$dest/.git" ]; then
        echo "[sources] cloning $url -> $dest"
        if [ -n "$branch" ]; then
            git clone --branch "$branch" "$url" "$dest"
        else
            git clone "$url" "$dest"
        fi
    fi
    local cur
    cur="$(git -C "$dest" rev-parse HEAD)"
    if [ "$cur" = "$rev" ]; then
        echo "[sources] $dest already at $rev"
        return 0
    fi
    if [ -n "$(git -C "$dest" status --porcelain)" ]; then
        echo "[sources] $dest is $cur and has local changes. Need $rev. Not moving it." >&2
        exit 1
    fi
    echo "[sources] checking out $rev in $dest"
    if ! git -C "$dest" cat-file -e "$rev^{commit}" 2>/dev/null; then
        git -C "$dest" fetch origin
    fi
    git -C "$dest" checkout "$rev"
}

ensure "$KERNEL_URL" "$SRC_ROOT/rk-kernel-5.10" "$KERNEL_REV" "$KERNEL_BRANCH"
ensure "$BUILDROOT_URL" "$SRC_ROOT/buildroot" "$BUILDROOT_REV" "$BUILDROOT_BRANCH"
ensure "$RTL_URL" "$SRC_ROOT/rtl8723ds" "$RTL_REV" ""
echo "[sources] ready."
