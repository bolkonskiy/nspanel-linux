"""Speaker playback and microphone capture for the NSPanel Pro 86P.

The RK809 card is one simple-audio-card. Playback is I2S, hw:0,0.
The 86P microphone is PDM SDI1 on the second PCM. A four-channel
capture is two slots per line: 0 and 1 are the empty SDI0, 2 and 3 are
the mic. Stereo capture enables only SDI0: one click, then zeros.

aplay on this image plays WAV. There is no mp3 decoder.
Recordings are served as http://<panel>:8090/last.wav
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

AUDIO_DIR = "/data/audio"
STATE_PATH = "/data/etc/audio.json"
PLAY_PATH = os.path.join(AUDIO_DIR, "current.wav")
PLAY_URL_PATH = os.path.join(AUDIO_DIR, "current.url")
RECORD_PATH = os.path.join(AUDIO_DIR, "last.wav")
RECORD_PART = os.path.join(AUDIO_DIR, "last.part.wav")
HTTP_PORT = 8090
MAX_DOWNLOAD = 20 * 1024 * 1024
MAX_RECORD_S = 900
CARD = "0"


def _run(args: list[str]) -> None:
    subprocess.run(args, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _dac_raw(volume: int) -> int:
    # amixer rejects "100%". Raw 253, 254 and 255 are rejected too
    # ("Invalid command"), and the driver returns EINVAL for them.
    # 252 is the loudest value that sticks, about -2 dB.
    # 0 mutes. 1..100 lands on 228..252, about -11 dB .. -2 dB.
    # A wider map left the slider at 100 writing 255, which was ignored,
    # so the speaker stayed at the previous level around -25 dB.
    volume = max(0, min(100, int(volume)))
    if volume <= 0:
        return 0
    return min(252, 228 + round(24 * volume / 100))


def _mixer_playback(volume: int) -> None:
    _run(["amixer", "-q", "-c", CARD, "cset", "name=Playback Path", "SPK"])
    _run(["amixer", "-q", "-c", CARD, "set", "Speaker", "on"])
    _run(["amixer", "-q", "-c", CARD, "set", "DAC", str(_dac_raw(volume))])


def _amp_off() -> None:
    # SPK with no PCM leaves the RK809 class-D biased, and the speaker hisses.
    # Closing aplay drops that bias, which is why the hiss stops after a clip.
    # Idle, including the moment mqttd starts, stays OFF.
    _run(["amixer", "-q", "-c", CARD, "cset", "name=Playback Path", "OFF"])


def _cached_wav(url: str) -> bool:
    try:
        saved = open(PLAY_URL_PATH, "r", encoding="utf-8").read().strip()
    except OSError:
        return False
    if saved != url or not os.path.isfile(PLAY_PATH) or os.path.getsize(PLAY_PATH) <= 44:
        return False
    try:
        with open(PLAY_PATH, "rb") as fh:
            return _is_wav(fh.read(12))
    except OSError:
        return False


def _pdm_pcm() -> str | None:
    # dai-link@0 is the speaker. dai-link@1 is the PDM mic on the same card.
    try:
        lines = open("/proc/asound/pcm", encoding="utf-8").read().splitlines()
    except OSError:
        return None
    for line in lines:
        head = line.split(":", 1)[0].strip()
        if "-" not in head:
            continue
        card, dev = head.split("-", 1)
        if card.isdigit() and dev.isdigit() and int(card) == 0 and int(dev) != 0:
            return f"hw:{int(card)},{int(dev)}"
    return None


def _pdm_on() -> None:
    # PDM_EN comes up with Main Mic. SDI1 stays zero without it.
    # The class-D amp, left on Playback Path SPK, dumps hiss into the
    # empty SDI0 slot. With the path off that slot sits near 16 and the
    # mic on SDI1 is the only thing left in the file.
    _run(["amixer", "-q", "-c", CARD, "cset", "name=Capture MIC Path", "Main Mic"])
    _run(["amixer", "-q", "-c", CARD, "cset", "name=Playback Path", "OFF"])


def _pdm_off() -> None:
    _run(["amixer", "-q", "-c", CARD, "cset", "name=Capture MIC Path", "MIC OFF"])
    _amp_off()


def _write_mono(src: str, dst: str, keep: int = 2) -> bool:
    """Keep SDI1. Slots 0 and 1 are the empty SDI0; the mic is slot 2."""
    try:
        blob = open(src, "rb").read()
    except OSError:
        return False
    if len(blob) < 44 or blob[:4] != b"RIFF" or blob[8:12] != b"WAVE":
        return False
    channels = int.from_bytes(blob[22:24], "little")
    rate = int.from_bytes(blob[24:28], "little") or 48000
    bits = int.from_bytes(blob[34:36], "little")
    pcm = blob[44:]
    if channels > 2:
        keep = 2
    elif keep >= channels:
        keep = 0
    if bits != 16 or channels < 1 or keep < 0 or keep >= channels or not pcm:
        return False
    if channels > 1:
        frame = channels * 2
        frames = len(pcm) // frame
        picked = bytearray(frames * 2)
        for i in range(frames):
            off = i * frame + keep * 2
            picked[i * 2:i * 2 + 2] = pcm[off:off + 2]
        pcm = bytes(picked)
    pcm = _boost(pcm, rate)
    data_len = len(pcm) - (len(pcm) % 2)
    pcm = pcm[:data_len]
    header = struct_wav(rate, data_len)
    tmp = dst + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(header)
        fh.write(pcm)
    os.replace(tmp, dst)
    return True


def _boost(pcm: bytes, rate: int) -> bytes:
    """Speech on SDI1 is about −56 dBFS. Raise it, but stop at 24×."""
    import array
    import math
    samples = array.array("h")
    samples.frombytes(pcm[:len(pcm) - (len(pcm) % 2)])
    if len(samples) < 2:
        return pcm
    start = min(len(samples) - 1, max(0, rate // 10))
    acc = 0
    count = 0
    for value in samples[start:]:
        acc += value * value
        count += 1
    rms = math.sqrt(acc / count) if count else 0.0
    if rms < 1.0 or rms >= 2000.0:
        return samples.tobytes()
    gain = min(24.0, 2500.0 / rms)
    if gain <= 1.05:
        return samples.tobytes()
    out = array.array("h", (
        32767 if value * gain > 32767 else
        -32768 if value * gain < -32768 else
        int(value * gain)
        for value in samples
    ))
    return out.tobytes()


def struct_wav(rate: int, data_len: int) -> bytes:
    import struct
    return struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + data_len, b"WAVE",
        b"fmt ", 16, 1, 1, rate, rate * 2, 2, 16,
        b"data", data_len,
    )


def _is_wav(header: bytes) -> bool:
    return len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WAVE"


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path.split("?", 1)[0] != "/last.wav":
            self.send_error(404)
            return
        if not os.path.isfile(RECORD_PATH):
            self.send_error(404)
            return
        size = os.path.getsize(RECORD_PATH)
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        with open(RECORD_PATH, "rb") as fh:
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    break

    def log_message(self, fmt: str, *args) -> None:
        return


class AudioService:
    def __init__(self, on_change, ip_of) -> None:
        self._on_change = on_change
        self._ip_of = ip_of
        self._lock = threading.RLock()
        self.url = ""
        self.volume = 40
        self.error = ""
        self.record_bytes = os.path.getsize(RECORD_PATH) if os.path.isfile(RECORD_PATH) else 0
        self.record_stamp = int(os.path.getmtime(RECORD_PATH)) if os.path.isfile(RECORD_PATH) else 0
        self._play: subprocess.Popen | None = None
        self._rec: subprocess.Popen | None = None
        self._play_token = 0
        self._play_wanted = False
        self._rec_started = 0.0
        os.makedirs(AUDIO_DIR, exist_ok=True)
        os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
        self._load()
        _amp_off()
        try:
            self._httpd = ThreadingHTTPServer(("0.0.0.0", HTTP_PORT), _Handler)
            self._httpd.daemon_threads = True
            threading.Thread(target=self._httpd.serve_forever, name="audio-http", daemon=True).start()
        except OSError as exc:
            self._httpd = None
            self.error = f"http {HTTP_PORT}: {exc}"
        threading.Thread(target=self._watch, name="audio-watch", daemon=True).start()

    def _load(self) -> None:
        try:
            with open(STATE_PATH, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self.url = str(data.get("url") or "")
            self.volume = max(0, min(100, int(data.get("volume", 40))))
        except (OSError, ValueError, TypeError):
            pass

    def _save(self) -> None:
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"url": self.url, "volume": self.volume}, fh)
            fh.write("\n")
        os.replace(tmp, STATE_PATH)

    def snapshot(self) -> dict:
        with self._lock:
            playing = self._play_wanted
            recording = self._rec is not None and self._rec.poll() is None
            ip = self._ip_of() or "0.0.0.0"
            return {
                "url": self.url,
                "play": "ON" if playing else "OFF",
                "volume": self.volume,
                "record": "ON" if recording else "OFF",
                "record_url": f"http://{ip}:{HTTP_PORT}/last.wav?v={self.record_stamp}",
                "record_bytes": self.record_bytes,
                "error": self.error,
            }

    def _changed(self) -> None:
        try:
            self._on_change()
        except Exception:
            pass

    def set_url(self, url: str) -> None:
        url = url.strip()
        if url and not (url.startswith("http://") or url.startswith("https://")):
            with self._lock:
                self.error = "ссылка должна быть http или https"
            self._changed()
            return
        if len(url) > 255:
            with self._lock:
                self.error = "ссылка длиннее 255 символов, Home Assistant длиннее не принимает"
            self._changed()
            return
        with self._lock:
            self.url = url
            self.error = ""
            self._save()
        self._changed()

    def set_volume(self, volume: int) -> None:
        volume = max(0, min(100, int(volume)))
        with self._lock:
            self.volume = volume
            self._save()
            playing = self._play is not None and self._play.poll() is None
            recording = self._rec is not None and self._rec.poll() is None
        if playing and not recording:
            _mixer_playback(volume)
        self._changed()

    def set_play(self, on: bool) -> None:
        self._stop_play()
        if not on:
            self._changed()
            return
        with self._lock:
            if not self.url:
                self.error = "нет ссылки"
                self._play_wanted = False
                self._changed()
                return
            self._play_token += 1
            token = self._play_token
            url = self.url
            self.error = ""
            self._play_wanted = True
        threading.Thread(target=self._play_job, args=(token, url), name="audio-play", daemon=True).start()
        self._changed()

    def set_record(self, on: bool) -> None:
        if not on:
            self._stop_record()
            self._changed()
            return
        self._stop_record()
        pcm = _pdm_pcm()
        if not pcm:
            with self._lock:
                self.error = "микрофон не поднялся"
            self._changed()
            return
        _pdm_on()
        try:
            err = open(os.path.join(AUDIO_DIR, "arecord.err"), "wb")
            try:
                proc = subprocess.Popen(
                    [
                        "arecord", "-D", pcm,
                        "-f", "S16_LE", "-c", "4", "-r", "48000",
                        RECORD_PART,
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=err,
                )
            finally:
                err.close()
        except OSError as exc:
            _pdm_off()
            with self._lock:
                self.error = f"запись не стартовала: {exc}"
            self._changed()
            return
        with self._lock:
            self._rec = proc
            self._rec_started = time.monotonic()
            self.error = ""
        self._changed()

    def _stop_play(self) -> None:
        with self._lock:
            self._play_token += 1
            self._play_wanted = False
            proc = self._play
            self._play = None
        if proc is not None and proc.poll() is None:
            proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
        _amp_off()

    def _stop_record(self) -> None:
        with self._lock:
            proc = self._rec
            self._rec = None
        self._finish_record(proc)

    def _finish_record(self, proc: subprocess.Popen | None) -> None:
        _pdm_off()
        if proc is not None and proc.poll() is None:
            proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
        if not os.path.isfile(RECORD_PART) or os.path.getsize(RECORD_PART) <= 44:
            code = proc.returncode if proc is not None else None
            if code not in (0, None, -2, -15):
                note = ""
                try:
                    note = open(os.path.join(AUDIO_DIR, "arecord.err"), encoding="utf-8", errors="replace").read().strip()
                except OSError:
                    note = ""
                with self._lock:
                    self.error = (note or "запись пустая")[:180]
            return
        if not _write_mono(RECORD_PART, RECORD_PATH):
            with self._lock:
                self.error = "запись не собралась"
            return
        with self._lock:
            self.record_bytes = os.path.getsize(RECORD_PATH)
            self.record_stamp = int(os.path.getmtime(RECORD_PATH))
            self.error = ""

    def _fail_play(self, token: int, message: str) -> None:
        with self._lock:
            if token != self._play_token:
                return
            self._play_wanted = False
            self.error = message
        self._changed()

    def _play_job(self, token: int, url: str) -> None:
        if not _cached_wav(url):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "nspanel-audio"})
                with urllib.request.urlopen(req, timeout=20) as resp:
                    blob = resp.read(MAX_DOWNLOAD + 1)
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
                self._fail_play(token, f"не скачалось: {reason}")
                return
            with self._lock:
                if token != self._play_token:
                    return
            if len(blob) > MAX_DOWNLOAD:
                self._fail_play(token, "файл больше 20 МБ")
                return
            if not _is_wav(blob[:12]):
                self._fail_play(token, "нужен WAV, в образе нет mp3")
                return
            tmp = PLAY_PATH + ".tmp"
            with open(tmp, "wb") as fh:
                fh.write(blob)
            os.replace(tmp, PLAY_PATH)
            with open(PLAY_URL_PATH, "w", encoding="utf-8") as fh:
                fh.write(url)
        with self._lock:
            if token != self._play_token:
                return
            volume = self.volume
        _mixer_playback(volume)
        proc = subprocess.Popen(
            ["aplay", "-D", f"hw:{CARD},0", "-q", PLAY_PATH],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        with self._lock:
            if token != self._play_token:
                proc.send_signal(signal.SIGINT)
                _amp_off()
                return
            self._play = proc
            self.error = ""
        self._changed()

    def _watch(self) -> None:
        last = None
        while True:
            time.sleep(0.4)
            changed = False
            overdue = None
            done = None
            quiet = False
            with self._lock:
                if self._play is not None and self._play.poll() is not None:
                    code = self._play.returncode
                    self._play = None
                    self._play_wanted = False
                    if code not in (0, None) and code > 0:
                        self.error = f"aplay завершился с кодом {code}"
                    changed = True
                    quiet = True
                if self._rec is not None and self._rec.poll() is not None:
                    done = self._rec
                    self._rec = None
                    changed = True
                elif self._rec is not None and (time.monotonic() - self._rec_started) > MAX_RECORD_S:
                    overdue = self._rec
                    self._rec = None
                    changed = True
            if quiet:
                _amp_off()
            if done is not None:
                self._finish_record(done)
            if overdue is not None:
                self._finish_record(overdue)
                with self._lock:
                    self.error = "запись обрезана на 15 минутах"
            snap = json.dumps(self.snapshot(), sort_keys=True)
            if changed or snap != last:
                last = snap
                self._changed()
