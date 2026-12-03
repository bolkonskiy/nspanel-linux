#!/usr/bin/env python3
"""Home Assistant MQTT Discovery & hardware control daemon for Sonoff NSPanel Pro Linux.

Controls & exposes:
- Screen power and brightness (`light`). A separate power switch tracked the same backlight.
- Ambient illuminance / proximity (STK3A5x / STK3x3x on /dev/i2c-2)
- CPU temperature & wlan0 IPv4
- Config text entities (HA URL / login / password) → `/data/etc/panel.json`
- Action buttons: Reload, Open Settings, Reboot, HA Login
- Audio: WAV URL, play/stop, volume, mic record, HTTP link to the recording
"""

from __future__ import annotations

import fcntl
import glob
import json
import os
import socket
import subprocess
import sys
import time
import paho.mqtt.client as mqtt

sys.path.insert(0, "/usr/local/lib")
from nspanel.audio_player import AudioService  # noqa: E402
from nspanel.identity import (  # noqa: E402
    RETIRE_ID,
    assign_default_identity,
    store_identity,
)

I2C_SLAVE = 0x0703
PANEL_JSON = "/data/etc/panel.json"
PANEL_JSON_FALLBACK = "/etc/nspanel/panel.json"


def load_config() -> dict:
    for p in (PANEL_JSON, PANEL_JSON_FALLBACK):
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
    return {}


def save_config(updates: dict) -> dict:
    """Merge updates into /data/etc/panel.json (create from fallback if needed)."""
    cfg = load_config()
    cfg.update(updates)
    os.makedirs("/data/etc", exist_ok=True)
    tmp = PANEL_JSON + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, PANEL_JSON)
    return cfg


def show_osd(title: str, subtitle: str = "", progress: int = -1, accent: str = "amber") -> None:
    cmd = ["/usr/bin/python3", "/usr/local/bin/nspanel-osd.py", title, subtitle, "--accent", accent]
    if progress >= 0:
        cmd.extend(["--progress", str(progress)])
    subprocess.run(cmd, check=False)


def find_backlight() -> str | None:
    paths = sorted(glob.glob("/sys/class/backlight/*"))
    return paths[0] if paths else None


def get_screen_on(bl: str | None) -> bool:
    if not bl:
        return True
    try:
        with open(os.path.join(bl, "bl_power"), "r", encoding="ascii") as f:
            return int(f.read().strip()) == 0
    except OSError:
        return True


def set_screen_on(bl: str | None, on: bool) -> None:
    if not bl:
        return
    try:
        with open(os.path.join(bl, "bl_power"), "w", encoding="ascii") as f:
            f.write("0\n" if on else "4\n")
    except OSError:
        pass


def get_brightness(bl: str | None) -> int:
    if not bl:
        return 180
    try:
        with open(os.path.join(bl, "brightness"), "r", encoding="ascii") as f:
            return int(f.read().strip())
    except OSError:
        return 180


def set_brightness(bl: str | None, val: int) -> None:
    if not bl:
        return
    val = max(1, min(255, int(val)))
    try:
        with open(os.path.join(bl, "brightness"), "w", encoding="ascii") as f:
            f.write(f"{val}\n")
    except OSError:
        pass


class SensortekReader:
    """Direct userspace I2C reader for Sensortek STK3A5x (0x46) / STK3x3x (0x47) ALS + PS."""

    def __init__(self, bus: int = 2) -> None:
        self.bus_path = f"/dev/i2c-{bus}"
        self.addr: int | None = None
        self.baseline_ps: int | None = None
        self._init_sensor()

    def _xfer(self, addr: int, reg: int, write_val: int | None = None, read_len: int = 0) -> bytes:
        fd = os.open(self.bus_path, os.O_RDWR)
        try:
            fcntl.ioctl(fd, I2C_SLAVE, addr)
            if write_val is not None:
                os.write(fd, bytes([reg, write_val]))
                return b""
            os.write(fd, bytes([reg]))
            return os.read(fd, read_len)
        finally:
            os.close(fd)

    def _init_sensor(self) -> None:
        if not os.path.exists(self.bus_path):
            return
        for candidate in (0x46, 0x47):
            try:
                pid = self._xfer(candidate, 0x3E, read_len=1)
                if pid and pid[0] not in (0x00, 0xFF):
                    self._xfer(candidate, 0x01, write_val=0x31)
                    self._xfer(candidate, 0x02, write_val=0x39)
                    self._xfer(candidate, 0x03, write_val=0xFF)
                    self._xfer(candidate, 0x00, write_val=0x03)
                    self.addr = candidate
                    return
            except OSError:
                continue

    def read(self) -> tuple[int | None, int | None, bool]:
        if self.addr is None:
            self._init_sensor()
        if self.addr is None:
            return None, None, False
        try:
            ps_raw = self._xfer(self.addr, 0x11, read_len=2)
            als_raw = self._xfer(self.addr, 0x13, read_len=2)
            ps = (ps_raw[0] << 8) | ps_raw[1]
            als_counts = (als_raw[0] << 8) | als_raw[1]
            lux = round(als_counts * 0.015, 1)
            if self.baseline_ps is None:
                self.baseline_ps = ps
            else:
                if ps < self.baseline_ps:
                    self.baseline_ps = ps
                elif ps - self.baseline_ps < 25:
                    self.baseline_ps = int(self.baseline_ps * 0.95 + ps * 0.05)
            near = (ps - (self.baseline_ps or 0)) >= 60 or ps >= 250
            return lux, ps, near
        except OSError:
            self.addr = None
            return None, None, False


def read_cpu_temp() -> float | None:
    try:
        with open("/sys/class/thermal/thermal_zone0/temp", "r", encoding="ascii") as f:
            return round(int(f.read().strip()) / 1000.0, 1)
    except OSError:
        return None


def read_wlan_ip() -> str:
    try:
        out = subprocess.check_output(["ip", "-4", "-o", "addr", "show", "dev", "wlan0"], text=True)
        for part in out.split():
            if "/" in part and part[0].isdigit():
                return part.split("/")[0]
    except Exception:
        pass
    return "0.0.0.0"


def run_ha_login() -> None:
    cfg = load_config()
    user = str(cfg.get("ha_username") or "").strip()
    password = str(cfg.get("ha_password") or "")
    url = str(cfg.get("ha_url") or "").strip()
    if not user or not password or not url:
        show_osd("HA LOGIN", "MISSING USER/PASS/URL", accent="amber")
        return
    show_osd("HA LOGIN", "AUTHENTICATING...", progress=60, accent="blue")
    subprocess.run(
        ["/usr/local/bin/nspanel-ha-login", "--username", user, "--password", password, "--url", url],
        check=False,
    )


def restart_kiosk() -> None:
    subprocess.Popen([
        "/bin/sh", "-c",
        "systemctl stop nspanel-kiosk.service; "
        "/usr/bin/python3 /usr/local/bin/nspanel-osd.py 'RELOADING UI' 'APPLYING HA SETTINGS...' --progress 70 --accent blue; "
        "sleep 0.4; systemctl start nspanel-kiosk.service",
    ])


# Same objects as publish_discovery, plus the removed power switch.
RETIRE_OBJECTS = (
    ("light", "display"),
    ("switch", "screen"),
    ("number", "brightness"),
    ("sensor", "illuminance"),
    ("binary_sensor", "proximity"),
    ("sensor", "proximity_raw"),
    ("sensor", "cpu_temp"),
    ("sensor", "ip_address"),
    ("text", "ha_url"),
    ("text", "ha_username"),
    ("text", "ha_password"),
    ("button", "ha_login"),
    ("button", "reload_kiosk"),
    ("button", "open_settings"),
    ("button", "reboot"),
    ("text", "audio_url"),
    ("switch", "audio_play"),
    ("number", "audio_volume"),
    ("switch", "audio_record"),
    ("sensor", "audio_record_url"),
    ("sensor", "audio_error"),
)


def retire_previous_device(client: mqtt.Client, current_id: str) -> None:
    try:
        previous = open(RETIRE_ID, encoding="ascii").read().strip()
    except OSError:
        return
    try:
        os.remove(RETIRE_ID)
    except OSError:
        pass
    if not previous or previous == current_id:
        return
    for comp, obj_id in RETIRE_OBJECTS:
        client.publish(
            f"homeassistant/{comp}/nspanel_linux_{previous}/{obj_id}/config",
            b"",
            retain=True,
        )
    client.publish(f"nspanel_linux/{previous}/availability", b"", retain=True)


def main() -> None:
    cfg = load_config()
    cfg, previous_id = assign_default_identity(cfg)
    if previous_id:
        store_identity(cfg, previous_id)
    host = str(cfg.get("mqtt_host", "")).strip()
    if not host:
        while True:
            time.sleep(60)

    panel_id = cfg.get("panel_id") or socket.gethostname().replace("-", "_")
    panel_name = cfg.get("panel_name") or "NSPanel Pro 86P"
    prox_wake = bool(cfg.get("proximity_wake", False))
    base = f"nspanel_linux/{panel_id}"
    bl = find_backlight()
    sensor = SensortekReader(int(cfg.get("i2c_bus", 2)))

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"nspanel-linux-{panel_id}")

    def publish_audio() -> None:
        if client.is_connected():
            client.publish(f"{base}/audio", json.dumps(audio.snapshot()), retain=True)

    audio = AudioService(publish_audio, read_wlan_ip)
    if cfg.get("mqtt_username"):
        client.username_pw_set(str(cfg["mqtt_username"]), str(cfg.get("mqtt_password", "")))
    client.will_set(f"{base}/availability", "offline", retain=True)

    last_near = False
    last_state_pub = 0.0

    def publish_config_state() -> None:
        c = load_config()
        payload = {
            "ha_url": str(c.get("ha_url") or ""),
            "ha_username": str(c.get("ha_username") or ""),
            # never publish real password to MQTT state
            "ha_password": "********" if c.get("ha_password") else "",
        }
        client.publish(f"{base}/config", json.dumps(payload), retain=True)

    def publish_state() -> None:
        nonlocal last_near, last_state_pub
        als, ps, near = sensor.read()
        if near and prox_wake and not get_screen_on(bl):
            set_screen_on(bl, True)
        payload = {
            "screen": "ON" if get_screen_on(bl) else "OFF",
            "brightness": get_brightness(bl),
            "cpu_temp": read_cpu_temp(),
            "ip": read_wlan_ip(),
            "illuminance": als,
            "proximity_raw": ps,
            "proximity": "ON" if near else "OFF",
        }
        client.publish(f"{base}/state", json.dumps(payload), retain=True)
        last_near = near
        last_state_pub = time.monotonic()

    def publish_discovery() -> None:
        c = load_config()
        name = c.get("panel_name") or panel_name
        pid = c.get("panel_id") or panel_id
        b = f"nspanel_linux/{pid}"
        dev = {
            "identifiers": [f"nspanel_linux_{pid}"],
            "name": name,
            "manufacturer": "Sonoff / homelab",
            "model": "NSPanel Pro 86P (Linux)",
            "sw_version": "5.10.252-nspanel-linux",
        }
        entities = [
            ("light", "display", {
                "name": "Экран",
                "schema": "json",
                "brightness": True,
                "brightness_scale": 255,
                "command_topic": f"{b}/cmd/display",
                "state_topic": f"{b}/display_state",
                "icon": "mdi:tablet-dashboard",
            }),
            ("number", "brightness", {
                "name": "Яркость экрана",
                "min": 1,
                "max": 255,
                "mode": "slider",
                "command_topic": f"{b}/cmd/brightness",
                "state_topic": f"{b}/state",
                "value_template": "{{ value_json.brightness }}",
                "icon": "mdi:brightness-6",
            }),
            ("sensor", "illuminance", {
                "name": "Освещённость",
                "device_class": "illuminance",
                "state_class": "measurement",
                "unit_of_measurement": "lx",
                "state_topic": f"{b}/state",
                "value_template": "{{ value_json.illuminance }}",
            }),
            ("binary_sensor", "proximity", {
                "name": "Приближение",
                "device_class": "occupancy",
                "state_topic": f"{b}/state",
                "value_template": "{{ value_json.proximity }}",
                "payload_on": "ON",
                "payload_off": "OFF",
            }),
            ("sensor", "proximity_raw", {
                "name": "Датчик приближения (raw)",
                "state_class": "measurement",
                "state_topic": f"{b}/state",
                "value_template": "{{ value_json.proximity_raw }}",
                "icon": "mdi:hand-wave",
            }),
            ("sensor", "cpu_temp", {
                "name": "Температура CPU",
                "device_class": "temperature",
                "state_class": "measurement",
                "unit_of_measurement": "°C",
                "state_topic": f"{b}/state",
                "value_template": "{{ value_json.cpu_temp }}",
            }),
            ("sensor", "ip_address", {
                "name": "IP адрес",
                "entity_category": "diagnostic",
                "state_topic": f"{b}/state",
                "value_template": "{{ value_json.ip }}",
                "icon": "mdi:ip-network",
            }),
            ("text", "ha_url", {
                "name": "HA URL",
                "command_topic": f"{b}/cmd/ha_url",
                "state_topic": f"{b}/config",
                "value_template": "{{ value_json.ha_url }}",
                "entity_category": "config",
                "mode": "text",
                "icon": "mdi:link-variant",
            }),
            ("text", "ha_username", {
                "name": "HA логин",
                "command_topic": f"{b}/cmd/ha_username",
                "state_topic": f"{b}/config",
                "value_template": "{{ value_json.ha_username }}",
                "entity_category": "config",
                "mode": "text",
                "icon": "mdi:account",
            }),
            ("text", "ha_password", {
                "name": "HA пароль",
                "command_topic": f"{b}/cmd/ha_password",
                "state_topic": f"{b}/config",
                "value_template": "{{ value_json.ha_password }}",
                "entity_category": "config",
                "mode": "password",
                "icon": "mdi:form-textbox-password",
            }),
            ("button", "ha_login", {
                "name": "Войти в HA",
                "command_topic": f"{b}/cmd/ha_login",
                "icon": "mdi:login",
            }),
            ("button", "reload_kiosk", {
                "name": "Обновить дашборд",
                "command_topic": f"{b}/cmd/reload",
                "icon": "mdi:refresh",
            }),
            ("button", "open_settings", {
                "name": "Открыть настройки",
                "command_topic": f"{b}/cmd/settings",
                "icon": "mdi:cog",
            }),
            ("button", "reboot", {
                "name": "Перезагрузить панель",
                "device_class": "restart",
                "command_topic": f"{b}/cmd/reboot",
            }),
            ("text", "audio_url", {
                "name": "Ссылка на звук",
                "command_topic": f"{b}/cmd/audio_url",
                "state_topic": f"{b}/audio",
                "value_template": "{{ value_json.url }}",
                "max": 255,
                "mode": "text",
                "icon": "mdi:link-variant",
            }),
            ("switch", "audio_play", {
                "name": "Воспроизведение",
                "command_topic": f"{b}/cmd/audio_play",
                "state_topic": f"{b}/audio",
                "value_template": "{{ value_json.play }}",
                "payload_on": "ON",
                "payload_off": "OFF",
                "icon": "mdi:play-pause",
            }),
            ("number", "audio_volume", {
                "name": "Громкость",
                "min": 0,
                "max": 100,
                "step": 1,
                "mode": "slider",
                "command_topic": f"{b}/cmd/audio_volume",
                "state_topic": f"{b}/audio",
                "value_template": "{{ value_json.volume }}",
                "unit_of_measurement": "%",
                "icon": "mdi:volume-high",
            }),
            ("switch", "audio_record", {
                "name": "Запись микрофона",
                "command_topic": f"{b}/cmd/audio_record",
                "state_topic": f"{b}/audio",
                "value_template": "{{ value_json.record }}",
                "payload_on": "ON",
                "payload_off": "OFF",
                "icon": "mdi:microphone",
            }),
            ("sensor", "audio_record_url", {
                "name": "Файл записи",
                "state_topic": f"{b}/audio",
                "value_template": "{{ value_json.record_url }}",
                "icon": "mdi:file-music",
            }),
        ]
        for comp, obj_id, spec in entities:
            msg = {
                "unique_id": f"nspanel_linux_{pid}_{obj_id}",
                "availability_topic": f"{b}/availability",
                "device": dev,
                **spec,
            }
            client.publish(
                f"homeassistant/{comp}/nspanel_linux_{pid}/{obj_id}/config",
                json.dumps(msg),
                retain=True,
            )

    def publish_display_light() -> None:
        client.publish(
            f"{base}/display_state",
            json.dumps({
                "state": "ON" if get_screen_on(bl) else "OFF",
                "brightness": get_brightness(bl),
            }),
            retain=True,
        )

    def on_connect(cli, userdata, flags, rc, properties=None) -> None:
        cli.publish(f"{base}/availability", "online", retain=True)
        cli.subscribe(f"{base}/cmd/#")
        retire_previous_device(cli, panel_id)
        publish_discovery()
        # Drop entities that are no longer advertised.
        for comp, obj_id in (("switch", "screen"), ("sensor", "audio_error")):
            cli.publish(
                f"homeassistant/{comp}/nspanel_linux_{panel_id}/{obj_id}/config",
                b"",
                retain=True,
            )
        publish_state()
        publish_config_state()
        publish_display_light()
        publish_audio()

    def on_message(cli, userdata, msg) -> None:
        topic = msg.topic.rsplit("/", 1)[-1]
        val = msg.payload.decode("utf-8", errors="ignore").strip()
        if topic == "display":
            try:
                data = json.loads(val)
                if "brightness" in data:
                    set_brightness(bl, int(data["brightness"]))
                if "state" in data:
                    set_screen_on(bl, str(data["state"]).upper() == "ON")
            except Exception:
                pass
            publish_state()
            publish_display_light()
        elif topic == "brightness":
            set_brightness(bl, int(float(val)))
            if not get_screen_on(bl):
                set_screen_on(bl, True)
            publish_state()
            publish_display_light()
        elif topic == "ha_url":
            if val:
                save_config({"ha_url": val})
                publish_config_state()
                restart_kiosk()
        elif topic == "ha_username":
            save_config({"ha_username": val})
            publish_config_state()
        elif topic == "ha_password":
            if val in ("********", "••••••••"):
                return
            save_config({"ha_password": val})
            publish_config_state()
        elif topic == "ha_login":
            subprocess.Popen([
                "/usr/bin/python3", "-c",
                "from importlib.machinery import SourceFileLoader; "
                "m=SourceFileLoader('nspanel_mqttd','/usr/local/bin/nspanel-mqttd.py').load_module(); "
                "m.run_ha_login()",
            ])
        elif topic == "reload":
            restart_kiosk()
        elif topic == "settings":
            subprocess.Popen([
                "/bin/sh", "-c",
                "systemctl stop nspanel-kiosk.service; "
                "/usr/bin/python3 /usr/local/bin/nspanel-osd.py 'SETTINGS' 'OPENING SETUP WIZARD...' --progress 40 --accent amber; "
                "sleep 0.3; "
                "/usr/bin/python3 /usr/local/bin/nspanel-setup.py --ui; "
                "systemctl start nspanel-kiosk.service",
            ])
        elif topic == "reboot":
            cli.publish(f"{base}/availability", "offline", retain=True)
            subprocess.Popen(["/usr/local/sbin/nspanel-reboot.sh"])
        elif topic == "audio_url":
            audio.set_url(val)
        elif topic == "audio_play":
            audio.set_play(val.upper() == "ON")
        elif topic == "audio_volume":
            try:
                audio.set_volume(int(float(val)))
            except ValueError:
                pass
        elif topic == "audio_record":
            audio.set_record(val.upper() == "ON")

    client.on_connect = on_connect
    client.on_message = on_message
    client.connect_async(host, int(cfg.get("mqtt_port", 1883)), 60)
    client.loop_start()

    while True:
        if client.is_connected():
            als, ps, near = sensor.read()
            now = time.monotonic()
            if near != last_near or (now - last_state_pub) >= 10.0:
                publish_state()
                publish_display_light()
        time.sleep(0.5)


if __name__ == "__main__":
    main()
