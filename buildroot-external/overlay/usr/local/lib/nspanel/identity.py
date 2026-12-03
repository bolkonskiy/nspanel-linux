"""Default panel name. A board with no name of its own is named from wlan0."""

from __future__ import annotations

import json
import os
import subprocess

PANEL_JSON = "/data/etc/panel.json"
RETIRE_ID = "/data/etc/mqtt-retire-id"

# Stock strings shipped in the image. A name the user typed is left alone.
GENERIC_NAMES = {
    "",
    "nspanel",
    "nspanel pro 86p",
    "nspanel linux",
}


def wlan_mac() -> str:
    try:
        mac = open("/sys/class/net/wlan0/address", encoding="ascii").read().strip().lower()
    except OSError:
        return ""
    if len(mac) != 17 or mac == "00:00:00:00:00:00":
        return ""
    return mac


def default_panel_name() -> str:
    mac = wlan_mac()
    if not mac:
        return ""
    return f"NSPanel Pro 86P {mac.upper()}"


def is_generic_name(name: str) -> bool:
    return (name or "").strip().lower() in GENERIC_NAMES


def slug_id(name: str) -> str:
    """MQTT panel_id: a-z0-9_ from the display name."""
    out: list[str] = []
    for char in name.strip().lower():
        if ("a" <= char <= "z") or ("0" <= char <= "9"):
            out.append(char)
        elif char in " _.-":
            out.append("_")
    slug = "".join(out).strip("_")
    while "__" in slug:
        slug = slug.replace("__", "_")
    return (slug or "nspanel")[:48]


def hostname_from_name(name: str) -> str:
    return slug_id(name).replace("_", "-")[:63]


def apply_hostname(name: str) -> str:
    host = hostname_from_name(name)
    os.makedirs("/data/etc", exist_ok=True)
    tmp = "/data/etc/hostname.tmp"
    with open(tmp, "w", encoding="ascii") as fh:
        fh.write(host + "\n")
    os.replace(tmp, "/data/etc/hostname")
    subprocess.run(["hostname", host], check=False)
    return host


def assign_default_identity(cfg: dict) -> tuple[dict, str]:
    """Replace a stock name with the MAC name. Return the previous panel_id."""
    name = str(cfg.get("panel_name") or "").strip()
    if not is_generic_name(name):
        return cfg, ""
    new_name = default_panel_name()
    if not new_name:
        return cfg, ""
    previous = str(cfg.get("panel_id") or "")
    cfg = dict(cfg)
    cfg["panel_name"] = new_name
    cfg["panel_id"] = slug_id(new_name)
    if cfg["panel_id"] == previous and name == new_name:
        return cfg, ""
    return cfg, previous or "nspanel"


def store_identity(cfg: dict, previous_id: str) -> None:
    os.makedirs("/data/etc", exist_ok=True)
    tmp = PANEL_JSON + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, PANEL_JSON)
    apply_hostname(str(cfg.get("panel_name") or ""))
    if previous_id and previous_id != cfg.get("panel_id"):
        with open(RETIRE_ID, "w", encoding="ascii") as fh:
            fh.write(previous_id + "\n")
