#!/bin/sh
# Ensure SSH host keys exist even on a read-only rootfs (/run/nspanel-ssh backed by /data/ssh when available)
set -eu

RUN_DIR="/run/nspanel-ssh"
DATA_DIR="/data/ssh"
mkdir -p "$RUN_DIR"
chmod 755 "$RUN_DIR"

if mountpoint -q /data 2>/dev/null; then
    mkdir -p "$DATA_DIR"
    if [ ! -f "$DATA_DIR/ssh_host_ed25519_key" ]; then
        ssh-keygen -q -t ed25519 -N "" -f "$DATA_DIR/ssh_host_ed25519_key"
    fi
    cp -f "$DATA_DIR/ssh_host_ed25519_key" "$RUN_DIR/ssh_host_ed25519_key"
    cp -f "$DATA_DIR/ssh_host_ed25519_key.pub" "$RUN_DIR/ssh_host_ed25519_key.pub"
elif [ ! -f "$RUN_DIR/ssh_host_ed25519_key" ]; then
    ssh-keygen -q -t ed25519 -N "" -f "$RUN_DIR/ssh_host_ed25519_key"
fi

chmod 600 "$RUN_DIR/ssh_host_ed25519_key"
chmod 644 "$RUN_DIR/ssh_host_ed25519_key.pub"
