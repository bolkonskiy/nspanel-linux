# First developer preview

nspanel-linux boots a read-only Buildroot system on the tested SONOFF NSPanel Pro 86P revision, with a Wayland Home Assistant kiosk, touchscreen setup, SSH over USB and Home Assistant MQTT discovery for the panel's hardware.

The initial source preview targets `SN-RKPX30-NSP-01` / `ST-PX30-T6E-V1.0`. The 120P has a different display, Wi-Fi hardware and touch configuration. The maintainer also has a working Linux installation on the 120P. Its hardware and the files needed to package it are documented in the [120P notes](HARDWARE-120P.md).

- Build dependencies are pinned and the build emits checksums for the kernel, resources, system and RAM recovery images.
- The [install guide](INSTALL.md) covers a private per-device backup before flashing and a stock OS restore.
- First boot formats stock `userdata`. Keep confirmed RockUSB Loader access before installing.
- Menu-triggered recovery depends on the experimental U-Boot used on the development unit.
- The firmware is intended for a trusted network. Read the [setup guide](SETUP.md) before enabling MQTT or using recovery.

SONOFF's Zigbee gateway, Matter bridge and eWeLink integration are unavailable under this firmware.
