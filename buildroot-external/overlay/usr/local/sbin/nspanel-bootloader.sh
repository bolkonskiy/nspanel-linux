#!/bin/sh
# Reboot the panel into the recovery partition (p7): our flashing environment
# with USB network, SSH and dd access to every eMMC partition.
#
# Trigger: "boot-recovery" in the misc BCB at offset 0 (and only there).
# Stock U-Boot never acts on it, but our patched U-Boot (dumps/uboot/
# uboot-bcb.bin, written to all four copies of p1) reads sector 0 of misc
# on every cold start and sets reboot_mode=recovery when the marker is
# present. Recovery's /init zeroes the BCB, so this is a one-shot:
# the boot after recovery lands in the normal system again.
#
# RockUSB paths are dead on this hardware: warm reboot hangs the PX30,
# the PMU boot-mode register dies on the RTC power cut, and U-Boot rockusb
# never enumerates USB (tried direct, preboot, manual clocks, 2026-11-16).
# The vendor_storage id15 counter is unreliable by design (kernel writes
# rotate through 4 slots, U-Boot reads one fixed slot). BCB is the trigger.
set -eu
python3 - << 'PY'
import os
pad = b"boot-recovery".ljust(32, b"\x00")
fd = os.open("/dev/mmcblk0p3", os.O_RDWR | os.O_SYNC)
try:
    os.lseek(fd, 0, os.SEEK_SET)
    n = os.write(fd, pad)
    if n != 32:
        raise SystemExit("short write: %s" % n)
    os.fsync(fd)
finally:
    os.close(fd)
PY
sync
exec /usr/local/sbin/nspanel-reboot.sh
