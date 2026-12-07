"""Audio capture + squelch-break detection.

The radio's own squelch gates its audio output, so when squelch is closed the
sound card sees near-silence. A "transmission" is any stretch where the input
level rises clearly above the adaptive noise floor. We keep a pre-roll buffer so
the first syllable isn't clipped and a hang time so pauses between words don't
split a transmission.
"""
from __future__ import annotations

import collections
import logging
import queue
import threading
import time
from dataclasses import dataclass
from math import gcd
from typing import Callable

import numpy as np
from scipy.signal import butter, resample_poly, sosfilt, sosfilt_zi

log = logging.getLogger("audio")

TARGET_SR = 16000


@dataclass
class Segment:
    audio: np.ndarray        # float32 mono @ 16 kHz
    start_mono: float        # time.monotonic() at first sample (incl. pre-roll)
    end_mono: float
    peak_dbfs: float
    clip_pct: float = 0.0    # % of raw input samples at full scale while squelch was open (overdriven input)

    @property
    def duration(self) -> float:
        return len(self.audio) / TARGET_SR


def db(x: float) -> float:
    return 20.0 * np.log10(max(x, 1e-10))


CLIP_LEVEL = 0.98                 # raw sample magnitude counted as clipped
# Host APIs in order of preference. Windows: MME first (resamples, most tolerant). macOS: Core Audio.
# Linux: ALSA hardware devices, then JACK.
API_PREF = ("MME", "Windows WASAPI", "Windows DirectSound", "Core Audio", "ALSA", "JACK Audio Connection Kit")
_PSEUDO = ("sound mapper", "primary sound capture")
# ALSA plugin devices that route to a real card. The hardware entries ("USB Audio Device: - (hw:1,0)") are kept.
_ALSA_PSEUDO = {"default", "sysdefault", "pulse", "pipewire", "dmix", "dsnoop", "jack", "samplerate", "speexrate",
                "upmix", "vdownmix", "lavrate", "spdif", "front", "surround40", "iec958"}


def _pseudo(name: str) -> bool:
    n = name.lower().strip()
    return any(p in n for p in _PSEUDO) or n in _ALSA_PSEUDO or n.split(":")[0] in _ALSA_PSEUDO


# PortAudio enumerates devices once, at initialisation, and device indices are positions in that snapshot.
# After a USB card is unplugged or replaced, the cached index can point at a *different* device, such as a
# webcam microphone that hears the room. So the device list is re-scanned before every (re)open.
_PA_LOCK = threading.RLock()


def rescan_devices() -> None:
    """Re-initialise PortAudio so its device list reflects what is plugged in now.
    Only call while this process has no open stream (the capture thread does it between streams)."""
    import sounddevice as sd
    with _PA_LOCK:
        try:
            sd._terminate()
        finally:
            sd._initialize()


def list_input_devices() -> list[dict]:
    import sounddevice as sd
    with _PA_LOCK:
        apis = sd.query_hostapis()
        devices = sd.query_devices()
    out = []
    for i, d in enumerate(devices):
        if d["max_input_channels"] > 0:
            out.append({"index": i, "name": d["name"], "hostapi": apis[d["hostapi"]]["name"],
                        "default_samplerate": d["default_samplerate"], "channels": d["max_input_channels"]})
    return out


def physical_inputs(devs: list[dict] | None = None) -> list[dict]:
    """One entry per real input device, using the full name (MME truncates names to 31 characters),
    with the index of the host API we'd open it through. Skips mapper/pseudo and WDM-KS duplicates."""
    devs = list_input_devices() if devs is None else devs
    usable = [d for d in devs if d["hostapi"] in API_PREF and not _pseudo(d["name"])]
    if not usable:                                     # an unusual host API: offer every real-looking input
        usable = [d for d in devs if not _pseudo(d["name"])]
    full_names = {d["name"] for d in usable if d["hostapi"] != "MME"}
    names = set(full_names)
    for d in usable:                                   # MME-only devices (no longer twin) keep their name
        if d["hostapi"] == "MME" and not any(f.startswith(d["name"]) for f in full_names):
            names.add(d["name"])
    out = []
    for n in sorted(names, key=str.lower):
        dev = find_device(n, devs)
        if dev:
            out.append({"name": n, "hostapi": dev["hostapi"], "index": dev["index"]})
    return out


def find_device(name: str, devs: list[dict] | None = None) -> dict | None:
    """Exact name, or MME's truncated form of it, first; then substring match (config.toml style).
    Prefers MME, then WASAPI, then DirectSound on Windows, Core Audio on macOS and ALSA on Linux."""
    devs = list_input_devices() if devs is None else devs
    if not name:
        return None
    n = name.lower()
    exact = [d for d in devs if d["name"].lower() == n or (d["hostapi"] == "MME" and len(d["name"]) >= 20
                                                           and n.startswith(d["name"].lower()))]
    pool = exact or [d for d in devs if n in d["name"].lower()]
    pool = [d for d in pool if not _pseudo(d["name"])] or pool
    for api in API_PREF:
        for d in pool:
            if d["hostapi"] == api:
                return d
    return pool[0] if pool else None


class SquelchDetector:
    """Pure state machine on per-block levels; independent of the audio API (testable)."""

    def __init__(self, sr: int, block: int, open_db: float, min_open_dbfs: float, open_blocks: int,
                 hang_s: float, preroll_s: float, min_segment_s: float, max_segment_s: float):
        self.sr, self.block = sr, block
        self.open_db, self.min_open_dbfs, self.open_blocks = open_db, min_open_dbfs, open_blocks
        self.hang_blocks = max(1, int(hang_s * sr / block))
        self.pre_blocks = max(1, int(preroll_s * sr / block))
        self.min_samples = int(min_segment_s * sr)
        self.max_samples = int(max_segment_s * sr)
        self.floor_db = -90.0
        self.level_db = -120.0
        self.is_open = False
        self._loud_run = 0
        self._quiet_run = 0
        self._pre: collections.deque = collections.deque(maxlen=self.pre_blocks)
        self._cur: list[np.ndarray] = []
        self._cur_start = 0.0
        self._peak = -120.0
        self._active = 0
        self.forced_splits = 0
        self._calib: list[float] | None = []

    @property
    def threshold_db(self) -> float:
        return max(self.floor_db + self.open_db, self.min_open_dbfs)

    def feed(self, block: np.ndarray, t_mono: float) -> list[tuple[np.ndarray, float, float, float]]:
        """Feed one block (native SR, already speech-band filtered).
        Returns list of finished (audio, start, end, peak) tuples."""
        done = []
        rms = float(np.sqrt(np.mean(block.astype(np.float64) ** 2))) if len(block) else 0.0
        lvl = db(rms)
        self.level_db = lvl
        loud = lvl >= self.threshold_db
        blk_dur = len(block) / self.sr

        if self._calib is not None:
            # Startup calibration: learn the noise floor from the first ~1.5 s before detecting.
            self._calib.append(lvl)
            if len(self._calib) * blk_dur >= 1.5:
                self.floor_db = float(np.percentile(self._calib, 30))
                self._calib = None
            self._pre.append(block)
            return done

        if not self.is_open:
            # Update the noise floor only with quiet audio (slow EMA, faster downward).
            if not loud:
                a = 0.2 if lvl < self.floor_db else 0.01
                self.floor_db = (1 - a) * self.floor_db + a * lvl
            self._pre.append(block)
            self._loud_run = self._loud_run + 1 if loud else 0
            if self._loud_run >= self.open_blocks:
                self.is_open = True
                self._quiet_run = 0
                self._cur = list(self._pre)
                self._cur_start = t_mono - len(self._pre) * blk_dur
                self._peak = lvl
                self._active = self.open_blocks * len(block)   # samples of actual signal
                self._pre.clear()
        else:
            self._cur.append(block)
            self._peak = max(self._peak, lvl)
            self._quiet_run = 0 if loud else self._quiet_run + 1
            if loud:
                self._active += len(block)
            n = sum(len(b) for b in self._cur)
            if self._quiet_run >= self.hang_blocks or n >= self.max_samples:
                # Trim most of the hang-time silence (keep ~0.3 s tail).
                keep_tail = max(1, int(0.3 * self.sr / self.block))
                trim = max(0, self._quiet_run - keep_tail)
                blocks = self._cur[:len(self._cur) - trim] if trim else self._cur
                audio = np.concatenate(blocks) if blocks else np.zeros(0, np.float32)
                if self._active >= self.min_samples:
                    end = self._cur_start + len(audio) / self.sr
                    done.append((audio, self._cur_start, end, self._peak))
                forced = n >= self.max_samples and self._quiet_run < self.hang_blocks
                self._cur = []
                self._loud_run = 0
                self._active = 0
                if forced:  # still "transmitting": continue as a new segment immediately
                    self._cur_start = t_mono + blk_dur
                    self._peak = lvl
                    # A signal that never drops for max_segment_s is almost certainly a stuck carrier
                    # or interference, not voice: let the noise floor absorb it.
                    self.floor_db = max(self.floor_db, lvl - 3.0)
                    self.forced_splits += 1
                else:
                    self.is_open = False
        return done


class AudioCapture:
    def __init__(self, cfg, on_segment: Callable[[Segment], None]):
        self.cfg = cfg
        self.on_segment = on_segment
        self.device: dict | None = None
        self.error: str | None = None
        self.detector: SquelchDetector | None = None
        self._q: queue.Queue = queue.Queue(maxsize=2000)
        self._stop = threading.Event()
        self._reopen = threading.Event()
        self._thread = threading.Thread(target=self._run, name="audio", daemon=True)
        self.overflows = 0
        self.clip_live = 0.0      # % clipped samples, decaying max over the last ~2 s (for the UI meter)
        self.raw_peak_db = -120.0
        self._seg_clip = [0, 0]   # clipped, total raw samples while squelch is open

    # Public state for the UI
    def state(self) -> dict:
        d = self.detector
        return {
            "device": self.device["name"] if self.device else None,
            "hostapi": self.device["hostapi"] if self.device else None,
            "samplerate": self.device["default_samplerate"] if self.device else None,
            "error": self.error,
            "level_db": round(d.level_db, 1) if d else -120.0,
            "floor_db": round(d.floor_db, 1) if d else -120.0,
            "threshold_db": round(d.threshold_db, 1) if d else 0.0,
            "open": bool(d and d.is_open),
            "clip_pct": round(self.clip_live, 2),
            "raw_peak_db": round(self.raw_peak_db, 1),
        }

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()

    def set_device(self, name: str):
        """Switch input live: the stream reopens and the squelch re-calibrates its noise floor."""
        self.cfg.device = name
        self._reopen.set()

    def _run(self):
        import sounddevice as sd
        while not self._stop.is_set():
            try:
                self._reopen.clear()
                while not self._q.empty():          # drop blocks queued from the previous device
                    self._q.get_nowait()
                try:
                    rescan_devices()               # stale PortAudio indices can map to a different card
                except Exception:  # noqa: BLE001
                    log.exception("PortAudio device rescan failed; using the cached device list")
                dev = find_device(self.cfg.device)
                if not dev:
                    self.device, self.detector = None, None
                    self.error = f"Input device matching '{self.cfg.device}' not found"
                    log.error("%s. Available: %s", self.error, [d["name"] for d in physical_inputs()])
                    self._reopen.wait(10)
                    continue
                self.device = dev
                sr = int(dev["default_samplerate"]) or 48000
                block = int(sr * self.cfg.block_ms / 1000)
                self.detector = SquelchDetector(
                    sr, block, self.cfg.open_db, self.cfg.min_open_dbfs, self.cfg.open_blocks,
                    self.cfg.hang_s, self.cfg.preroll_s, self.cfg.min_segment_s, self.cfg.max_segment_s)
                up, down = TARGET_SR // gcd(TARGET_SR, sr), sr // gcd(TARGET_SR, sr)
                # Speech-band filter (removes USB-card hiss above ~4 kHz and 60/120 Hz mains hum) so that
                # squelch detection reacts to radio audio only. Recordings are stored filtered too.
                sos = butter(8, [300, 3400], btype="bandpass", fs=sr, output="sos")
                zi = sosfilt_zi(sos) * 0.0

                def cb(indata, frames, t, status):
                    if status.input_overflow:
                        self.overflows += 1
                    try:
                        self._q.put_nowait((indata[:, 0].copy(), time.monotonic() - frames / sr))
                    except queue.Full:
                        pass

                log.info("Opening input '%s' via %s @ %d Hz", dev["name"], dev["hostapi"], sr)
                with _PA_LOCK:                     # no rescan while the stream is being opened
                    stream = sd.InputStream(device=dev["index"], channels=1, samplerate=sr, blocksize=block,
                                            dtype="float32", callback=cb)
                with stream:
                    self.error = None
                    last_data = time.monotonic()
                    while not self._stop.is_set() and not self._reopen.is_set():
                        try:
                            blk, t = self._q.get(timeout=1.0)
                        except queue.Empty:
                            if time.monotonic() - last_data > 5:
                                raise RuntimeError("audio stream stalled (device unplugged?)")
                            continue
                        last_data = time.monotonic()
                        n_clip = int(np.count_nonzero(np.abs(blk) >= CLIP_LEVEL))
                        pct = 100.0 * n_clip / max(len(blk), 1)
                        self.clip_live = max(pct, self.clip_live * 0.95)          # ~2 s decay at 50 ms blocks
                        self.raw_peak_db = max(db(float(np.abs(blk).max())), self.raw_peak_db - 1.0)
                        if self.detector.is_open:
                            self._seg_clip[0] += n_clip
                            self._seg_clip[1] += len(blk)
                        fblk, zi = sosfilt(sos, blk, zi=zi)
                        fblk = fblk.astype(np.float32)
                        for audio, start, end, peak in self.detector.feed(fblk, t):
                            a16 = audio if sr == TARGET_SR else resample_poly(audio, up, down).astype(np.float32)
                            try:
                                clip = 100.0 * self._seg_clip[0] / max(self._seg_clip[1], 1)
                                self._seg_clip = [0, 0]
                                self.on_segment(Segment(a16, start, end, peak, round(clip, 2)))
                            except Exception:  # noqa: BLE001
                                log.exception("segment handler failed")
                        if not self.detector.is_open:
                            self._seg_clip = [0, 0]      # closed without a kept segment (too short): start fresh
            except Exception as e:  # noqa: BLE001
                self.error = f"Audio error: {e}"
                log.exception("Audio capture error; retrying in 5 s")
                self._stop.wait(5)
