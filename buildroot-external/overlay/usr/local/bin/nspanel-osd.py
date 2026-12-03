#!/usr/bin/env python3
"""Lightweight 480x480 /dev/fb0 status splash for NSPanel Pro Linux.

Never touches /dev/fb0 while Cog/Cage owns DRM Master unless kiosk is stopped.
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, "/usr/local/lib")
from nspanel.nspanel_fb import (  # noqa: E402
    COLORS,
    blit,
    draw_text_centered,
    ensure_backlight_on,
    fill_rect,
    get_geometry,
    get_ip_summary,
    new_frame,
)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("title", help="Primary status title (ASCII)")
    ap.add_argument("subtitle", nargs="?", default="", help="Secondary detail line (ASCII)")
    ap.add_argument("--progress", type=int, default=-1, help="Optional progress bar 0..100")
    ap.add_argument("--accent", choices=("blue", "amber", "green", "red"), default="blue")
    args = ap.parse_args()

    if not os.path.exists("/dev/fb0"):
        return

    ensure_backlight_on()
    buf, w, h, stride = new_frame()
    accent = COLORS[args.accent]
    card, border, white, muted = COLORS["card"], COLORS["border"], COLORS["white"], COLORS["muted"]

    cx, cy, cw, ch_box = 36, 120, w - 72, h - 240
    fill_rect(buf, stride, w, h, cx - 2, cy - 2, cw + 4, ch_box + 4, border)
    fill_rect(buf, stride, w, h, cx, cy, cw, ch_box, card)
    fill_rect(buf, stride, w, h, cx, cy, cw, 6, accent)

    draw_text_centered(buf, stride, w, h, cy + 34, "NSPANEL PRO LINUX", 2, accent)
    draw_text_centered(buf, stride, w, h, cy + 84, args.title[:22].upper(), 3, white)
    if args.subtitle:
        draw_text_centered(buf, stride, w, h, cy + 132, args.subtitle[:30].upper(), 2, muted)

    if 0 <= args.progress <= 100:
        bx, by, bw, bh = cx + 40, cy + 168, cw - 80, 10
        fill_rect(buf, stride, w, h, bx, by, bw, bh, border)
        pw = max(6, (bw * args.progress) // 100)
        fill_rect(buf, stride, w, h, bx, by, pw, bh, accent)

    draw_text_centered(buf, stride, w, h, cy + ch_box - 30, get_ip_summary(), 2, muted)

    try:
        blit(buf)
    except OSError as e:
        sys.stderr.write(f"nspanel-osd: {e}\n")


if __name__ == "__main__":
    main()
