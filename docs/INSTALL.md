# Back up, install and return to stock

The steps below are for the tested **86P** revision. A wrong target or interrupted write can leave the panel unable to boot. Use USB data on a bench with the mains base disconnected and keep power stable. Plan for the first Linux boot to erase stock Android user data.

## 1. Confirm Loader access

Use Python 3 and the Rockchip [rkdeveloptool](https://github.com/rockchip-linux/rkdeveloptool) with `ld`, `rfi`, `ppt`, `rl`, `wlx` and `rd` support. The development unit was backed up with version 1.32. Connect just one panel.

```bash
rkdeveloptool ld
rkdeveloptool rfi
rkdeveloptool ppt
```

Proceed only with one device in **Loader** mode and the [expected 86P hardware and storage layout](HARDWARE.md). The screen can be black in Loader. Holding the internal BOOT button while connecting USB worked in an early stock test, but behaviour depends on bootloader state. If you cannot reliably re-enter Loader and confirm the partition map, stop before flashing.

## 2. Capture and verify your own stock backup

Use a fresh private directory and allow at least 8 GB of free space. Existing partition files of the expected size can be reused by the backup script, so a fresh folder prevents mixing data from different sessions.

```bash
BACKUP="$HOME/nspanel-backups/86p-factory"
python3 tools/backup_86p.py --out-dir "$BACKUP"
python3 tools/restore_stock_86p.py --backup-dir "$BACKUP" --dry-run
```

Check the output for the full set of 22 images and retain `ppt.txt`, `rfi.txt` and the checksum manifest. The restore dry run verifies the files that the stock restore tool will write. Keep a second private copy of the complete backup. Factory data can include device IDs, MAC addresses, licensing material and your Android data. Keep each backup paired with its own device.

## 3. Verify and install the Linux build

Build the [86P images](BUILD.md). Verify checksums on the machine that will flash them. Use a matching set from one build.

```bash
(cd "$OUT_DIR" && sha256sum -c SHA256SUMS.txt)
python3 tools/flash_linux_86p.py --images-dir "$OUT_DIR"
```

On macOS use `shasum -a 256 -c SHA256SUMS.txt` instead. The standard flash clears `misc` and writes `resource`, `boot`, `recovery` and `system`. If `recovery.img` is absent, the tool uses `boot.img` for the recovery partition. This documented install expects all four files.

Keep the factory U-Boot and trust partitions for the preview. Avoid `--uboot`, full-device erase and any writes over the factory boot area. Linux formats `userdata` when the `nspanel-data` label is absent. On an already configured Linux panel, a normal flash preserves `/data`. After boot, use the [touchscreen setup](SETUP.md).

## 4. Restore the stock OS

Re-enter Loader with the same panel and original stock backup, then run the checksum check and restore.

```bash
python3 tools/restore_stock_86p.py --backup-dir "$BACKUP" --dry-run
python3 tools/restore_stock_86p.py --backup-dir "$BACKUP"
```

This restores the stock OS and data partitions used by the preview install. Loader, GPT, U-Boot, trust and vendor identity data are outside the restore tool's scope. See [recovery](RECOVERY.md) if the bootloader itself is damaged or Loader is inaccessible.
