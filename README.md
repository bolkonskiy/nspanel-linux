# nspanel-linux

[Быстрый старт на русском](docs/QUICKSTART-RU.md)

Buildroot Linux firmware for the **SONOFF NSPanel Pro 86P**. It boots directly into a Home Assistant dashboard using Cage and Cog (WPE WebKit). The panel runs the browser and MQTT agent. Home Assistant and the MQTT broker run separately.

**Developer preview.** Installing firmware replaces stock Android and can make the panel unbootable. The first Linux boot reformats stock `userdata`. Back up your own panel and confirm you can reach RockUSB Loader before writing anything.

| Model | Status |
| --- | --- |
| NSPanel Pro 86P, `SN-RKPX30-NSP-01`, board `ST-PX30-T6E-V1.0` | Linux kiosk tested on the development unit. Check your revision against the [hardware notes](docs/HARDWARE.md). |
| NSPanel Pro 120 / 120P, `SN-RK3326S-NSPP-01` | Linux firmware running on the maintainer’s panel. [120P hardware and release files](docs/HARDWARE-120P.md). |
| Other NSPanel variants | Unsupported. |

## On the panel

| NSPanel Pro 86P | NSPanel Pro 120P |
| --- | --- |
| <img src="docs/images/86p-dashboard.jpg" width="300" alt="Square 86P showing a Home Assistant dashboard"> | <img src="docs/images/120p-dashboard.jpg" width="300" alt="Portrait 120P on the wall showing a Home Assistant dashboard"> |

Both panels shown are running Linux. See the [photo walkthrough](docs/GALLERY.md) for touchscreen setup and the 120P Loader pads.

## What runs on the 86P

- Buildroot, Rockchip Linux 5.10 and a read-only system filesystem. Panel settings and browser data live on a separate writable partition.
- Touchscreen setup for Wi-Fi, dashboard URL, panel name, MQTT and the root password. SSH is available over USB networking.
- Home Assistant MQTT discovery for the display backlight, ambient light, proximity, kiosk controls and audio. The microphone feature records to a WAV file on demand.
- A separate RAM-based recovery image. Entering it from the touchscreen needs a modified U-Boot that was used on the development unit.

SONOFF's Zigbee gateway, Matter bridge and eWeLink integration are unavailable under this firmware.

## Documentation

1. [Hardware and compatibility](docs/HARDWARE.md)
2. [Build the 86P images](docs/BUILD.md)
3. [Back up, install and return to stock](docs/INSTALL.md)
4. [Configure Home Assistant and MQTT](docs/SETUP.md)
5. [Recovery and troubleshooting](docs/RECOVERY.md)
6. [MQTT reference](docs/MQTT.md) and [architecture and code map](docs/ARCHITECTURE.md)
7. [Development and release checks](docs/DEVELOPMENT.md)

This preview is distributed as a source tree. Build inputs are listed in [the build guide](docs/BUILD.md). The working 120P build, images and installation procedure must be imported separately.


## License

The project's original source code is licensed under [GPL-2.0-only](LICENSE), except where a file declares a different license. Upstream components retain their own licenses. For firmware images, see the redistribution checks in [DEVELOPMENT](docs/DEVELOPMENT.md).

## Support the project

If the firmware saved you some time and you'd like to say thanks, you can chip in for another panel to test.

**USDT on TRON (TRC-20):** `TDJXjmNjUz1tEWW2MPwveRgcDTTiKpJRMC`

<img src="docs/images/support-usdt-tron.png" width="160" alt="QR code for the TRON receiving address listed above">

Select **USDT** and **TRON (TRC-20)** in your wallet before sending. [Support details](SUPPORT.md).
