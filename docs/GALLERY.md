# Photo walkthrough

## Both panels running Home Assistant dashboards

| Square 86P | Portrait 120P |
| --- | --- |
| <img src="images/86p-dashboard.jpg" width="300" alt="86P with clock and lighting controls"> | <img src="images/120p-dashboard.jpg" width="300" alt="120P wall-mounted with a weather forecast"> |

These photos show the working panels.

## 86P touchscreen setup

![86P on the bench with PANEL NAME, WI-FI, HA URL and MQTT in the SETTINGS menu](images/86p-settings.jpg)

This development screen shows the main setup steps. Button placement can differ between builds. See [setup](SETUP.md) for the current workflow.

## 86P early Linux boot

![86P showing CPU-frequency and voltage regulator errors in the kernel console](images/86p-kernel-log.jpg)

An early port reached the kernel console but had trouble setting a CPU frequency and voltage. These messages are useful when distinguishing kernel bring-up issues from a bootloader that never reaches Linux. See [recovery and troubleshooting](RECOVERY.md).

## 120P Loader pads

![The six 120P service pads with GND, RST and UBOOT in the top row](images/120p-loader-pads.png)

The pad labels are from the `NSPANEL PRO 120-V1.2` board. The verified sequence uses `GND + RST` followed immediately by `GND + UBOOT`. See [the full 120P notes](HARDWARE-120P.md) for USB setup and checks.
