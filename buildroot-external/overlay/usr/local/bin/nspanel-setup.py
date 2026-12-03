#!/usr/bin/env python3
"""On-screen setup wizard for NSPanel Pro Linux (Wi-Fi, HA URL, MQTT) with OSK.

Runs on /dev/fb0 + raw touch before Cage/Cog. Persists to /data only.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, "/usr/local/lib")
from nspanel.identity import (  # noqa: E402
    apply_hostname,
    assign_default_identity,
    hostname_from_name,
    slug_id,
    store_identity,
)
from nspanel.nspanel_fb import (  # noqa: E402
    COLORS,
    Hit,
    TouchReader,
    blit,
    draw_text,
    draw_text_centered,
    ensure_backlight_on,
    fill_rect,
    get_ip_summary,
    get_wifi_status,
    hit_test,
    new_frame,
    text_width,
)

PANEL_JSON = "/data/etc/panel.json"
PANEL_JSON_FALLBACK = "/etc/nspanel/panel.json"
WPA_DATA = "/data/etc/wpa_supplicant-wlan0.conf"
WPA_SYSTEM = "/etc/wpa_supplicant/wpa_supplicant-wlan0.conf"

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


def load_panel() -> dict:
    cfg = None
    for p in (PANEL_JSON, PANEL_JSON_FALLBACK):
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                    break
            except Exception:
                pass
    if cfg is None:
        cfg = {
            "panel_id": "nspanel_pro_86p",
            "panel_name": "NSPanel Pro 86P",
            "ha_url": "",
            "ha_username": "",
            "ha_password": "",
            "mqtt_host": "",
            "mqtt_port": 1883,
            "mqtt_username": "",
            "mqtt_password": "",
            "i2c_bus": 2,
            "setup_done": False,
        }
    cfg, previous = assign_default_identity(cfg)
    if previous:
        store_identity(cfg, previous)
    return cfg


def save_panel(cfg: dict) -> None:
    os.makedirs("/data/etc", exist_ok=True)
    cfg = dict(cfg)
    cfg["setup_done"] = True
    tmp = PANEL_JSON + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, PANEL_JSON)


def needs_setup(cfg: dict) -> bool:
    if not os.path.exists(PANEL_JSON):
        return True
    return cfg.get("setup_done") is False


def escape_wpa(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def write_wpa(ssid: str, psk: str | None) -> None:
    os.makedirs("/data/etc", exist_ok=True)
    lines = [
        "ctrl_interface=/var/run/wpa_supplicant",
        "ap_scan=1",
        "update_config=1",
        "",
        "network={",
        f'    ssid="{escape_wpa(ssid)}"',
    ]
    if psk:
        lines.append(f'    psk="{escape_wpa(psk)}"')
        lines.append("    key_mgmt=WPA-PSK")
    else:
        lines.append("    key_mgmt=NONE")
    lines.append("}")
    lines.append("")
    tmp = WPA_DATA + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    os.chmod(tmp, 0o600)
    os.replace(tmp, WPA_DATA)


def restart_wifi() -> None:
    subprocess.run(["/bin/systemctl", "restart", "nspanel-wlan0.service"], check=False)


def wifi_scan() -> list[tuple[str, int]]:
    """Return [(ssid, signal), ...] strongest first, unique SSIDs."""
    subprocess.run(["/usr/sbin/wpa_cli", "-i", "wlan0", "scan"], check=False, capture_output=True)
    time.sleep(2.0)
    out = subprocess.run(
        ["/usr/sbin/wpa_cli", "-i", "wlan0", "scan_results"],
        check=False,
        capture_output=True,
        text=True,
    ).stdout or ""
    seen: dict[str, int] = {}
    for line in out.splitlines():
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


class SetupApp:
    def __init__(self) -> None:
        ensure_backlight_on()
        self.cfg = load_panel()
        self.touch = TouchReader()
        self.screen = "home"
        self.status = get_ip_summary()
        self.wifi_list: list[tuple[str, int]] = []
        self.wifi_page = 0
        self.selected_ssid = ""
        self.fields = {
            "panel_name": str(self.cfg.get("panel_name", "NSPanel Pro 86P")),
            "ha_url": str(self.cfg.get("ha_url", "")),
            "ha_user": str(self.cfg.get("ha_username", "")),
            "ha_pass": str(self.cfg.get("ha_password", "")),
            "mqtt_host": str(self.cfg.get("mqtt_host", "")),
            "mqtt_port": str(self.cfg.get("mqtt_port", 1883)),
            "mqtt_user": str(self.cfg.get("mqtt_username", "")),
            "mqtt_pass": str(self.cfg.get("mqtt_password", "")),
            "wifi_psk": "",
            "root_pass": "",
        }
        self.active_field = "ha_url"
        self.reveal: set[str] = set()  # password fields shown as plaintext
        self.osk_mode = "alpha"  # alpha | num
        self.shift = False
        self.hits: list[Hit] = []
        self.dirty = True
        self.running = True
        self.exit_to_kiosk = True
        self._wifi_status = get_wifi_status()
        self._status_tick = 0.0
        self._status_hold_until = 0.0
        self.flash: tuple[str, str] | None = None  # (action, payload) of the key being pressed

    def close(self) -> None:
        self.touch.close()

    def set_status(self, msg: str) -> None:
        self.status = msg[:40]
        self._status_hold_until = time.monotonic() + 2.5
        self.dirty = True

    def refresh_wifi_status(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and (now - self._status_tick) < 1.5:
            return
        self._status_tick = now
        prev = self._wifi_status
        self._wifi_status = get_wifi_status()
        if not (force or self._wifi_status != prev):
            return
        if self.screen in ("home", "wifi") and now >= self._status_hold_until:
            self.status = get_ip_summary()
        self.dirty = True

    def wifi_status_line(self) -> str:
        st = self._wifi_status
        ssid = st.get("ssid") or "-"
        state = st.get("state") or "DOWN"
        if st.get("ip"):
            return f"{ssid}  {st['ip']}"[:40]
        return f"{ssid}  {state}"[:40]

    def draw_header(self, buf, w, h, stride, title: str) -> None:
        fill_rect(buf, stride, w, h, 0, 0, w, 48, COLORS["card"])
        fill_rect(buf, stride, w, h, 0, 0, w, 4, COLORS["blue"])
        draw_text_centered(buf, stride, w, h, 16, title.upper()[:28], 2, COLORS["white"])

    def draw_footer_status(self, buf, w, h, stride) -> None:
        fill_rect(buf, stride, w, h, 0, h - 28, w, 28, COLORS["card"])
        draw_text_centered(buf, stride, w, h, h - 20, self.status.upper(), 1, COLORS["muted"])

    def draw_button(self, buf, w, h, stride, hits: list[Hit], x, y, bw, bh, label: str, action: str, payload: str = "", accent=False, scale=None) -> None:
        hits.append(Hit(x, y, bw, bh, action, payload))
        bg = COLORS["green"] if self.flash == (action, payload) else (COLORS["blue"] if accent else COLORS["key"])
        fill_rect(buf, stride, w, h, x, y, bw, bh, bg)
        fill_rect(buf, stride, w, h, x, y, bw, 3, COLORS["amber"] if accent else COLORS["border"])
        if scale is None:
            scale = 2 if len(label) <= 14 else 1
        tw = text_width(label.upper(), scale)
        tx = x + max(4, (bw - tw) // 2)
        ty = y + max(6, (bh - 7 * scale) // 2)
        draw_text(buf, stride, w, h, tx, ty, label.upper(), scale, COLORS["white"])

    def draw_field(self, buf, w, h, stride, hits: list[Hit], x, y, bw, bh, label: str, field: str, secret=False) -> None:
        # Secret fields need room for SHOW/CLR — never crush text under ~180px
        show_w = 64 if secret else 0
        clear_w = 56 if secret else 0
        if secret and bw < show_w + clear_w + 120:
            # Caller gave a too-narrow box (e.g. half-row); drop side buttons, use reveal via long field only
            show_w = 0
            clear_w = 0
        text_bw = bw - show_w - clear_w
        hits.append(Hit(x, y, text_bw, bh, "focus", field))
        active = self.active_field == field
        fill_rect(buf, stride, w, h, x, y, text_bw, bh, COLORS["key_hi"] if active else COLORS["key"])
        fill_rect(buf, stride, w, h, x, y, text_bw, 2, COLORS["blue"] if active else COLORS["border"])
        draw_text(buf, stride, w, h, x + 6, y + 4, label.upper(), 1, COLORS["muted"])
        val = self.fields.get(field, "")
        if secret and field not in self.reveal:
            shown = "*" * len(val)
        else:
            shown = val
        max_chars = max(6, (text_bw - 12) // 6)
        if len(shown) > max_chars:
            shown = shown[-max_chars:]
        if active:
            shown = shown + "_"
        hint = f" ({len(val)})" if secret and val else ""
        draw_text(buf, stride, w, h, x + 6, y + 18, (shown + hint)[: max_chars + 6], 1, COLORS["white"])
        if secret and show_w:
            sx = x + text_bw
            # scale-1 labels so SHOW/HIDE fit 64px
            hits.append(Hit(sx, y, show_w, bh, "reveal", field))
            fill_rect(buf, stride, w, h, sx, y, show_w, bh, COLORS["key"])
            fill_rect(buf, stride, w, h, sx, y, show_w, 2, COLORS["border"])
            lab = "HIDE" if field in self.reveal else "SHOW"
            tw = text_width(lab, 1)
            draw_text(buf, stride, w, h, sx + max(2, (show_w - tw) // 2), y + max(6, (bh - 7) // 2), lab, 1, COLORS["white"])
            hits.append(Hit(sx + show_w, y, clear_w, bh, "clear_field", field))
            fill_rect(buf, stride, w, h, sx + show_w, y, clear_w, bh, COLORS["key"])
            fill_rect(buf, stride, w, h, sx + show_w, y, clear_w, 2, COLORS["border"])
            tw = text_width("CLR", 1)
            draw_text(buf, stride, w, h, sx + show_w + max(2, (clear_w - tw) // 2), y + max(6, (bh - 7) // 2), "CLR", 1, COLORS["white"])

    def draw_osk(self, buf, w, h, stride, hits: list[Hit], y0: int = 268) -> None:
        rows = ALPHA_ROWS if self.osk_mode == "alpha" else NUM_ROWS
        key_h = 40
        gap = 4
        for ri, row in enumerate(rows):
            n = len(row)
            key_w = (w - 16 - gap * (n - 1)) // n
            x = 8
            y = y0 + ri * (key_h + gap)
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
        # bottom row: 123/ABC, shift, space, bksp, enter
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

    def render(self) -> None:
        buf, w, h, stride = new_frame()
        hits: list[Hit] = []

        if self.screen == "home":
            self.draw_header(buf, w, h, stride, "SETTINGS")
            fill_rect(buf, stride, w, h, 16, 52, 448, 36, COLORS["key"])
            draw_text_centered(buf, stride, w, h, 64, self.wifi_status_line().upper(), 1, COLORS["amber"])
            self.draw_button(buf, w, h, stride, hits, 40, 96, 400, 34, "PANEL NAME", "goto", "name", accent=True)
            self.draw_button(buf, w, h, stride, hits, 40, 136, 400, 34, "WI-FI", "goto", "wifi")
            self.draw_button(buf, w, h, stride, hits, 40, 176, 400, 34, "HA URL", "goto", "ha")
            self.draw_button(buf, w, h, stride, hits, 40, 216, 400, 34, "MQTT", "goto", "mqtt")
            self.draw_button(buf, w, h, stride, hits, 40, 256, 400, 34, "ROOT PASS", "goto", "root")
            self.draw_button(buf, w, h, stride, hits, 40, 300, 400, 44, "START PANEL", "start", "", accent=True)
            self.draw_button(buf, w, h, stride, hits, 40, 352, 190, 36, "REBOOT", "reboot")
            self.draw_button(buf, w, h, stride, hits, 250, 352, 190, 36, "RECOVERY", "bootloader")
            self.draw_footer_status(buf, w, h, stride)

        elif self.screen == "name":
            self.draw_header(buf, w, h, stride, "PANEL NAME")
            self.draw_field(buf, w, h, stride, hits, 16, 56, 448, 50, "NAME (MQTT + HOST)", "panel_name")
            pid = slug_id(self.fields.get("panel_name", ""))
            hn = hostname_from_name(self.fields.get("panel_name", ""))
            draw_text(buf, stride, w, h, 20, 118, f"id: {pid}"[:40], 1, COLORS["muted"])
            draw_text(buf, stride, w, h, 20, 136, f"host: {hn}"[:40], 1, COLORS["muted"])
            self.draw_button(buf, w, h, stride, hits, 16, 160, 140, 40, "BACK", "goto", "home")
            self.draw_button(buf, w, h, stride, hits, 324, 160, 140, 40, "SAVE", "name_save", accent=True)
            self.draw_osk(buf, w, h, stride, hits, y0=220)
            self.draw_footer_status(buf, w, h, stride)

        elif self.screen == "wifi":
            self.draw_header(buf, w, h, stride, "WI-FI NETWORKS")
            st = self._wifi_status
            fill_rect(buf, stride, w, h, 8, 52, 464, 44, COLORS["key"])
            fill_rect(buf, stride, w, h, 8, 52, 464, 3, COLORS["green"] if st.get("ip") else COLORS["amber"])
            draw_text(buf, stride, w, h, 16, 58, "LINK", 1, COLORS["muted"])
            draw_text(buf, stride, w, h, 16, 74, self.wifi_status_line().upper(), 1, COLORS["white"])
            self.draw_button(buf, w, h, stride, hits, 8, 104, 100, 36, "BACK", "goto", "home")
            self.draw_button(buf, w, h, stride, hits, 120, 104, 120, 36, "SCAN", "wifi_scan", accent=True)
            self.draw_button(buf, w, h, stride, hits, 252, 104, 100, 36, "PREV", "wifi_prev")
            self.draw_button(buf, w, h, stride, hits, 364, 104, 100, 36, "NEXT", "wifi_next")
            per_page = 5
            start = self.wifi_page * per_page
            page = self.wifi_list[start : start + per_page]
            if not page:
                draw_text_centered(buf, stride, w, h, 240, "TAP SCAN", 2, COLORS["muted"])
            for i, (ssid, sig) in enumerate(page):
                y = 152 + i * 52
                mark = "*" if ssid and ssid == st.get("ssid") else " "
                label = f"{mark}{ssid[:17]} ({sig})"
                self.draw_button(buf, w, h, stride, hits, 16, y, 448, 46, label[:25], "wifi_pick", ssid, scale=2)
            self.draw_footer_status(buf, w, h, stride)

        elif self.screen == "wifi_psk":
            self.draw_header(buf, w, h, stride, "WI-FI PASSWORD")
            draw_text_centered(buf, stride, w, h, 56, self.selected_ssid[:28].upper(), 2, COLORS["amber"])
            self.draw_field(buf, w, h, stride, hits, 16, 90, 448, 48, "PASSWORD", "wifi_psk", secret=True)
            self.draw_button(buf, w, h, stride, hits, 16, 148, 140, 40, "BACK", "goto", "wifi")
            self.draw_button(buf, w, h, stride, hits, 170, 148, 140, 40, "OPEN WIFI", "wifi_open")
            self.draw_button(buf, w, h, stride, hits, 324, 148, 140, 40, "CONNECT", "wifi_connect", accent=True)
            self.draw_osk(buf, w, h, stride, hits, y0=208)
            self.draw_footer_status(buf, w, h, stride)

        elif self.screen == "ha":
            # Full-width stacked fields — PASS must be wide enough for SHOW/CLR
            self.draw_header(buf, w, h, stride, "HOME ASSISTANT")
            self.draw_field(buf, w, h, stride, hits, 16, 52, 448, 40, "HA URL", "ha_url")
            self.draw_field(buf, w, h, stride, hits, 16, 98, 448, 40, "USER", "ha_user")
            self.draw_field(buf, w, h, stride, hits, 16, 144, 448, 44, "PASS", "ha_pass", secret=True)
            self.draw_button(buf, w, h, stride, hits, 16, 198, 140, 36, "BACK", "goto", "home")
            self.draw_button(buf, w, h, stride, hits, 324, 198, 140, 36, "SAVE", "ha_save", accent=True)
            self.draw_osk(buf, w, h, stride, hits, y0=244)
            self.draw_footer_status(buf, w, h, stride)

        elif self.screen == "mqtt":
            self.draw_header(buf, w, h, stride, "MQTT BROKER")
            self.draw_field(buf, w, h, stride, hits, 16, 52, 300, 40, "HOST", "mqtt_host")
            self.draw_field(buf, w, h, stride, hits, 328, 52, 136, 40, "PORT", "mqtt_port")
            self.draw_field(buf, w, h, stride, hits, 16, 100, 448, 40, "USER", "mqtt_user")
            self.draw_field(buf, w, h, stride, hits, 16, 148, 448, 44, "PASS", "mqtt_pass", secret=True)
            self.draw_button(buf, w, h, stride, hits, 16, 202, 140, 36, "BACK", "goto", "home")
            self.draw_button(buf, w, h, stride, hits, 324, 202, 140, 36, "SAVE", "mqtt_save", accent=True)
            self.draw_osk(buf, w, h, stride, hits, y0=248)
            self.draw_footer_status(buf, w, h, stride)

        elif self.screen == "root":
            self.draw_header(buf, w, h, stride, "ROOT PASSWORD")
            draw_text_centered(buf, stride, w, h, 58, "FACTORY toor. EMPTY KEEPS.", 1, COLORS["muted"])
            self.draw_field(buf, w, h, stride, hits, 16, 80, 448, 48, "NEW PASSWORD", "root_pass", secret=True)
            self.draw_button(buf, w, h, stride, hits, 16, 140, 140, 40, "BACK", "goto", "home")
            self.draw_button(buf, w, h, stride, hits, 324, 140, 140, 40, "SAVE", "root_save", accent=True)
            self.draw_osk(buf, w, h, stride, hits, y0=200)
            self.draw_footer_status(buf, w, h, stride)

        self.hits = hits
        try:
            blit(buf)
        except OSError as e:
            sys.stderr.write(f"nspanel-setup: blit {e}\n")
        self.dirty = False

    def type_char(self, ch: str) -> None:
        field = self.active_field
        if field not in self.fields:
            return
        self.fields[field] = self.fields[field] + ch
        self.dirty = True

    def handle(self, action: str, payload: str) -> None:
        if action == "goto":
            self.screen = payload
            if payload == "wifi":
                self.refresh_wifi_status(force=True)
                if not self.wifi_list:
                    self.set_status("TAP SCAN")
                else:
                    self.set_status(get_ip_summary())
            if payload == "ha":
                self.active_field = "ha_url"
            elif payload == "name":
                self.active_field = "panel_name"
            elif payload == "mqtt":
                self.active_field = "mqtt_user"
            elif payload == "wifi_psk":
                self.active_field = "wifi_psk"
            elif payload == "root":
                self.fields["root_pass"] = ""
                self.active_field = "root_pass"
            self.dirty = True
        elif action == "reveal":
            if payload in self.reveal:
                self.reveal.discard(payload)
            else:
                self.reveal.add(payload)
            self.active_field = payload
            self.dirty = True
        elif action == "clear_field":
            if payload in self.fields:
                self.fields[payload] = ""
            self.active_field = payload
            self.set_status("CLEARED")
        elif action == "reboot":
            # The wizard is a child of nspanel-kiosk. The reboot script stops
            # that unit, so it has to run as its own service.
            self.set_status("REBOOTING")
            self.render()
            rc = subprocess.call(
                [
                    "systemd-run", "--collect", "--unit=nspanel-setup-reboot",
                    "/usr/local/sbin/nspanel-reboot.sh",
                ],
                stdin=subprocess.DEVNULL,
            )
            if rc != 0:
                self.set_status("REBOOT FAILED")
        elif action == "bootloader":
            # nspanel-bootloader.sh writes "boot-recovery" to the misc BCB;
            # U-Boot sees it on the cold start and boots the recovery
            # partition, which is our flashing environment. RockUSB paths
            # are dead on this board (warm reset hangs, U-Boot rockusb
            # never enumerates USB).
            self.set_status("RECOVERY")
            self.render()
            rc = subprocess.call(
                [
                    "systemd-run", "--collect", "--unit=nspanel-setup-bootloader",
                    "/usr/local/sbin/nspanel-bootloader.sh",
                ],
                stdin=subprocess.DEVNULL,
            )
            if rc != 0:
                self.set_status("RECOVERY FAILED")
        elif action == "start":
            # Keep name/id/hostname in sync before leaving
            name = (self.fields.get("panel_name") or self.cfg.get("panel_name") or "nspanel").strip()
            if name:
                self.cfg["panel_name"] = name
                self.cfg["panel_id"] = slug_id(name)
                apply_hostname(name)
            save_panel(self.cfg)
            self.set_status("SAVED - STARTING")
            self.render()
            time.sleep(0.4)
            self.running = False
        elif action == "name_save":
            name = self.fields.get("panel_name", "").strip()
            if not name:
                self.set_status("NAME REQUIRED")
                return
            self.cfg["panel_name"] = name
            self.cfg["panel_id"] = slug_id(name)
            hn = apply_hostname(name)
            save_panel(self.cfg)
            subprocess.run(["/bin/systemctl", "restart", "nspanel-mqttd.service"], check=False)
            self.set_status(f"SAVED {hn}"[:40])
            self.screen = "home"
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
            per = 5
            max_page = max(0, (len(self.wifi_list) - 1) // per)
            self.wifi_page = min(max_page, self.wifi_page + 1)
            self.dirty = True
        elif action == "wifi_pick":
            self.selected_ssid = payload
            self.fields["wifi_psk"] = ""
            self.active_field = "wifi_psk"
            self.screen = "wifi_psk"
            self.dirty = True
        elif action == "wifi_open":
            self.set_status("CONNECTING OPEN...")
            self.render()
            write_wpa(self.selected_ssid, None)
            restart_wifi()
            time.sleep(3)
            self.refresh_wifi_status(force=True)
            self.set_status(get_ip_summary())
            self.screen = "wifi"
        elif action == "wifi_connect":
            psk = self.fields.get("wifi_psk", "")
            if len(psk) < 8:
                self.set_status("PASSWORD MIN 8 CHARS")
                return
            self.set_status("CONNECTING...")
            self.render()
            write_wpa(self.selected_ssid, psk)
            restart_wifi()
            time.sleep(4)
            self.refresh_wifi_status(force=True)
            self.set_status(get_ip_summary())
            self.screen = "wifi"
        elif action == "ha_save":
            self.cfg["ha_url"] = self.fields["ha_url"].strip()
            self.cfg["ha_username"] = self.fields["ha_user"].strip()
            self.cfg["ha_password"] = self.fields["ha_pass"]
            save_panel(self.cfg)
            self.set_status("HA SETTINGS SAVED")
            self.screen = "home"
        elif action == "mqtt_save":
            self.cfg["mqtt_host"] = self.fields["mqtt_host"].strip()
            try:
                self.cfg["mqtt_port"] = int(self.fields["mqtt_port"].strip() or "1883")
            except ValueError:
                self.cfg["mqtt_port"] = 1883
            self.cfg["mqtt_username"] = self.fields["mqtt_user"]
            self.cfg["mqtt_password"] = self.fields["mqtt_pass"]
            save_panel(self.cfg)
            subprocess.run(["/bin/systemctl", "restart", "nspanel-mqttd.service"], check=False)
            self.set_status("MQTT SAVED")
            self.screen = "home"
        elif action == "root_save":
            pw = self.fields.get("root_pass", "")
            if not pw:
                self.set_status("KEPT")
                self.screen = "home"
                return
            if len(pw) < 4 or len(pw) > 64:
                self.set_status("MIN 4 CHARS")
                return
            proc = subprocess.run(
                ["/usr/local/sbin/nspanel-root-passwd.sh", "set"],
                input=pw.encode(),
                capture_output=True,
            )
            self.fields["root_pass"] = ""
            if proc.returncode != 0:
                err = (proc.stderr or b"").decode("utf-8", "replace").strip()
                self.set_status((err or "FAILED")[:40])
                return
            self.set_status("ROOT PASS SAVED")
            self.screen = "home"
        elif action == "focus":
            self.active_field = payload
            self.dirty = True
        elif action == "key":
            self.type_char(payload)
            # One-shot shift (like phone OSK): after a letter, drop back to lowercase
            if self.shift and payload.isalpha():
                self.shift = False
                self.dirty = True
        elif action == "space":
            self.type_char(" ")
        elif action == "bksp":
            f = self.active_field
            if f in self.fields and self.fields[f]:
                self.fields[f] = self.fields[f][:-1]
                self.dirty = True
        elif action == "shift":
            self.shift = not self.shift
            self.dirty = True
        elif action == "osk_mode":
            self.osk_mode = "num" if self.osk_mode == "alpha" else "alpha"
            self.dirty = True
        elif action == "enter":
            # context-sensitive OK
            if self.screen == "wifi_psk":
                self.handle("wifi_connect", "")
            elif self.screen == "ha":
                self.handle("ha_save", "")
            elif self.screen == "mqtt":
                self.handle("mqtt_save", "")
            elif self.screen == "name":
                self.handle("name_save", "")
            elif self.screen == "root":
                self.handle("root_save", "")
            else:
                self.dirty = True

    def run_ui(self) -> None:
        self.screen = "home"
        self.running = True
        self.refresh_wifi_status(force=True)
        self.set_status(get_ip_summary())
        while self.running:
            if self.screen in ("home", "wifi"):
                self.refresh_wifi_status()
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

    def run_gate(self, seconds: float) -> bool:
        """Show SETTINGS button for `seconds`. Return True if user opened setup.

        Does NOT auto-open the wizard — kiosk decides that after Wi-Fi init
        (no config / connect failed). Gate is only a manual shortcut.
        """
        ensure_backlight_on()
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            remaining = max(0.0, deadline - time.monotonic())
            buf, w, h, stride = new_frame()
            hits: list[Hit] = []
            # splash card
            cx, cy, cw, ch_box = 36, 80, w - 72, 220
            fill_rect(buf, stride, w, h, cx - 2, cy - 2, cw + 4, ch_box + 4, COLORS["border"])
            fill_rect(buf, stride, w, h, cx, cy, cw, ch_box, COLORS["card"])
            fill_rect(buf, stride, w, h, cx, cy, cw, 6, COLORS["blue"])
            draw_text_centered(buf, stride, w, h, cy + 28, "NSPANEL PRO LINUX", 2, COLORS["blue"])
            draw_text_centered(buf, stride, w, h, cy + 78, "SYSTEM READY", 3, COLORS["white"])
            draw_text_centered(buf, stride, w, h, cy + 130, f"BOOT IN {int(remaining + 0.99)}S", 2, COLORS["muted"])
            pct = int(100 * (1.0 - remaining / seconds))
            bx, by, bw, bh = cx + 40, cy + 170, cw - 80, 10
            fill_rect(buf, stride, w, h, bx, by, bw, bh, COLORS["border"])
            fill_rect(buf, stride, w, h, bx, by, max(6, (bw * pct) // 100), bh, COLORS["green"])
            # settings button
            self.draw_button(buf, w, h, stride, hits, 60, 340, 360, 70, "SETTINGS", "settings", accent=True)
            draw_text_centered(buf, stride, w, h, 430, get_ip_summary(), 1, COLORS["muted"])
            try:
                blit(buf)
            except OSError:
                pass
            for x, y in self.touch.poll_taps(0.08):
                hit = hit_test(hits, x, y)
                if hit and hit.action == "settings":
                    self.run_ui()
                    return True
        return False


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--gate", type=float, default=0.0, help="Seconds to show SETTINGS on splash (0 = full UI)")
    ap.add_argument("--ui", action="store_true", help="Open full setup UI immediately")
    args = ap.parse_args()

    if not os.path.exists("/dev/fb0"):
        sys.exit(0)

    app = SetupApp()
    try:
        if args.ui or args.gate <= 0:
            app.run_ui()
        else:
            app.run_gate(args.gate)
    finally:
        app.close()


if __name__ == "__main__":
    main()
