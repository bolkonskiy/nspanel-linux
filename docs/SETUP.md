# Set up the panel

Tap **SETTINGS** during the boot countdown. The wizard also opens if networking or the dashboard URL is missing.

1. Choose **PANEL NAME** and give each panel a unique name. The name is used for the hostname and MQTT discovery.
2. Open **ROOT PASS** and set a unique root password before joining a network. The development default is `toor`.
3. Open **WI-FI**, choose your network and enter its passphrase.
4. Open **HA URL** and enter your dashboard URL, for example `https://ha.example.org/lovelace/wall`.
5. If you use MQTT, enable the MQTT integration in Home Assistant and enter the broker host, port and credentials under **MQTT**. Use an account scoped to the panel's topics and discovery.
6. Tap **START PANEL**. Complete Home Assistant sign-in on the dashboard. Use an account dedicated to the panel.

The panel keeps settings, browser session data, and SSH host keys under `/data`. USB networking uses panel address `172.16.42.2`.

## MQTT and audio

The device publishes Home Assistant discovery and uses `nspanel_linux/<panel_id>` for its state and command topics. Available entities include display power and brightness, illuminance, proximity, CPU temperature, IP address, reload, settings, reboot, audio playback and microphone recording.

MQTT uses an unencrypted connection in this build. Use a trusted network and restrict command topic access. Keep Home Assistant passwords out of MQTT commands and retained messages. Audio recordings can be retrieved over unauthenticated HTTP at `http://<panel-ip>:8090/last.wav` while the recording server is active. Restrict access to the panel and keep sensitive audio off that endpoint.
