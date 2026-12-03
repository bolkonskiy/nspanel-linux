#!/usr/bin/env python3
"""NSPanel Pro 86P RECOVERY UI on /dev/fb0 (480x480) + raw touch.

Flow: splash -> Wi-Fi picker (SCAN, SKIP = USB only) -> password (OSK)
-> connecting -> SSH endpoints screen (root/toor, REBOOT to normal boot).

Networking is driven straight through wpa_cli + udhcpc: no systemd here.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time

sys.path.insert(0, "/usr/local/lib")
from nspanel.nspanel_fb import (  # noqa: E402
    COLORS,
    Hit,
    TouchReader,
    blit,
    draw_text,
    draw_text_centered,
    ensure_backlight_on,
    fill_rect,
    get_wifi_status,
    hit_test,
    new_frame,
    text_width,
)

WLAN = "wlan0"
USB_IP = "172.16.42.2"
CONNECT_TIMEOUT_S = 25.0

ALPHA_ROWS = [
    list("QWERTYUIOP"),
    list("ASDFGHJKL"),
    list("ZXCVBNM"),
]
NUM_ROWS = [
    list("1234567890"),
    list("-/:;()$&@\""),
    list(".,?!'#+*"),
]


def run(args: list[str], timeout: float = 15.0) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except Exception:
        return None


def iface_ip(dev: str) -> str:
    r = run(["ip", "-4", "-o", "addr", "show", "dev", dev])
    if r and r.stdout:
        for part in r.stdout.split():
            if "/" in part and part[0].isdigit():
                return part.split("/")[0]
    return ""


def wpa(*args: str) -> str:
    r = run(["/usr/sbin/wpa_cli", "-i", WLAN, *args])
    return (r.stdout or "") if r else ""


def escape_wpa(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def wifi_scan() -> list[tuple[str, int]]:
    """[(ssid, signal)] strongest first, unique SSIDs. Empty on any failure."""
    if not os.path.isdir(f"/sys/class/net/{WLAN}"):
        return []
    wpa("scan")
    time.sleep(2.0)
    seen: dict[str, int] = {}
    for line in wpa("scan_results").splitlines():
        parts = line.split("\t")
        if len(parts) < 5 or parts[0] == "bssid":
            continue
        try:
            signal = int(parts[2])
        except ValueError:
            continue
        ssid = parts[4].strip()
        if not ssid or ssid.startswith("\\x00"):
            continue
        if ssid not in seen or signal > seen[ssid]:
            seen[ssid] = signal
    return sorted(seen.items(), key=lambda kv: kv[1], reverse=True)


def wifi_connect(ssid: str, psk: str | None) -> bool:
    """Hand the network to wpa_supplicant and ask udhcpc for a lease."""
    wpa("remove_network", "all")
    nid = wpa("add_network").strip()
    if not nid.isdigit():
        return False
    if "OK" not in wpa("set_network", nid, "ssid", f'"{escape_wpa(ssid)}"'):
        return False
    if psk:
        if "OK" not in wpa("set_network", nid, "psk", f'"{escape_wpa(psk)}"'):
            return False
    else:
        if "OK" not in wpa("set_network", nid, "key_mgmt", "NONE"):
            return False
    wpa("enable_network", nid)
    wpa("select_network", nid)
    # Kill a previous client, then ask again: -n quit if no lease, -q quit after lease
    run(["killall", "udhcpc"], timeout=2)
    subprocess.Popen(
        ["udhcpc", "-i", WLAN, "-n", "-q", "-t", "6", "-T", "3"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return True


class RecoveryApp:
    def __init__(self) -> None:
        ensure_backlight_on()
        self.touch = TouchReader()
        self.screen = "splash"
        self.status = ""
        self.splash_until = time.monotonic() + 1.5
        self.wifi_list: list[tuple[str, int]] = []
        self.wifi_page = 0
        self.selected_ssid = ""
        self.psk = ""
        self.reveal = False
        self.shift = False
        self.osk_mode = "alpha"
        self.connect_since = 0.0
        self.hits: list[Hit] = []
        self.dirty = True
        self.rebooting = False
        self._status_tick = 0.0
        self.flash: tuple[str, str] | None = None  # (action, payload) of the key being pressed

    # ---------- drawing helpers (same visual language as nspanel-setup) ----------

    def header(self, buf, w, h, stride, title: str) -> None:
        fill_rect(buf, stride, w, h, 0, 0, w, 48, COLORS["card"])
        fill_rect(buf, stride, w, h, 0, 0, w, 4, COLORS["amber"])
        draw_text_centered(buf, stride, w, h, 16, title.upper()[:28], 2, COLORS["white"])

    def footer(self, buf, w, h, stride) -> None:
        fill_rect(buf, stride, w, h, 0, h - 28, w, 28, COLORS["card"])
        draw_text_centered(buf, stride, w, h, h - 20, self.status.upper()[:42], 1, COLORS["muted"])

    def button(self, buf, w, h, stride, hits, x, y, bw, bh, label, action, payload="", accent=False, danger=False, scale=None) -> None:
        hits.append(Hit(x, y, bw, bh, action, payload))
        if self.flash == (action, payload):
            bg = COLORS["green"]
        else:
            bg = COLORS["amber"] if accent else (COLORS["red"] if danger else COLORS["key"])
        fill_rect(buf, stride, w, h, x, y, bw, bh, bg)
        fill_rect(buf, stride, w, h, x, y, bw, 3, COLORS["border"])
        if scale is None:
            scale = 2 if len(label) <= 14 else 1
        tw = text_width(label.upper(), scale)
        tx = x + max(4, (bw - tw) // 2)
        ty = y + max(6, (bh - 7 * scale) // 2)
        draw_text(buf, stride, w, h, tx, ty, label.upper(), scale, COLORS["white"])

    def draw_osk(self, buf, w, h, stride, hits, y0=208) -> None:
        rows = ALPHA_ROWS if self.osk_mode == "alpha" else NUM_ROWS
        key_h, gap = 40, 4
        for ri, row in enumerate(rows):
            n = len(row)
            key_w = (w - 16 - gap * (n - 1)) // n
            x, y = 8, y0 + ri * (key_h + gap)
            for ch in row:
                label = ch
                if self.osk_mode == "alpha" and not self.shift:
                    label = ch.lower()
                hits.append(Hit(x, y, key_w, key_h, "key", label))
                bg = COLORS["green"] if self.flash == ("key", label) else COLORS["key"]
                fill_rect(buf, stride, w, h, x, y, key_w, key_h, bg)
                tw = text_width(label, 2)
                draw_text(buf, stride, w, h, x + max(2, (key_w - tw) // 2), y + 12, label, 2, COLORS["white"])
                x += key_w + gap
        y = y0 + 3 * (key_h + gap)
        controls = [
            (8, 52, "123" if self.osk_mode == "alpha" else "ABC", "osk_mode"),
            (64, 52, "SHFT", "shift"),
            (120, 168, "SPACE", "space"),
            (292, 88, "BKSP", "bksp"),
            (388, 84, "OK", "enter"),
        ]
        for x, bw, label, action in controls:
            hits.append(Hit(x, y, bw, key_h, action, ""))
            if self.flash == (action, ""):
                bg = COLORS["green"]
            elif action == "enter":
                bg = COLORS["amber"]
            elif action == "shift" and self.shift:
                bg = COLORS["blue"]
            else:
                bg = COLORS["key_hi"]
            fill_rect(buf, stride, w, h, x, y, bw, key_h, bg)
            tw = text_width(label, 2)
            draw_text(buf, stride, w, h, x + max(2, (bw - tw) // 2), y + 12, label, 2, COLORS["white"])

    # ---------- screens ----------

    def render(self) -> None:
        buf, w, h, stride = new_frame()
        hits: list[Hit] = []

        if self.screen == "splash":
            cx, cy, cw, ch = 36, 100, w - 72, 280
            fill_rect(buf, stride, w, h, cx - 2, cy - 2, cw + 4, ch + 4, COLORS["border"])
            fill_rect(buf, stride, w, h, cx, cy, cw, ch, COLORS["card"])
            fill_rect(buf, stride, w, h, cx, cy, cw, 6, COLORS["amber"])
            draw_text_centered(buf, stride, w, h, cy + 36, "NSPANEL PRO LINUX", 2, COLORS["blue"])
            draw_text_centered(buf, stride, w, h, cy + 92, "RECOVERY", 4, COLORS["white"])
            draw_text_centered(buf, stride, w, h, cy + 150, "FLASH MODE", 2, COLORS["amber"])
            draw_text_centered(buf, stride, w, h, cy + 196, "ROOT / TOOR", 2, COLORS["muted"])
            draw_text_centered(buf, stride, w, h, cy + 226, "USB 172.16.42.2", 2, COLORS["muted"])

        elif self.screen == "wifi":
            self.header(buf, w, h, stride, "RECOVERY: WI-FI")
            fill_rect(buf, stride, w, h, 8, 52, 464, 40, COLORS["key"])
            st = get_wifi_status()
            line = f"{st.get('ssid') or 'NO LINK'}  {st.get('ip') or st.get('state') or ''}"
            draw_text(buf, stride, w, h, 16, 68, line.upper()[:40], 1, COLORS["white"])
            self.button(buf, w, h, stride, hits, 8, 100, 148, 36, "SCAN", "wifi_scan", accent=True)
            self.button(buf, w, h, stride, hits, 164, 100, 148, 36, "SKIP (USB)", "skip_usb")
            self.button(buf, w, h, stride, hits, 320, 100, 152, 36, "REBOOT", "reboot", danger=True)
            self.button(buf, w, h, stride, hits, 8, 144, 100, 32, "PREV", "wifi_prev")
            self.button(buf, w, h, stride, hits, 372, 144, 100, 32, "NEXT", "wifi_next")
            per_page = 5
            page = self.wifi_list[self.wifi_page * per_page : self.wifi_page * per_page + per_page]
            if not page:
                draw_text_centered(buf, stride, w, h, 300, "TAP SCAN", 2, COLORS["muted"])
            for i, (ssid, sig) in enumerate(page):
                y = 184 + i * 50
                mark = "*" if ssid == st.get("ssid") else " "
                self.button(buf, w, h, stride, hits, 16, y, 448, 44, f"{mark}{ssid[:17]} ({sig})", "wifi_pick", ssid, scale=2)
            self.footer(buf, w, h, stride)

        elif self.screen == "psk":
            self.header(buf, w, h, stride, "WI-FI PASSWORD")
            draw_text_centered(buf, stride, w, h, 56, self.selected_ssid[:28].upper(), 2, COLORS["amber"])
            # password field
            fill_rect(buf, stride, w, h, 16, 86, 448, 46, COLORS["key_hi"])
            fill_rect(buf, stride, w, h, 16, 86, 448, 2, COLORS["blue"])
            draw_text(buf, stride, w, h, 22, 92, "PASSWORD", 1, COLORS["muted"])
            shown = self.psk if self.reveal else "*" * len(self.psk)
            draw_text(buf, stride, w, h, 22, 108, (shown + "_")[-44:], 1, COLORS["white"])
            self.button(buf, w, h, stride, hits, 16, 142, 104, 40, "BACK", "goto", "wifi")
            self.button(buf, w, h, stride, hits, 128, 142, 104, 40, "HIDE" if self.reveal else "SHOW", "reveal")
            self.button(buf, w, h, stride, hits, 240, 142, 104, 40, "OPEN NET", "wifi_open")
            self.button(buf, w, h, stride, hits, 352, 142, 112, 40, "CONNECT", "wifi_connect", accent=True)
            self.draw_osk(buf, w, h, stride, hits, y0=196)
            self.footer(buf, w, h, stride)

        elif self.screen == "connecting":
            self.header(buf, w, h, stride, "CONNECTING")
            dots = "." * (1 + int(time.monotonic() * 2) % 3)
            draw_text_centered(buf, stride, w, h, 200, self.selected_ssid[:24].upper(), 2, COLORS["amber"])
            draw_text_centered(buf, stride, w, h, 250, f"WAITING FOR DHCP{dots}", 2, COLORS["white"])
            left = max(0, int(CONNECT_TIMEOUT_S - (time.monotonic() - self.connect_since)))
            draw_text_centered(buf, stride, w, h, 290, f"{left}S", 2, COLORS["muted"])
            self.button(buf, w, h, stride, hits, 140, 340, 200, 44, "CANCEL", "goto", "wifi")

        elif self.screen == "status":
            self.header(buf, w, h, stride, "RECOVERY READY")
            cx, cy, cw, ch = 16, 56, w - 32, 240
            fill_rect(buf, stride, w, h, cx - 2, cy - 2, cw + 4, ch + 4, COLORS["border"])
            fill_rect(buf, stride, w, h, cx, cy, cw, ch, COLORS["card"])
            fill_rect(buf, stride, w, h, cx, cy, cw, 4, COLORS["green"])
            wlan_ip = iface_ip(WLAN)
            usb_ip = iface_ip("usb0")
            st = get_wifi_status()
            lines = [
                ("SSH READY", COLORS["green"], 2),
                ("", COLORS["muted"], 1),
                (f"USER root   PASS toor", COLORS["white"], 2),
                ("", COLORS["muted"], 1),
            ]
            if wlan_ip:
                lines.append((f"WIFI {st.get('ssid', '')[:14]}", COLORS["muted"], 1))
                lines.append((f"  ssh root@{wlan_ip}", COLORS["white"], 2))
            else:
                lines.append(("WIFI OFF / SKIPPED", COLORS["muted"], 1))
            if usb_ip:
                lines.append(("USB", COLORS["muted"], 1))
                lines.append((f"  ssh root@{usb_ip}", COLORS["white"], 2))
            else:
                lines.append(("USB DOWN - REBOOT AND RETRY", COLORS["red"], 1))
            y = cy + 18
            for text, color, scale in lines:
                if text:
                    draw_text(buf, stride, w, h, cx + 16, y, text[:38], scale, color)
                y += 8 * scale + 6
            self.button(buf, w, h, stride, hits, 16, 312, 140, 44, "WI-FI", "goto", "wifi")
            self.button(buf, w, h, stride, hits, 170, 312, 140, 44, "DIAG", "goto", "diag")
            self.button(buf, w, h, stride, hits, 324, 312, 140, 44, "REBOOT", "reboot", danger=True)
            draw_text_centered(buf, stride, w, h, 380, "FLASH VIA SSH - DD ANY PARTITION", 1, COLORS["muted"])
            draw_text_centered(buf, stride, w, h, 400, "EXAMPLES IN MOTD AFTER LOGIN", 1, COLORS["muted"])
            self.footer(buf, w, h, stride)

        elif self.screen == "diag":
            self.header(buf, w, h, stride, "DIAGNOSTICS")
            lines: list[str] = []
            try:
                with open("/var/log/init.log", "r", encoding="utf-8", errors="replace") as f:
                    lines = f.read().splitlines()
            except OSError:
                lines = ["no init.log"]
            ifaces = []
            for dev in ("usb0", "wlan0"):
                ip = iface_ip(dev)
                ifaces.append(f"{dev}: {ip or 'DOWN'}")
            y = 58
            for text in ifaces + lines[-14:]:
                draw_text(buf, stride, w, h, 12, y, text[:54], 1, COLORS["white"])
                y += 15
            self.button(buf, w, h, stride, hits, 16, 428, 140, 36, "BACK", "goto", "status")
            self.button(buf, w, h, stride, hits, 324, 428, 140, 36, "REBOOT", "reboot", danger=True)

        elif self.screen == "rebooting":
            cx, cy, cw, ch = 36, 140, w - 72, 200
            fill_rect(buf, stride, w, h, cx - 2, cy - 2, cw + 4, ch + 4, COLORS["border"])
            fill_rect(buf, stride, w, h, cx, cy, cw, ch, COLORS["card"])
            fill_rect(buf, stride, w, h, cx, cy, cw, 6, COLORS["red"])
            draw_text_centered(buf, stride, w, h, cy + 40, "REBOOTING", 3, COLORS["white"])
            draw_text_centered(buf, stride, w, h, cy + 100, "BACK TO NORMAL BOOT", 2, COLORS["muted"])
            draw_text_centered(buf, stride, w, h, cy + 140, "TAKES ~30 SECONDS", 1, COLORS["muted"])

        self.hits = hits
        try:
            blit(buf)
        except OSError as e:
            sys.stderr.write(f"nspanel-recovery: blit {e}\n")
        self.dirty = False

    # ---------- actions ----------

    def do_reboot(self) -> None:
        self.screen = "rebooting"
        self.render()
        try:
            subprocess.Popen(
                ["/usr/local/sbin/nspanel-reboot.sh"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception as e:
            sys.stderr.write(f"nspanel-recovery: reboot spawn {e}\n")
        # The RTC alarm cold-boots the panel; BCB was zeroed by /init.
        while True:
            time.sleep(60)

    def handle(self, action: str, payload: str) -> None:
        if action == "goto":
            self.screen = payload
            if payload == "wifi":
                self.set_status("TAP SCAN")
            self.dirty = True
        elif action == "wifi_scan":
            self.set_status("SCANNING...")
            self.render()
            self.wifi_list = wifi_scan()
            self.wifi_page = 0
            self.set_status(f"FOUND {len(self.wifi_list)} NETWORKS")
        elif action == "wifi_prev":
            self.wifi_page = max(0, self.wifi_page - 1)
            self.dirty = True
        elif action == "wifi_next":
            max_page = max(0, (len(self.wifi_list) - 1) // 5)
            self.wifi_page = min(max_page, self.wifi_page + 1)
            self.dirty = True
        elif action == "wifi_pick":
            self.selected_ssid = payload
            self.psk = ""
            self.reveal = False
            self.screen = "psk"
            self.dirty = True
        elif action == "skip_usb":
            self.screen = "status"
            self.set_status("USB ONLY MODE")
            self.dirty = True
        elif action == "reveal":
            self.reveal = not self.reveal
            self.dirty = True
        elif action == "wifi_open":
            self.start_connect(None)
        elif action == "wifi_connect":
            if len(self.psk) < 8:
                self.set_status("PASSWORD MIN 8 CHARS")
                return
            self.start_connect(self.psk)
        elif action == "key":
            self.psk += payload
            if self.shift and payload.isalpha():
                self.shift = False
            self.dirty = True
        elif action == "space":
            self.psk += " "
            self.dirty = True
        elif action == "bksp":
            self.psk = self.psk[:-1]
            self.dirty = True
        elif action == "shift":
            self.shift = not self.shift
            self.dirty = True
        elif action == "osk_mode":
            self.osk_mode = "num" if self.osk_mode == "alpha" else "alpha"
            self.dirty = True
        elif action == "enter":
            if self.psk:
                self.handle("wifi_connect", "")
        elif action == "reboot":
            self.do_reboot()

    def start_connect(self, psk: str | None) -> None:
        self.screen = "connecting"
        self.connect_since = time.monotonic()
        self.render()
        if not wifi_connect(self.selected_ssid, psk):
            self.screen = "wifi"
            self.set_status("WPA SETUP FAILED")
            self.dirty = True

    def set_status(self, msg: str) -> None:
        self.status = msg[:42]
        self.dirty = True

    # ---------- main loop ----------

    def run(self) -> None:
        auto_scanned = False
        while True:
            now = time.monotonic()
            if self.screen == "splash":
                self.render()
                while time.monotonic() < self.splash_until:
                    time.sleep(0.05)
                self.screen = "wifi"
                self.dirty = True
            if self.screen == "wifi" and not auto_scanned:
                auto_scanned = True
                if os.path.isdir(f"/sys/class/net/{WLAN}"):
                    self.handle("wifi_scan", "")
            if self.screen == "connecting":
                ip = iface_ip(WLAN)
                if ip:
                    self.screen = "status"
                    self.set_status(f"WIFI {ip}")
                    self.dirty = True
                elif now - self.connect_since > CONNECT_TIMEOUT_S:
                    self.screen = "wifi"
                    self.set_status("CONNECT FAILED")
                    self.dirty = True
            if self.screen in ("status", "diag") and now - self._status_tick > 2.0:
                self._status_tick = now
                self.dirty = True  # refresh IP lines / log tail
            if self.dirty:
                self.render()
            for x, y in self.touch.poll_taps(0.05):
                hit = hit_test(self.hits, x, y)
                if hit:
                    self.flash = (hit.action, hit.payload)
                    self.render()
                    time.sleep(0.07)
                    self.flash = None
                    self.dirty = True
                    self.handle(hit.action, hit.payload)
            time.sleep(0.01)

    def close(self) -> None:
        self.touch.close()


def main() -> None:
    if not os.path.exists("/dev/fb0"):
        # Headless flashing unit: sshd is already up, just stay alive.
        sys.stderr.write("nspanel-recovery: no /dev/fb0, headless SSH mode\n")
        while True:
            time.sleep(3600)
    app = RecoveryApp()
    try:
        app.run()
    finally:
        app.close()


if __name__ == "__main__":
    main()
