# MQTT reference

Set the broker and a unique panel name in [SETUP](SETUP.md). The firmware publishes Home Assistant discovery. MQTT is optional for browser kiosk use.

For a panel ID of `entry_panel`, the base topic is `nspanel_linux/entry_panel`. Substitute your own device's ID.

| Suffix under the base topic | What it contains |
| --- | --- |
| `availability` | `online` or `offline` |
| `state` | Display status, brightness, illuminance, proximity, CPU temperature and IP |
| `display_state` | Display light state |
| `config` | Dashboard URL, Home Assistant username and a masked password indicator |
| `audio` | Playback and recording state |

| Command suffix | Example payload |
| --- | --- |
| `cmd/display` | `{"state":"ON","brightness":128}` |
| `cmd/brightness` | `128` |
| `cmd/reload`, `cmd/settings`, `cmd/reboot` | `PRESS` |
| `cmd/audio_url` | `https://audio.example.org/chime.wav` |
| `cmd/audio_play`, `cmd/audio_record` | `ON` or `OFF` |
| `cmd/audio_volume` | `35` |

Restrict publishing to command topics and keep commands non-retained. The broker and its retained state can reveal the panel's name, IP, dashboard URL and Home Assistant username. Keep the broker on a trusted network and sign into Home Assistant directly in the kiosk. Avoid sending Home Assistant credentials over this MQTT connection. Recording URLs use an unauthenticated HTTP endpoint on the panel.

The implementation and discovery payloads are in [nspanel-mqttd.py](../buildroot-external/overlay/usr/local/bin/nspanel-mqttd.py).
