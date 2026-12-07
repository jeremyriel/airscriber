"""Synthetic demo mode: python -m airscriber --demo

Everything the demo shows is generated on this computer. It uses no radio, no sound card and no live
flight data.

Audio:   scripted O'Hare Tower exchanges are spoken by the operating system's text-to-speech voice
         (Windows System.Speech, macOS `say`, or espeak on Linux). Each line is then passed through a radio
         effect: speech band-pass, light hiss, soft clipping and a squelch tail. The clips feed the real
         squelch detector and the real transcription pipeline, so the transcripts are genuine Whisper output.
Traffic: fictional flights fly simple approach, departure and overflight paths around KORD. They are
         served through the same ADS-B code path as live data via an in-process mock HTTP transport.
         Flight numbers, hex codes and registrations are invented for the demo.
Data:    the demo keeps its own data folder (data-demo/) and never touches a real station's library.
"""
from __future__ import annotations

import logging
import math
import platform
import queue
import random
import shutil
import subprocess
import threading
import time
from pathlib import Path

import httpx
import numpy as np
import soundfile as sf
from scipy.signal import butter, resample_poly, sosfilt, sosfilt_zi

from .audio import CLIP_LEVEL, TARGET_SR, Segment, SquelchDetector, db

log = logging.getLogger("demo")

SEED = 1203
FIELD = (41.9769, -87.9081)            # KORD airport reference point (FAA)
CYCLE_S = 900.0                        # traffic pattern repeats every 15 minutes

# ------------------------------------------------------------------ fictional traffic
# role: "arr" flies a straight-in final from the east, "dep" climbs out to the west, "over" crosses at altitude.
# lat_off shifts the path north or south of the field reference point to sit on a runway centerline.
TRAFFIC = [
    {"hex": "ad01a2", "flight": "UAL1482", "r": "N37482", "t": "B738", "role": "arr", "lat_off": 0.0070, "t0": 0},
    {"hex": "ad02b3", "flight": "AAL2207", "r": "N922AN", "t": "A321", "role": "arr", "lat_off": -0.0120, "t0": 140},
    {"hex": "ad03c4", "flight": "DAL961", "r": "N361DX", "t": "A320", "role": "dep", "lat_off": 0.0150, "t0": 60},
    {"hex": "ad04d5", "flight": "SKW5634", "r": "N634SY", "t": "E75L", "role": "arr", "lat_off": 0.0070, "t0": 280},
    {"hex": "ad05e6", "flight": "ENY3529", "r": "N529NN", "t": "E170", "role": "dep", "lat_off": -0.0050, "t0": 330},
    {"hex": "ad06f7", "flight": "JBU1127", "r": "N1127J", "t": "A320", "role": "arr", "lat_off": -0.0030, "t0": 420},
    {"hex": "ad07a8", "flight": "FDX1219", "r": "N219FE", "t": "B77L", "role": "arr", "lat_off": -0.0120, "t0": 560},
    {"hex": "ad08b9", "flight": "UAL227", "r": "N27227", "t": "B789", "role": "dep", "lat_off": 0.0150, "t0": 610},
    {"hex": "ad09ca", "flight": "ASA318", "r": "N318AS", "t": "B39M", "role": "over", "lat_off": 0.0, "t0": 100},
    {"hex": "ad0adb", "flight": "N345CP", "r": "N345CP", "t": "C182", "role": "ga", "lat_off": 0.0, "t0": 0},
    {"hex": "ad0bec", "flight": "AAL1031", "r": "N131AN", "t": "B738", "role": "arr", "lat_off": 0.0070, "t0": 700},
    {"hex": "ad0cfd", "flight": "FFT2216", "r": "N216FR", "t": "A20N", "role": "over", "lat_off": 0.0, "t0": 520},
]

NM_LAT = 1 / 60.0


def _offset(lat, lon, north_nm, east_nm):
    return lat + north_nm * NM_LAT, lon + east_nm * NM_LAT / math.cos(math.radians(lat))


def parked(ac: dict) -> dict:
    """Ground position near the terminal core, reported the way ADS-B feeds report taxiing aircraft."""
    k = int(ac["hex"], 16)
    lat, lon = _offset(FIELD[0], FIELD[1], ((k % 7) - 3) * 0.12, ((k // 7 % 7) - 3) * 0.12)
    return {"lat": lat, "lon": lon, "alt_baro": "ground", "gs": 8 + k % 9, "track": float(k % 360)}


def position(ac: dict, t: float) -> dict | None:
    """Where a fictional aircraft is at t seconds into the cycle. Airliners park at the terminal between flights."""
    lat0, lon0 = FIELD[0] + ac["lat_off"], FIELD[1]
    dt = (t - ac["t0"]) % CYCLE_S
    if ac["role"] == "arr":                           # 20 NM final at 140 kt, 3 degree glidepath
        dur = 20 / 140 * 3600
        if dt > dur:
            return parked(ac)
        d = 20 * (1 - dt / dur)
        lat, lon = _offset(lat0, lon0 + 0.012, 0, d)
        return {"lat": lat, "lon": lon, "alt_baro": int(200 + d * 318), "gs": 140 + int(d * 4), "track": 270.0}
    if ac["role"] == "dep":                           # climb west then turn northwest
        dur = 360
        if dt > dur:
            return parked(ac)
        d = dt / dur * 22
        north = max(0.0, d - 6) * 0.55
        lat, lon = _offset(lat0, lon0 - 0.010, north, -min(d, 6) - max(0.0, d - 6) * 0.83)
        return {"lat": lat, "lon": lon, "alt_baro": int(800 + d * 700), "gs": 170 + int(d * 9),
                "track": 270.0 if d < 6 else 304.0}
    if ac["role"] == "over":                          # southwest to northeast at cruise altitude
        dur = 600
        if dt > dur:
            return None
        f = dt / dur
        lat, lon = _offset(FIELD[0], FIELD[1] + 0.25, -24 + 48 * f, -24 + 48 * f)
        return {"lat": lat, "lon": lon, "alt_baro": 35000, "gs": 455, "track": 45.0}
    # "ga": a slow orbit over the lakefront, south of the Class B core
    a = 2 * math.pi * (t % 480) / 480
    lat, lon = _offset(41.88, -87.61, 3 * math.sin(a), 3 * math.cos(a))
    return {"lat": lat, "lon": lon, "alt_baro": 1700, "gs": 105, "track": (math.degrees(a) + 180) % 360}


def snapshot(t: float) -> list[dict]:
    out = []
    for ac in TRAFFIC:
        p = position(ac, t)
        if p:
            out.append({"hex": ac["hex"], "flight": ac["flight"].ljust(8), "r": ac["r"], "t": ac["t"],
                        "seen": 0.4, "seen_pos": 0.6, "squawk": f"{(int(ac['hex'], 16) % 7000) + 1000:04d}", **p})
    return out


ROUTES = {
    "UAL1482": ("KDEN", "Denver International", "KORD"), "AAL2207": ("KDFW", "Dallas/Fort Worth International", "KORD"),
    "DAL961": ("KORD", "Chicago O'Hare International", "KATL"), "SKW5634": ("KMSP", "Minneapolis-St Paul International", "KORD"),
    "ENY3529": ("KORD", "Chicago O'Hare International", "KCLE"), "JBU1127": ("KBOS", "Boston Logan International", "KORD"),
    "FDX1219": ("KMEM", "Memphis International", "KORD"), "UAL227": ("KORD", "Chicago O'Hare International", "KSFO"),
    "AAL1031": ("KLGA", "LaGuardia", "KORD"),
}


def transport(clock) -> httpx.MockTransport:
    """Answers the flight tracker's HTTP calls with fictional data. Nothing leaves this computer."""
    started = time.monotonic()

    def handler(req: httpx.Request) -> httpx.Response:
        host, path = req.url.host, req.url.path
        if "adsbdb" in host:
            hex_ = path.rsplit("/", 1)[-1].lower()
            ac = next((a for a in TRAFFIC if a["hex"] == hex_), None)
            if not ac:
                return httpx.Response(404, json={"response": "unknown aircraft"})
            rt = ROUTES.get(ac["flight"])
            resp = {"aircraft": {"registration": ac["r"], "icao_type": ac["t"], "type": f"{ac['t']} (demo)",
                                 "manufacturer": "Demo data", "registered_owner": "Fictional operator (demo data)",
                                 "url_photo": None, "url_photo_thumbnail": None}}
            if rt:
                resp["flightroute"] = {"airline": {"name": "Demo Air Lines"},
                                       "origin": {"icao_code": rt[0], "name": rt[1], "municipality": None},
                                       "destination": {"icao_code": rt[2], "name": "", "municipality": None}}
            return httpx.Response(200, json={"response": resp})
        if "hexdb" in host:
            return httpx.Response(200, json={"RegisteredOwners": "Fictional operator (demo data)"})
        t = time.monotonic() - started
        return httpx.Response(200, json={"ac": snapshot(t), "now": clock.epoch_ms()})

    return httpx.MockTransport(handler)


# ------------------------------------------------------------------ scripted radio exchanges
# (speaker, text). Speaker "T" is the tower controller. Any other key names a pilot voice.
SCRIPT = [
    [("P1", "O'Hare tower, United fourteen eighty two, six mile final runway two eight center."),
     ("T", "United fourteen eighty two, O'Hare tower, runway two eight center, cleared to land, wind two seven zero at one two."),
     ("P1", "Cleared to land two eight center, United fourteen eighty two.")],
    [("T", "Delta nine sixty one, runway two eight right at Mike five, line up and wait."),
     ("P2", "Line up and wait two eight right, Delta nine sixty one.")],
    [("P3", "Tower, American twenty two zero seven, with you on the ILS two seven left."),
     ("T", "American twenty two zero seven, O'Hare tower, runway two seven left, cleared to land."),
     ("P3", "Cleared to land two seven left, American twenty two zero seven.")],
    [("T", "Delta nine sixty one, fly heading two seven zero, runway two eight right, cleared for takeoff."),
     ("P2", "Heading two seven zero, cleared for takeoff two eight right, Delta nine sixty one.")],
    [("NOISE", "")],
    [("T", "Skywest fifty six thirty four, reduce speed to one seven zero, number two behind the seven thirty seven."),
     ("P4", "One seven zero, Skywest fifty six thirty four.")],
    [("T", "Envoy thirty five twenty nine, runway two two left, cleared for takeoff, turn right heading three three zero."),
     ("P1", "Cleared for takeoff two two left, right three three zero, Envoy thirty five twenty nine.")],
    [("P4", "O'Hare tower, JetBlue eleven twenty seven, ten mile final two seven right."),
     ("T", "JetBlue eleven twenty seven, O'Hare tower, continue runway two seven right, wind two eight zero at one four.")],
    [("T", "FedEx twelve nineteen heavy, runway two seven left, cleared to land, caution wake turbulence."),
     ("P3", "Cleared to land two seven left, FedEx twelve nineteen heavy.")],
    [("T", "United fourteen eighty two, turn left at the next high speed, contact ground point seven five."),
     ("P1", "Left at the high speed, ground point seven five, United fourteen eighty two.")],
    [("T", "Delta nine sixty one, contact departure, good day."),
     ("P2", "Departure, Delta nine sixty one, good day.")],
    [("T", "United two twenty seven, runway two eight right, cleared for takeoff."),
     ("P4", "Cleared for takeoff two eight right, United two twenty seven.")],
]

# Windows voice name, SSML rate, SSML pitch. macOS and espeak map these to their own voices.
VOICES = {"T": ("Microsoft Zira Desktop", "+5%", "+0%"), "P1": ("Microsoft David Desktop", "+12%", "+0%"),
          "P2": ("Microsoft David Desktop", "+4%", "-12%"), "P3": ("Microsoft Zira Desktop", "+15%", "-18%"),
          "P4": ("Microsoft David Desktop", "+18%", "+14%")}
MAC_VOICES = {"T": "Samantha", "P1": "Daniel", "P2": "Fred", "P3": "Karen", "P4": "Moira"}   # ship with macOS


def _lines() -> list[tuple[str, str, str]]:
    out = []
    for ei, ex in enumerate(SCRIPT):
        for li, (spk, text) in enumerate(ex):
            if spk != "NOISE":
                out.append((f"e{ei:02d}_{li}", spk, text))
    return out


def _render_windows(todo, cache: Path) -> None:
    def esc(s):
        return s.replace("&", "&amp;").replace("<", "&lt;").replace("'", "&apos;")
    parts = ["Add-Type -AssemblyName System.Speech", "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer"]
    for key, spk, text in todo:
        voice, rate, pitch = VOICES.get(spk, VOICES["P1"])
        ssml = (f"<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='en-US'>"
                f"<voice name='{voice}'><prosody rate='{rate}' pitch='{pitch}'>{esc(text)}</prosody></voice></speak>")
        out = str(cache / f"{key}.wav").replace("'", "''")
        parts += [f"$s.SetOutputToWaveFile('{out}')", f"$s.SpeakSsml('{ssml.replace(chr(39), chr(39) * 2)}')"]
    parts += ["$s.SetOutputToNull()", "$s.Dispose()"]
    script = cache / "render.ps1"
    script.write_text("\n".join(parts), encoding="utf-8-sig")
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)], check=True,
                   capture_output=True, timeout=600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _render_other(todo, cache: Path) -> None:
    sysname = platform.system()
    for key, spk, text in todo:
        out = cache / f"{key}.wav"
        if sysname == "Darwin":
            aiff = cache / f"{key}.aiff"
            try:
                subprocess.run(["say", "-v", MAC_VOICES.get(spk, "Samantha"), "-r", "200", "-o", str(aiff), text],
                               check=True, capture_output=True)
            except subprocess.CalledProcessError:                 # voice missing: use the system voice
                subprocess.run(["say", "-r", "200", "-o", str(aiff), text], check=True)
            data, sr = sf.read(str(aiff))
            sf.write(str(out), data, sr)
            aiff.unlink(missing_ok=True)
        else:
            exe = shutil.which("espeak-ng") or shutil.which("espeak")
            if not exe:
                raise RuntimeError("No text-to-speech engine found. Install espeak-ng to run the demo on Linux.")
            pitch = {"T": "55", "P1": "40", "P2": "30", "P3": "60", "P4": "45"}.get(spk, "45")
            subprocess.run([exe, "-v", "en-us", "-s", "175", "-p", pitch, "-w", str(out), text], check=True)


def render_clips(cache: Path) -> dict[str, np.ndarray]:
    """Speak every script line once and cache the WAVs. Returns radio-processed 16 kHz clips by key."""
    cache.mkdir(parents=True, exist_ok=True)
    lines = _lines()
    todo = [ln for ln in lines if not (cache / f"{ln[0]}.wav").exists()]
    if todo:
        log.info("Demo: rendering %d voice lines with the system text-to-speech engine", len(todo))
        (_render_windows if platform.system() == "Windows" else _render_other)(todo, cache)
    rng = np.random.default_rng(SEED)
    clips = {}
    for key, spk, _ in lines:
        data, sr = sf.read(str(cache / f"{key}.wav"), dtype="float32", always_2d=True)
        a = data[:, 0]
        if sr != TARGET_SR:
            g = math.gcd(sr, TARGET_SR)
            a = resample_poly(a, TARGET_SR // g, sr // g).astype(np.float32)
        clips[key] = radio_effect(a, rng, harsh=spk != "T")
    return clips


def radio_effect(a: np.ndarray, rng, harsh: bool = False) -> np.ndarray:
    """Make clean TTS sound like AM airband audio: band-limit, compress, add hiss and a squelch tail."""
    a = np.trim_zeros(a, "fb") if np.any(a) else a
    a = a / (np.abs(a).max() + 1e-9)
    sos = butter(4, [350, 2800 if harsh else 3200], btype="bandpass", fs=TARGET_SR, output="sos")
    a = sosfilt(sos, a)
    a = np.tanh(a * (2.6 if harsh else 1.8)) / np.tanh(2.6 if harsh else 1.8)          # soft clipping
    hiss = rng.standard_normal(len(a)) * (0.05 if harsh else 0.03)
    hiss = sosfilt(butter(2, [300, 3400], btype="bandpass", fs=TARGET_SR, output="sos"), hiss)
    lead = rng.standard_normal(int(0.08 * TARGET_SR)) * 0.10                            # key-up click
    tail = rng.standard_normal(int(0.18 * TARGET_SR)) * 0.22                            # squelch tail
    out = np.concatenate([lead, a * 0.62 + hiss, tail]).astype(np.float32)
    return np.clip(out, -0.98, 0.98)


def static_burst(rng, seconds: float = 2.4) -> np.ndarray:
    """A carrier with no speech: tests the speech filter (it should be discarded as static)."""
    n = int(seconds * TARGET_SR)
    x = rng.standard_normal(n) * 0.25
    x = sosfilt(butter(2, [300, 3400], btype="bandpass", fs=TARGET_SR, output="sos"), x)
    return np.clip(x * np.hanning(n) ** 0.2, -0.98, 0.98).astype(np.float32)


# ------------------------------------------------------------------ fake sound card
class DemoAudio:
    """Drop-in stand-in for AudioCapture. It streams synthetic receiver audio in real time through the
    real SquelchDetector, so the meter, scope, squelch lamp and segment timing all behave as on a radio."""

    def __init__(self, cfg, on_segment, cache: Path, gap_s: tuple[float, float] = (9.0, 20.0)):
        self.cfg, self.on_segment, self.cache, self.gap_s = cfg, on_segment, cache, gap_s
        self.device = {"name": "Demo receiver (synthetic audio)", "hostapi": "demo", "default_samplerate": TARGET_SR,
                       "index": -1}
        self.error: str | None = None
        self.detector: SquelchDetector | None = None
        self.clip_live = 0.0
        self.raw_peak_db = -120.0
        self.overflows = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="demo-audio", daemon=True)
        self._q: queue.Queue = queue.Queue()

    def state(self) -> dict:
        d = self.detector
        return {"device": self.device["name"], "hostapi": "demo", "samplerate": TARGET_SR, "error": self.error,
                "level_db": round(d.level_db, 1) if d else -120.0, "floor_db": round(d.floor_db, 1) if d else -120.0,
                "threshold_db": round(d.threshold_db, 1) if d else 0.0, "open": bool(d and d.is_open),
                "clip_pct": round(self.clip_live, 2), "raw_peak_db": round(self.raw_peak_db, 1)}

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()

    def set_device(self, name: str):
        log.info("Demo mode: ignoring input change to %r", name)

    def _program(self, clips, rng):
        """Endless sequence of (gap seconds, audio) items following the script."""
        while True:
            for ei, ex in enumerate(SCRIPT):
                first = True
                for li, (spk, _) in enumerate(ex):
                    gap = rng.uniform(*self.gap_s) if first else rng.uniform(1.8, 2.8)
                    first = False
                    audio = static_burst(rng) if spk == "NOISE" else clips[f"e{ei:02d}_{li}"]
                    yield gap, audio

    def _run(self):
        sr, block = TARGET_SR, int(TARGET_SR * self.cfg.block_ms / 1000)
        try:
            clips = render_clips(self.cache)
        except Exception as e:  # noqa: BLE001
            self.error = f"Demo voices could not be rendered: {e}"
            log.exception(self.error)
            return
        rng = np.random.default_rng(SEED)
        self.detector = SquelchDetector(sr, block, self.cfg.open_db, self.cfg.min_open_dbfs, self.cfg.open_blocks,
                                        self.cfg.hang_s, self.cfg.preroll_s, self.cfg.min_segment_s,
                                        self.cfg.max_segment_s)
        sos = butter(8, [300, 3400], btype="bandpass", fs=sr, output="sos")
        zi = sosfilt_zi(sos) * 0.0
        program = self._program(clips, rng)
        pending = np.zeros(0, np.float32)
        silence_left = 2.5 * sr                             # quiet start lets the noise floor calibrate
        next_t = time.monotonic()
        while not self._stop.is_set():
            if len(pending) == 0 and silence_left <= 0:
                gap, audio = next(program)
                silence_left, pending = gap * sr, audio
            if silence_left > 0:
                blk = rng.standard_normal(block).astype(np.float32) * 0.0012     # squelch closed: near silence
                silence_left -= block
            else:
                blk, pending = pending[:block], pending[block:]
                if len(blk) < block:
                    blk = np.concatenate([blk, rng.standard_normal(block - len(blk)).astype(np.float32) * 0.0012])
            n_clip = int(np.count_nonzero(np.abs(blk) >= CLIP_LEVEL))
            self.clip_live = max(100.0 * n_clip / block, self.clip_live * 0.95)
            self.raw_peak_db = max(db(float(np.abs(blk).max())), self.raw_peak_db - 1.0)
            t = time.monotonic()
            fblk, zi = sosfilt(sos, blk, zi=zi)
            for audio, start, end, peak in self.detector.feed(fblk.astype(np.float32), t):
                try:
                    self.on_segment(Segment(audio.astype(np.float32), start, end, peak, 0.0))
                except Exception:  # noqa: BLE001
                    log.exception("Demo segment handler failed")
            next_t += block / sr
            time.sleep(max(0.0, next_t - time.monotonic()))
