# Recovery and troubleshooting

| Symptom | Check |
| --- | --- |
| Setup keeps reopening | Check Wi-Fi association, DHCP and the dashboard URL. A missing default route or URL takes the kiosk back to setup. |
| HTTPS dashboard fails to load | Check the panel clock and NTP reachability, then verify the dashboard certificate and hostname. |
| Home Assistant does not discover the panel | Check broker credentials, MQTT integration, discovery permissions and unique panel names. |
| Dashboard loads but touch is misaligned | Confirm the board revision and that the boot, resource and system images all came from the same 86P build. |
| Black screen after flashing | Check USB enumeration and Loader state. Recheck the board and image hashes before retrying. |
| Settings need to be reset | Preserve any needed credentials and data first. `--wipe-userdata` is destructive and intended only for the documented 86P layout. |

From the normal system, SSH over USB can be used to inspect service logs.

```bash
ssh root@172.16.42.2
journalctl -b -u nspanel-wlan0 -u nspanel-kiosk -u nspanel-mqttd
ip addr
```

## RAM recovery

The 86P build produces a separate recovery image that runs from RAM. It has a touchscreen Wi-Fi picker and SSH over USB networking. The touchscreen **RECOVERY** button in normal Linux requires the experimental BCB-aware U-Boot used on the development unit. The stock U-Boot does not honour that menu request. Use confirmed RockUSB Loader access as the backup and restore path for the preview.

Recovery uses a fixed SSH password and creates a fresh SSH host key on each boot. If the development recovery environment is already installed and bootable, keep it on isolated USB and leave Wi-Fi disconnected.

Never overwrite a mounted system partition from the running kiosk. If Loader is inaccessible, bootloader rescue is a separate, board-specific operation. The stock restore script assumes a functioning Loader. Preserve the panel's own backup and factory identity data when diagnosing a bootloader failure.

## Which screen or USB mode do you actually have?

```mermaid
flowchart TD
    Start["Check screen and USB enumeration"]
    Start --> Check["Run rkdeveloptool ld on the USB host"]
    Check -->|Loader| Loader["RockUSB Loader: confirm hardware and partition map"]
    Check -->|MaskRom| Rom["BootROM rescue: board-specific recovery path"]
    Check -->|No RockUSB device| Screen["Check the screen and normal Linux USB network"]
    Screen -->|Recovery UI| Recovery["Linux RAM recovery"]
    Screen -->|Dashboard or settings| Linux["Normal Linux"]
    Screen -->|Blank or stalled| Logs["Check power, board revision and USB data connection"]
```

A screen with kernel messages means the processor reached Linux. The [bench photo](GALLERY.md#86p-early-linux-boot) shows an early 86P with regulator and CPU-frequency errors. A black screen alone does not distinguish Loader, MaskRom and a stalled boot.

## Boot mode reference

| Mode | Who runs it | What you can confirm |
| --- | --- | --- |
| RockUSB Loader | Device bootloader | `rkdeveloptool ld` reports Loader. `rfi` and `ppt` can report flash and partitions. |
| MaskRom | Rockchip BootROM | Rescue path when the normal bootloader cannot run. A compatible temporary loader may be required for eMMC access. |
| Linux RAM recovery | Linux kernel and separate initramfs | The recovery UI appears and SSH is available over USB on the isolated link. |

On the development 86P, a U-Boot modification branched to code outside the area U-Boot relocated into RAM. The image passed integrity checks, yet the board stopped before Linux and the button path. Hardware entry into MaskRom allowed a compatible temporary loader to access eMMC. Restoring the verified first U-Boot copy from that device revived the panel. This is a fault history for that 86P, and the 120P uses the [documented Loader pads](HARDWARE-120P.md) for ordinary flashing.
