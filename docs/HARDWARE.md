# Hardware and compatibility

| | NSPanel Pro 86P | NSPanel Pro 120 / 120P |
| --- | --- | --- |
| Observed model | `SN-RKPX30-NSP-01` | `SN-RK3326S-NSPP-01` |
| Observed PCB | `ST-PX30-T6E-V1.0` | Check against the board in hand |
| SoC | Rockchip PX30 | Rockchip RK3326-S |
| Display | 480 × 480 MIPI DSI | 750 × 1334 MIPI DSI |
| Wi-Fi | RTL8723DS | AIC8800 |
| Touch | Hynitron CST226 family | Stock device tree includes Goodix GT1x and Chipsemi CHSC5xxx candidates. Active controller needs confirmation. |
| Linux firmware | Tested on the development board | Linux running on the maintainer’s panel |

Both observed units reported RockUSB `2207:330d`. USB VID/PID therefore cannot distinguish the two panels. Check the physical model and PCB markings. A matching partition table alone does not establish hardware compatibility.

## 86P storage layout

These are the relevant entries from the tested 86P. Sector size is 512 bytes and the eMMC reports 15,269,888 sectors. Verify against `rkdeveloptool ppt` and `rkdeveloptool rfi` before using the tools.

| Name | GPT index | First LBA | Size | Purpose |
| --- | --- | --- | --- | --- |
| GPT, boot area and vendor storage | — | `0x0` | 8 MiB | Includes factory identity and licensing data |
| `uboot` | 1 | `0x4000` | 4 MiB | Bootloader copies |
| `trust` | 2 | `0x6000` | 4 MiB | Trusted firmware |
| `misc` | 3 | `0x8000` | 4 MiB | Boot control |
| `resource` | 4 | `0xa000` | 16 MiB | Rockchip resource image with DTB |
| `boot` | 6 | `0x22000` | 32 MiB | Kernel and initramfs |
| `recovery` | 7 | `0x32000` | 64 MiB | Recovery environment |
| `system` | 11 | `0x14c000` | 1,536 MiB | Read-only ext4 Linux root |
| `userdata` | 20 | `0x79c800` | 3,558.98 MiB | Writable `/data`, formatted by Linux on first boot |

The [86P Linux device tree](../kernel/86p/dts/sonoff-nspanel-pro-86p.dts) describes the display, touch, sensors and audio wiring. See the [120P porting notes](HARDWARE-120P.md) for the factory device tree findings, backup observations and work remaining.
