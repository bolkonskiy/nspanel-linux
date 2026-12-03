#!/usr/bin/env python3
"""Full sector-exact eMMC backup for Sonoff NSPanel Pro 86P via rkdeveloptool."""

import argparse
import hashlib
import pathlib
import struct
import subprocess
import time

TOTAL_SECTORS_86P = 15269888


def run_rl(start: int, count: int, out: pathlib.Path) -> None:
    subprocess.run(
        ["rkdeveloptool", "rl", hex(start), hex(count), str(out)],
        check=True,
        stdout=subprocess.DEVNULL,
    )


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        while chunk := fp.read(4 * 1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-dir", required=True, type=pathlib.Path, help="Target backup directory (outside git!)")
    ap.add_argument("--skip-userdata", action="store_true", help="Skip 3.5 GiB userdata partition")
    args = ap.parse_args()

    out_dir: pathlib.Path = args.out_dir.expanduser().resolve()
    pdir = out_dir / "partitions"
    pdir.mkdir(parents=True, exist_ok=True)
    out_dir.chmod(0o700)

    (out_dir / "ppt.txt").write_text(subprocess.check_output(["rkdeveloptool", "ppt"], text=True))
    (out_dir / "rfi.txt").write_text(subprocess.check_output(["rkdeveloptool", "rfi"], text=True))

    hdr_img = pdir / "00_gpt_and_loader.img"
    print("[dump] 00_gpt_and_loader.img (0x00000000, 0x4000 sectors = 8 MiB)...")
    run_rl(0x00000000, 0x00004000, hdr_img)

    raw = hdr_img.read_bytes()
    sig, _, _, _, _, _, _, _, last_usable = struct.unpack_from("<8sIIIIQQQQ", raw, 512)
    if sig != b"EFI PART":
        raise RuntimeError(f"Unexpected GPT signature: {sig!r}")
    part_entry_lba, num_entries, entry_size = struct.unpack_from("<QII", raw, 512 + 72)

    entries = []
    for i in range(num_entries):
        off = part_entry_lba * 512 + i * entry_size
        if raw[off : off + 16] == b"\x00" * 16:
            continue
        first_lba, last_lba, _ = struct.unpack_from("<QQQ", raw, off + 32)
        name = raw[off + 56 : off + 128].decode("utf-16le").rstrip("\x00")
        entries.append((i + 1, name, first_lba, last_lba - first_lba + 1))

    for idx, name, start, count in entries:
        if args.skip_userdata and name == "userdata":
            print(f"[skip] {idx:02d}_{name}.img (--skip-userdata)")
            continue
        fname = pdir / f"{idx:02d}_{name}.img"
        expected = count * 512
        if fname.exists() and fname.stat().st_size == expected:
            print(f"[have] {fname.name} ({expected / (1024 * 1024):.2f} MiB)")
            continue
        t0 = time.time()
        print(f"[dump] {fname.name}: start=0x{start:08X} count=0x{count:08X} ({expected / (1024 * 1024):.2f} MiB)...", flush=True)
        run_rl(start, count, fname)
        assert fname.stat().st_size == expected
        print(f"       done in {time.time() - t0:.1f}s", flush=True)

    tail_start = last_usable + 1
    tail_count = TOTAL_SECTORS_86P - tail_start
    run_rl(tail_start, tail_count, pdir / "21_gpt_backup_tail.img")

    sums = []
    for f in sorted(pdir.glob("*.img")):
        sums.append(f"{sha256_file(f)}  {f.name}  # {f.stat().st_size} bytes")
    (out_dir / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n")
    print(f"Backup complete and verified: {out_dir}")


if __name__ == "__main__":
    main()
