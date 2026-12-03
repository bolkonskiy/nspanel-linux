#!/usr/bin/env python3
"""Flash built NSPanel Linux images (resource.img, boot.img, system.img) to an 86P in RockUSB Loader mode.

Safety guarantees:
- NEVER touches 00_gpt_and_loader (vendor_storage with licence & MACs) or trust.
- Writes strictly by GPT partition name via `rkdeveloptool wlx`, except the
  opt-in --uboot step which writes fixed LBAs of the uboot partition (all four
  1 MiB copies) and verifies each one by reading it back.
- Clears `misc` partition (4 MiB zeros) so no leftover Android recovery BCB command can redirect boot.
"""

import argparse
import hashlib
import pathlib
import subprocess
import tempfile

# Partition 20 on the 86P GPT. docs/HARDWARE_86P.md: LBA count 0x006F37DF.
USERDATA_SECTORS_86P = 0x6F37DF

# The uboot partition holds four 1 MiB U-Boot copies starting at LBA 0x4000.
# The miniloader boots the first copy with a valid LOADER header (crc32_rk +
# sha256). The RECOVERY button works only with the BCB-patched U-Boot
# (dumps/uboot/uboot-bcb.bin), so a master rollout flashes it to ALL copies:
# whichever copy the loader picks, behaviour is identical.
UBOOT_COPY_LBAS = (0x4000, 0x4800, 0x5000, 0x5800)
UBOOT_COPY_SECTORS = 2048  # 1 MiB


def sha256_file(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def flash_uboot(image: pathlib.Path) -> None:
    expected = sha256_file(image)
    if image.stat().st_size != UBOOT_COPY_SECTORS * 512:
        raise RuntimeError(f"{image} must be exactly 1 MiB (one U-Boot copy)")
    for lba in UBOOT_COPY_LBAS:
        print(f"[flash] wl 0x{lba:x} <- {image.name} (U-Boot copy)...", flush=True)
        subprocess.run(["rkdeveloptool", "wl", hex(lba), str(image)], check=True)
    with tempfile.TemporaryDirectory(prefix="nspanel-uboot-verify-") as td:
        for lba in UBOOT_COPY_LBAS:
            out = pathlib.Path(td) / f"copy-{lba:x}.bin"
            subprocess.run(
                ["rkdeveloptool", "rl", hex(lba), str(UBOOT_COPY_SECTORS), str(out)],
                check=True,
            )
            got = sha256_file(out)
            if got != expected:
                raise RuntimeError(f"U-Boot copy at 0x{lba:x} verify FAILED: {got}")
    print(f"[flash] U-Boot OK, all 4 copies sha256={expected}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--images-dir", required=True, type=pathlib.Path, help="Directory containing resource.img, boot.img, system.img")
    ap.add_argument("--kernel-only", action="store_true", help="Flash only resource.img + boot.img (skip system.img)")
    ap.add_argument("--uboot", type=pathlib.Path, help="Also flash this 1 MiB U-Boot image to all four copies of the uboot partition (needed for the RECOVERY button; default: skip, keep the running loader)")
    ap.add_argument("--wipe-userdata", action="store_true", help="Zero userdata so the next boot formats /data and opens the setup wizard")
    ap.add_argument("--no-reboot", action="store_true", help="Stay in Loader mode after flashing")
    args = ap.parse_args()

    idir = args.images_dir.expanduser().resolve()
    for req in ("resource.img", "boot.img") if args.kernel_only else ("resource.img", "boot.img", "system.img"):
        p = idir / req
        if not p.exists():
            raise FileNotFoundError(p)

    ld_out = subprocess.check_output(["rkdeveloptool", "ld"], text=True)
    if "Loader" not in ld_out:
        raise RuntimeError(f"Panel is not in RockUSB Loader mode: {ld_out.strip()}")

    if args.uboot:
        flash_uboot(args.uboot.expanduser().resolve())

    with tempfile.NamedTemporaryFile(suffix=".img") as zero_misc:
        zero_misc.write(b"\x00" * (4 * 1024 * 1024))
        zero_misc.flush()
        print("[flash] Clearing misc partition (4 MiB)...", flush=True)
        subprocess.run(["rkdeveloptool", "wlx", "misc", zero_misc.name], check=True)

    print("[flash] wlx resource <- resource.img...", flush=True)
    subprocess.run(["rkdeveloptool", "wlx", "resource", str(idir / "resource.img")], check=True)

    print("[flash] wlx boot <- boot.img...", flush=True)
    subprocess.run(["rkdeveloptool", "wlx", "boot", str(idir / "boot.img")], check=True)

    recovery = idir / "recovery.img"
    if recovery.exists():
        print("[flash] wlx recovery <- recovery.img (RAM flashing environment: Wi-Fi UI + SSH + dd)...", flush=True)
    else:
        recovery = idir / "boot.img"
        print("[flash] wlx recovery <- boot.img (no recovery.img found; prevents stock recovery from flashing 2.x stback)...", flush=True)
    subprocess.run(["rkdeveloptool", "wlx", "recovery", str(recovery)], check=True)

    if not args.kernel_only:
        print("[flash] wlx system <- system.img...", flush=True)
        subprocess.run(["rkdeveloptool", "wlx", "system", str(idir / "system.img")], check=True)

    if args.wipe_userdata:
        ppt = subprocess.check_output(["rkdeveloptool", "ppt"], text=True, errors="replace")
        if "userdata" not in ppt.lower():
            raise RuntimeError("GPT has no userdata partition; refusing to erase a guessed region")
        nbytes = USERDATA_SECTORS_86P * 512
        print(f"[flash] Zeroing userdata ({nbytes} bytes). vendor_storage is not touched.", flush=True)
        with tempfile.NamedTemporaryFile(prefix="nspanel-userdata-zero-", suffix=".img") as zero:
            subprocess.run(
                ["dd", "if=/dev/zero", f"of={zero.name}", "bs=512", f"count={USERDATA_SECTORS_86P}", "status=none"],
                check=True,
            )
            subprocess.run(["rkdeveloptool", "wlx", "userdata", zero.name], check=True)

    if not args.no_reboot:
        print("[reboot] rkdeveloptool rd", flush=True)
        subprocess.run(["rkdeveloptool", "rd"], check=True)


if __name__ == "__main__":
    main()
