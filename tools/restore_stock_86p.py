#!/usr/bin/env python3
"""Safe stock firmware restore for Sonoff NSPanel Pro 86P from verified local backup.

Restores OS/data partitions by partition name (rkdeveloptool wlx) without touching
00_gpt_and_loader (vendor_storage with factory licence/MACs), uboot, or trust.
"""

import argparse
import hashlib
import pathlib
import subprocess

RESTORE_MAP = [
    ("misc",     "03_misc.img"),
    ("resource", "04_resource.img"),
    ("kernel",   "05_kernel.img"),
    ("boot",     "06_boot.img"),
    ("recovery", "07_recovery.img"),
    ("cache",    "10_cache.img"),
    ("system",   "11_system.img"),
    ("metadata", "12_metadata.img"),
    ("vendor",   "13_vendor.img"),
    ("oem",      "14_oem.img"),
    ("stback",   "19_stback.img"),
    ("userdata", "20_userdata.img"),
]


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        while chunk := fp.read(4 * 1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--backup-dir", required=True, type=pathlib.Path)
    ap.add_argument("--skip-userdata", action="store_true", help="Do not overwrite userdata")
    ap.add_argument("--dry-run", action="store_true", help="Verify checksums only, do not flash")
    args = ap.parse_args()

    bdir = args.backup_dir.expanduser().resolve()
    pdir = bdir / "partitions"
    sums_file = bdir / "SHA256SUMS.txt"
    expected_sums = {}
    for line in sums_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        expected_sums[parts[1]] = parts[0]

    plan = [(p, f) for (p, f) in RESTORE_MAP if not (args.skip_userdata and p == "userdata")]

    print("Verifying backup SHA256 checksums before touching flash...")
    for part_name, fname in plan:
        fpath = pdir / fname
        if not fpath.exists():
            raise FileNotFoundError(fpath)
        exp = expected_sums.get(fname)
        if exp is None:
            raise RuntimeError(f"No SHA256 checksum for {fname} in {sums_file}")
        actual = sha256_file(fpath)
        if actual != exp:
            raise RuntimeError(f"SHA256 mismatch on {fname}: {actual} != {exp}")
        print(f"  [OK] {fname} -> partition '{part_name}' ({fpath.stat().st_size // (1024*1024)} MiB)")

    if args.dry_run:
        print("Dry-run verified successfully. Nothing written.")
        return

    ld_out = subprocess.check_output(["rkdeveloptool", "ld"], text=True)
    if "Loader" not in ld_out:
        raise RuntimeError(f"Panel is not in RockUSB Loader mode: {ld_out.strip()}")

    for part_name, fname in plan:
        fpath = pdir / fname
        print(f"[flash] wlx {part_name} <- {fname}...", flush=True)
        subprocess.run(["rkdeveloptool", "wlx", part_name, str(fpath)], check=True)

    print("[reboot] rkdeveloptool rd")
    subprocess.run(["rkdeveloptool", "rd"], check=True)


if __name__ == "__main__":
    main()
