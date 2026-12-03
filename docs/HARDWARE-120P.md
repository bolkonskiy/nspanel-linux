# NSPanel Pro 120P

The inspected unit was a SONOFF NSPanel Pro 120, model `SN-RK3326S-NSPP-01`, running stock Android 8.1 firmware 4.10.0. The November hardware session confirmed RockUSB Loader access, captured and verified the full eMMC backup, extracted the factory device tree, and confirmed that the unit still booted stock Android. The maintainer has since flashed and brought up Linux on the 120P. The [build guide](BUILD.md) currently covers the 86P. The 120P release needs the source revision, build configuration, images and installation steps used on the working panel.

| Component | Observed on the 120P |
| --- | --- |
| SoC | Rockchip RK3326-S, listed as `rockchip,px30` in the factory device tree |
| PMIC | RK809 at I²C address `0x20` |
| Display | 750 × 1334 portrait MIPI DSI, four lanes, 67.04 MHz pixel clock |
| Horizontal timing | Front porch 20, back porch 40, sync 20 |
| Vertical timing | Front porch 12, back porch 8, sync 2 |
| Wi-Fi | AIC8800. The 86P uses RTL8723DS. |
| Touch | Factory device tree lists Goodix GT1x at `0x14` and Chipsemi CHSC5xxx at `0x2e` on I²C controller `ff190000`. The active controller still needs confirmation. |
| eMMC | Samsung, 15,269,888 sectors of 512 bytes |
| RockUSB VID/PID | `2207:330d`, shared with the 86P |

## Enter RockUSB Loader on 120P V1.2

The tested PCB is marked `NSPANEL PRO 120-V1.2`. Next to USB is a group of six pads. The relevant row is labelled `GND RST UBOOT`.

![Close-up of the six pads on the NSPanel Pro 120 V1.2 board, with GND, RST and UBOOT labelled above the top row](images/120p-loader-pads.png)

With the front unit disconnected from the mains base and powered by USB:

1. Momentarily bridge `GND` and `RST` and release.
2. Immediately bridge `GND` and `UBOOT` for roughly two to three seconds, then release.
3. On the host, run `rkdeveloptool ld` and confirm there is one device reporting `Loader`. Use `rfi` and `ppt` to identify storage and the partition table before any write.

The working Loader sequence uses those two bridges. The `D0` pad is outside this sequence. The USB ID is shared with the 86P, so verify the board markings in addition to USB output.

## Backup findings

On the inspected unit the GPT partition names, start sectors and sizes matched the [86P layout](HARDWARE.md). The factory Loader returned repeated `0xCC` bytes past the 32 MiB read boundary in the initial backup attempt. The development session subsequently obtained a complete dump and checked partition lengths and filesystem signatures. The original factory backup stays private because it holds device identity and licensing data.

## Files for the public 120P release

- Source revision and board configuration for the flashed build.
- The image set with SHA-256 checksums.
- The 120P-specific installation and stock restore procedure.
- Hardware checks from the running panel, including touch, Wi-Fi, dashboard and reboot.

The 86P images and flashing guide are for the square 86P. A shared Rockchip SoC family and matching GPT layout do not make those images compatible with the 120P.
