"""Whisper transcription worker + "is this real speech?" filter."""
from __future__ import annotations

import logging
import os
import queue
import re
import site
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
from scipy.signal import butter, lfilter, sosfiltfilt

from .config import resolve_path

log = logging.getLogger("transcribe")
SR = 16000

HALLUCINATIONS = {
    "thank you", "thanks", "thank you very much", "thanks for watching", "thank you for watching",
    "you", "bye", "bye bye", "okay", "ok", "so", "uh", "um", "hmm", "oh", "the", "i", "a",
    "subtitles by the amara org community", "please subscribe", "like and subscribe",
    "music", "applause", "silence", "static", "noise", "inaudible", "foreign", "beep", "click",
}


def _add_cuda_dll_dirs():
    """Make pip-installed nvidia-cublas/cudnn DLLs visible to CTranslate2 on Windows."""
    if sys.platform != "win32":
        return
    roots = [Path(p) for p in site.getsitepackages()] + [Path(sys.prefix) / "Lib" / "site-packages"]
    for root in roots:
        for sub in ("nvidia/cublas/bin", "nvidia/cudnn/bin", "nvidia/cuda_nvrtc/bin", "nvidia/cuda_runtime/bin"):
            d = root / sub
            if d.is_dir():
                os.add_dll_directory(str(d))
                os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")


_add_cuda_dll_dirs()


@dataclass
class Result:
    accepted: bool
    text: str
    reason: str
    confidence: float          # 0..1 (exp of avg logprob)
    no_speech_prob: float
    speech_s: float
    elapsed_s: float
    model: str = ""
    alt_text: str | None = None          # second opinion from the other model (accepted clips only)
    alt_model: str | None = None
    alt_confidence: float | None = None


def bandpass(audio: np.ndarray, preemphasis: float = 0.0, filt: bool = False) -> np.ndarray:
    """Prepare audio for Whisper: optional 250-3600 Hz band-pass (live audio is already band-passed
    300-3400 Hz at capture, so it's off by default), optional pre-emphasis, then peak-normalize.
    Note: band-pass + strong pre-emphasis together starved Silero VAD on clipped airband audio
    (it found 0-1 s of speech in 5 s calls), so they're never stacked by default."""
    y = audio.astype(np.float32)
    if filt:
        sos = butter(4, [250, 3600], btype="bandpass", fs=SR, output="sos")
        y = sosfiltfilt(sos, y).astype(np.float32)
    if preemphasis:
        y = lfilter([1.0, -preemphasis], [1.0], y).astype(np.float32)
    peak = float(np.max(np.abs(y))) if len(y) else 0.0
    return y * (0.9 / peak) if peak > 1e-4 else y


_WORD = re.compile(r"[a-z0-9']+")


def collapse_loops(text: str, min_repeats: int = 4) -> str:
    """Cut decoder loops like 'two one two one two one ...' or '9-9-9-9-9': a unit of 1-4 words repeated
    min_repeats+ times in a row is kept twice and marked with an ellipsis."""
    if re.search(r"(\d-){4,}", text):              # "2-1-3-9-9-9" -> "2 1 3 9 9 9"
        text = re.sub(r"(?<=\d)-(?=\d)", " ", text)
    words = re.findall(r"\S+", text)
    norm = [re.sub(r"[^a-z0-9]", "", w.lower()) for w in words]
    i, out, cut = 0, [], False
    while i < len(words):
        hit = None
        for n in (1, 2, 3, 4):
            unit = norm[i:i + n]
            if len(unit) < n or not all(unit):
                continue
            k = 1
            while norm[i + k * n:i + (k + 1) * n] == unit:
                k += 1
            if k >= min_repeats:
                hit = (n, k)
                break
        if hit:
            n, k = hit
            out += words[i:i + 2 * n]
            i += n * k
            cut = True
        else:
            out.append(words[i])
            i += 1
    res = " ".join(out)
    return res + (" …" if cut and not res.endswith("…") else "")


def prompt_echo(text: str, prompt: str | None, n: int = 4) -> float:
    """Fraction of the transcript's words that sit inside a 4-word run copied from the prompt.
    Whisper sometimes regurgitates its initial prompt when the audio is unclear."""
    if not prompt:
        return 0.0
    pw, tw = _WORD.findall(prompt.lower()), _WORD.findall(text.lower())
    if len(tw) < n:
        return 0.0
    grams = {tuple(pw[i:i + n]) for i in range(len(pw) - n + 1)}
    hit = [False] * len(tw)
    for i in range(len(tw) - n + 1):
        if tuple(tw[i:i + n]) in grams:
            for j in range(i, i + n):
                hit[j] = True
    return sum(hit) / len(tw)


# Phrases Whisper is known to invent on noise/silence (it was trained on subtitled video).
HALLUCINATION_PHRASES = [
    r"thank(s| you)( so much| very much)?( for (watching|listening|your attention))?",
    r"we('ll| will) be right back", r"see you (next time|in the next (video|one)|later|soon)",
    r"(please )?(like (and|&) )?subscribe( to (my|the|our) channel)?", r"don'?t forget to (like|subscribe)",
    r"subtitles? (by|provided by)[a-z .]*", r"transcri(bed|ption) by[a-z .]*", r"amara ?org[a-z ]*",
    r"bye( bye)?", r"good ?(bye|night)", r"i'?ll see you[a-z ]*", r"(the )?end", r"music( playing)?",
    r"(applause|laughter|silence|static|noise|inaudible|foreign|beep(ing)?|click(ing)?|engine( noise)?)",
    r"you", r"okay", r"ok", r"so", r"uh+", r"um+", r"hmm+", r"oh", r"yeah", r"huh",
]
_HALL_RE = re.compile(r"\b(?:%s)\b" % "|".join(HALLUCINATION_PHRASES))


def pick_gpu(setting, n_gpu: int) -> int:
    """device_index "auto": the CUDA device with the most free memory, preferring one that is not driving a
    display. Uses nvidia-smi (PCI bus order, which matches CUDA order for identical cards). Falls back to 0."""
    if str(setting).strip().lower() != "auto":
        try:
            return min(max(int(setting), 0), max(n_gpu - 1, 0))
        except (TypeError, ValueError):
            return 0
    if n_gpu <= 1:
        return 0
    try:
        import subprocess
        out = subprocess.run(["nvidia-smi", "--query-gpu=pci.bus_id,memory.free,display_active",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        rows = sorted(r.split(", ") for r in out.strip().splitlines() if r.strip())
        if len(rows) != n_gpu:
            return 0
        return max(range(n_gpu), key=lambda i: (rows[i][2].strip() != "Enabled", float(rows[i][1])))
    except Exception:  # noqa: BLE001
        return 0


# Local proper nouns kept capitalized by normalize_case(). Set from the station config at startup.
LOCAL_NAMES: list[str] = []


def set_local_names(names) -> None:
    LOCAL_NAMES[:] = [n for n in (names or []) if isinstance(n, str) and n.strip()]
    for n in LOCAL_NAMES:
        if n.isupper() and n.isalpha():
            ACRONYMS.add(n.lower())


ACRONYMS = {"unicom", "ctaf", "atis", "awos", "asos", "vfr", "ifr", "ils", "vor", "gps", "rnav", "atc",
            "ads", "dme", "ndb", "faa", "gmrs", "rnp", "lpv"}


def normalize_case(text: str) -> str:
    """The ATC-tuned model shouts in ALL-CAPS, sometimes only for part of a transcript
    ("Bringing volume down. HopING THAT IT HELPS"). Lowercase every word that is mostly capitals
    (keeping known acronyms and anything with digits, e.g. tail numbers), then re-capitalize
    sentence starts, "I" and the station's local proper nouns (LOCAL_NAMES)."""
    def fix(m: re.Match) -> str:
        w = m.group(0)
        ups = sum(c.isupper() for c in w)
        if any(c.isdigit() for c in w) or ups < 2 or ups / len(w) < 0.5:
            return w
        return w.upper() if w.lower() in ACRONYMS else w.lower()

    text = re.sub(r"[A-Za-z0-9']+", fix, text)
    text = re.sub(r"\bi\b", "I", text)
    for name in LOCAL_NAMES:
        text = re.sub(r"\b%s(?![\w'])" % re.escape(name), name, text, flags=re.I)
    text = re.sub(r"(^|[.?!]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), text)
    return text


def is_hallucination(text: str) -> bool:
    t = re.sub(r"[^a-z0-9' ]+", " ", text.lower())
    t = re.sub(r"\s+", " ", t).strip()
    if not t or t in HALLUCINATIONS:
        return True
    # Remove known hallucination phrases; if almost nothing is left, it was noise.
    rest = _HALL_RE.sub(" ", t).split()
    if len(rest) < 2:
        return True
    words = t.split()
    if len(re.findall(r"[a-z0-9]+", t)) < 2:
        return True
    # Heavy repetition ("the the the the", "1 1 1 1 1")
    if len(words) >= 4 and len(set(words)) / len(words) < 0.3:
        return True
    return False


def judge(text: str, speech_s: float, no_speech: float, avg_logprob: float, cfg,
          echo: float = 0.0) -> tuple[bool, str]:
    if speech_s < cfg.min_speech_s:
        return False, f"no voice activity ({speech_s:.2f}s)"
    if not text.strip():
        return False, "empty transcript"
    if no_speech > cfg.max_no_speech_prob:
        return False, f"no_speech_prob {no_speech:.2f}"
    if avg_logprob < cfg.min_avg_logprob:
        return False, f"low confidence (logprob {avg_logprob:.2f})"
    if is_hallucination(text):
        return False, f"hallucination/noise text: {text!r}"
    if echo > 0.6:
        return False, f"transcript mostly copied from the prompt ({echo:.0%}): {text!r}"
    n_words = len(re.findall(r"[A-Za-z0-9]+", text))
    if speech_s > 6 and n_words / speech_s < 0.4:
        return False, f"too few words for {speech_s:.0f}s of 'speech' (likely noise): {text!r}"
    return True, "ok"


def model_label(name: str) -> str:
    """Short display name: local folders -> folder name, hub ids -> as given."""
    return Path(name).name if ("/" in name or "\\" in name) else name


class Transcriber:
    """Runs the primary Whisper model on every squelch break and, for clips judged to be real speech, a
    second model as an alternative transcript. Which model is primary can change at runtime (set_primary)
    as the user's corrections show which one is more accurate."""

    def __init__(self, cfg, on_result: Callable[[object, Result], None], primary: str | None = None):
        self.cfg = cfg
        self.on_result = on_result
        self.models: dict[str, object] = {}       # label -> WhisperModel
        self.names: dict[str, str] = {}           # label -> path/hub id
        self.primary: str | None = None
        self.alt: str | None = None
        self._want_primary = primary
        self.device = None
        self.error: str | None = None
        self.warning: str | None = None
        self.ready = threading.Event()
        self.q: queue.Queue = queue.Queue()
        self.busy = False
        self.last_elapsed = None
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="whisper", daemon=True)

    @property
    def model_name(self) -> str | None:
        return self.primary

    def start(self):
        self._thread.start()

    def submit(self, seg):
        self.q.put(seg)

    def state(self) -> dict:
        return {"model": self.primary, "alt_model": self.alt, "device": self.device, "ready": self.ready.is_set(),
                "queue": self.q.qsize(), "busy": self.busy, "error": self.error, "warning": self.warning,
                "last_elapsed_s": self.last_elapsed}

    def set_primary(self, label: str) -> bool:
        """Swap roles so `label` is primary (both models stay loaded)."""
        with self._lock:
            if label not in self.models or label == self.primary:
                return False
            self.alt, self.primary = self.primary, label
            log.info("Primary transcription model is now %s (alternative: %s)", self.primary, self.alt)
            return True

    # ---- model loading -------------------------------------------------
    def _candidates(self) -> list[str]:
        out = []
        for key in ("model", "alt_model"):
            v = getattr(self.cfg, key, "") or ""
            if not v:
                continue
            p = resolve_path(v)
            if v.startswith(("models/", "models\\", ".")) or p.is_dir():
                if (p / "model.bin").exists():
                    out.append(str(p))
                else:
                    self.warning = f"Local model '{v}' not found (run setup_model.bat)."
                    log.warning(self.warning)
            else:
                out.append(v)                        # Hugging Face id / faster-whisper size name
        return out or [self.cfg.fallback_model]

    def load(self):
        from faster_whisper import WhisperModel
        import ctranslate2

        try:
            n_gpu = ctranslate2.get_cuda_device_count() if self.cfg.device == "cuda" else 0
        except Exception:  # noqa: BLE001
            n_gpu = 0
        names = self._candidates()
        gpu = pick_gpu(self.cfg.device_index, n_gpu) if n_gpu > 0 else 0
        if n_gpu > 0:
            plan = [("cuda", self.cfg.compute_type, nm) for nm in names]
        else:
            # CPU: one fast model only (large-v3 is ~4x slower than real time on this CPU).
            self.warning = ((self.warning + " ") if self.warning else "") + \
                "CUDA unavailable. Running one model on the CPU with no alternative transcript."
            log.warning("CUDA not available to CTranslate2; using CPU")
            plan = [("cpu", self.cfg.cpu_compute_type, getattr(self.cfg, "cpu_model", "") or names[0])]
        for device, ctype, name in plan:
            try:
                log.info("Loading Whisper model %s on %s (%s)…", name, device, ctype)
                kw = {"device_index": gpu} if device == "cuda" else \
                     {"cpu_threads": max(4, (os.cpu_count() or 8) - 4)}
                model = WhisperModel(name, device=device, compute_type=ctype, **kw)
                list(model.transcribe(np.zeros(SR, np.float32), language="en", beam_size=1)[0])   # warm-up
                label = model_label(name)
                self.models[label], self.names[label] = model, name
                self.device = f"{device}:{gpu}" if device == "cuda" else "cpu"
                log.info("Whisper %s ready on %s", label, self.device)
            except Exception as e:  # noqa: BLE001
                log.exception("Loading %s on %s failed", name, device)
                self.warning = ((self.warning + " ") if self.warning else "") + f"Could not load {name}: {e}"
        if not self.models:
            raise RuntimeError("Could not load any Whisper model")
        labels = list(self.models)
        self.primary = self._want_primary if self._want_primary in self.models else labels[0]
        self.alt = next((m for m in labels if m != self.primary), None)
        log.info("Transcription: primary %s, alternative %s", self.primary, self.alt or "none")

    # ---- transcription -------------------------------------------------
    def _decode(self, label: str, x: np.ndarray):
        prompt = None if "atc" in label.lower() else (self.cfg.initial_prompt or None)   # ATC fine-tune: none
        extra = {"repetition_penalty": getattr(self.cfg, "repetition_penalty", 1.0)}
        segments, info = self.models[label].transcribe(
            x, language="en", beam_size=self.cfg.beam_size, vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 400, "speech_pad_ms": 300, "threshold": 0.4},
            condition_on_previous_text=False, initial_prompt=prompt,
            temperature=[0.0, 0.2, 0.4], no_speech_threshold=0.6, suppress_blank=True, **extra,
        )
        segs = list(segments)
        text = normalize_case(collapse_loops(" ".join(s.text.strip() for s in segs).strip()))
        speech_s = float(getattr(info, "duration_after_vad", info.duration) or 0.0)
        if segs:
            total = sum(max(s.end - s.start, 0.01) for s in segs)
            avg_lp = sum(s.avg_logprob * max(s.end - s.start, 0.01) for s in segs) / total
            nsp = sum(s.no_speech_prob * max(s.end - s.start, 0.01) for s in segs) / total
        else:
            avg_lp, nsp = -10.0, 1.0
        return text, speech_s, avg_lp, nsp, prompt_echo(text, prompt)

    def transcribe(self, audio: np.ndarray, force_alt: bool = False) -> Result:
        t0 = time.monotonic()
        dn = float(getattr(self.cfg, "denoise", 0.0) or 0.0)
        if dn > 0:
            from . import denoise
            if getattr(self.cfg, "denoise_method", "gate") == "gate":
                audio = denoise.gate(audio, dn)          # stationary spectral gate (benchmark: best plain filter)
            else:
                audio = denoise.clean(audio, dn)         # declip + spectral subtraction (CLEAN playback filter)
        x = bandpass(audio, getattr(self.cfg, "preemphasis", 0.0))
        with self._lock:
            primary, alt = self.primary, self.alt
        text, speech_s, avg_lp, nsp, echo = self._decode(primary, x)
        ok, reason = judge(text, speech_s, nsp, avg_lp, self.cfg, echo)
        res = Result(ok, text, reason, float(np.exp(avg_lp)), nsp, speech_s, 0.0, model=primary)
        if alt and (ok or force_alt):
            try:
                a_text, _, a_lp, _, _ = self._decode(alt, x)
                res.alt_text, res.alt_model, res.alt_confidence = a_text, alt, round(float(np.exp(a_lp)), 3)
            except Exception:  # noqa: BLE001
                log.exception("Alternative model %s failed", alt)
        res.elapsed_s = time.monotonic() - t0
        self.last_elapsed = round(res.elapsed_s, 2)
        return res

    def _run(self):
        try:
            self.load()
            self.error = None
        except Exception as e:  # noqa: BLE001
            self.error = str(e)
            return
        self.ready.set()
        while True:
            seg = self.q.get()
            self.busy = True
            try:
                res = self.transcribe(seg.audio)
                log.info("%s %.1fs in %.2fs: %s (%s)%s", "ACCEPT" if res.accepted else "reject",
                         seg.duration, res.elapsed_s, res.text[:120], res.reason,
                         f" | {res.alt_model}: {res.alt_text[:100]}" if res.alt_text else "")
                self.on_result(seg, res)
            except Exception:  # noqa: BLE001
                log.exception("Transcription failed")
            finally:
                self.busy = False
