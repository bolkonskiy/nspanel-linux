# Architecture and code map

The normal 86P boot uses the stock Rockchip boot chain. U-Boot loads the Linux kernel and a small initramfs from `boot`, with the board device tree packaged in `resource`. The initramfs mounts the ext4 `system` partition read-only and switches into Buildroot. Systemd mounts the panel's writable `userdata` as `/data` and brings up Wi-Fi, SSH, the kiosk and the MQTT agent. Cage runs Cog/WPE WebKit, which opens a dashboard served by Home Assistant elsewhere on the network.

The first Linux boot formats `userdata` if it lacks the `nspanel-data` label. Wi-Fi settings, panel configuration, password state, host keys and the browser profile persist there. Keep `/data` private.

| Path | Role |
| --- | --- |
| [scripts/fetch_sources.sh](../scripts/fetch_sources.sh) | Upstream repositories and exact input revisions |
| [scripts/build_all.sh](../scripts/build_all.sh) | Builds the 86P kernel, kiosk filesystem and recovery |
| [kernel/86p](../kernel/86p) | Board device tree, kernel fragment, patches and reboot helper |
| [buildroot-external/configs](../buildroot-external/configs) | Buildroot targets for the 86P kiosk and recovery |
| [buildroot-external/overlay](../buildroot-external/overlay) | Normal Linux root filesystem additions |
| [buildroot-external/overlay-recovery](../buildroot-external/overlay-recovery) | Separate RAM-based recovery root |
| [tools](../tools) | Host-side backup, flash and stock OS restore |
| [120P hardware](HARDWARE-120P.md) | 120P board identification, Loader access and release status |

## Runtime entry points

- `nspanel-kiosk.service` starts the boot countdown, opens the touchscreen settings when needed and runs the browser.
- `nspanel-setup.py` edits panel settings. The source overlay's `etc/nspanel/panel.json` contains empty connection settings.
- `nspanel-mqttd.service` publishes device discovery and state and accepts commands. The [MQTT reference](MQTT.md) describes the interface.
- `nspanel-reboot.sh` uses the RTC and power-management path for a cold restart. Treat changes here as board-specific.
- The standalone recovery image runs its initramfs from RAM. It is separate from both RockUSB Loader and MaskRom. See [recovery](RECOVERY.md) for when each mode applies.
