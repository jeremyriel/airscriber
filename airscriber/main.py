"""AirScriber FastAPI application: wires audio -> whisper -> db -> enrichment/flights -> web UI."""
from __future__ import annotations

import asyncio
import csv
import io
import logging
import logging.handlers
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from math import gcd
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import soundfile as sf
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from scipy.signal import resample_poly

from . import __version__, config, conversations, denoise, keepawake, places as places_mod, station as station_mod, storage
from .audio import TARGET_SR, AudioCapture, Segment
from .clock import TrustedClock
from .db import Database
from .enrich import Enricher
from .flights import FlightTracker
from .transcribe import Result, Transcriber, set_local_names

CFG = config.load()
TZ = ZoneInfo(CFG.station.timezone)


class TrustedFormatter(logging.Formatter):
    """Log timestamps in NTP-corrected station time (the host clock is wrong). '?' = not yet synced."""

    def formatTime(self, record, datefmt=None):
        from . import clock as _clock
        off = _clock.SYSTEM_OFFSET
        t = datetime.fromtimestamp(record.created + (off or 0.0), tz=TZ)
        return f"{t:%Y-%m-%d %H:%M:%S},{int(record.msecs):03d} {t:%Z}" + ("" if off is not None else "?")


def setup_logging():
    fmt = TrustedFormatter("%(asctime)s %(levelname)-7s %(name)-10s %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fh = logging.handlers.RotatingFileHandler(config.LOG_DIR / "airscriber.log", maxBytes=5_000_000,
                                              backupCount=5, encoding="utf-8")
    fh.setFormatter(fmt)
    root.handlers = [fh]
    if sys.stderr is not None and not os.environ.get("AIRSCRIBER_SUPERVISED"):   # no console under pythonw/supervisor
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root.handlers.append(sh)
    for noisy in ("httpx", "httpx2", "httpcore", "huggingface_hub", "faster_whisper"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


setup_logging()
log = logging.getLogger("app")


# --------------------------------------------------------------------------- WebSocket hub
class Hub:
    def __init__(self):
        self.clients: set[asyncio.Queue] = set()
        self.loop: asyncio.AbstractEventLoop | None = None

    def publish(self, msg: dict):
        """Thread-safe broadcast."""
        if self.loop:
            self.loop.call_soon_threadsafe(self._fanout, msg)

    def _fanout(self, msg: dict):
        for q in list(self.clients):
            if q.qsize() > 500:
                continue  # slow client; drop
            q.put_nowait(msg)


# --------------------------------------------------------------------------- core service
class Service:
    def __init__(self):
        self.started_mono = time.monotonic()
        self.clock = TrustedClock(CFG.clock.ntp_servers, CFG.clock.resync_s)
        self.store = storage.Storage()
        self.db = Database(self.store.db_path)
        # Held while writing to the library (db + audio files); a storage move holds it for its final pass.
        self.lock = threading.RLock()
        self.reloc: dict = {"state": "idle"}
        # Bumped when switching to a *different* library (ids are per-library, so a pending enrichment
        # must not write into the new one). Copy/move keep ids, so they don't bump it.
        self.lib_gen = 0
        self.hub = Hub()
        self.enricher = Enricher(CFG.enrich, CFG.station)
        set_local_names(list(CFG.station.vocabulary or []) + [CFG.station.name])
        self.places = places_mod.load(CFG)          # Settings > RADAR (defaults: config [home] + [station])
        c, f = places_mod.center(self.places), places_mod.field(self.places)
        demo_transport = None
        if CFG.demo:
            from . import demo
            demo_transport = demo.transport(self.clock)
            CFG.flights.sources = ["https://synthetic-traffic.demo/{lat}/{lon}/{radius}"]
            CFG.flights.opensky_fallback = False
            CFG.conversations.gap_s = min(CFG.conversations.gap_s, 6)   # each scripted exchange = one conversation
        self.flights = FlightTracker(
            CFG.flights, (c["lat"], c["lon"]), (f["lat"], f["lon"]), self.clock,
            on_update=lambda r: self.hub.publish({"type": "radar", **r}), transport=demo_transport)
        self.flights.places = self.places
        self.transcriber = Transcriber(CFG.transcribe, self.on_transcribed,
                                       primary=storage.load_settings().get("asr_primary"))
        saved_input = storage.load_settings().get("audio_input")
        if saved_input:
            CFG.audio.device = saved_input           # choice made in Settings > Audio overrides config.toml
        if CFG.demo:
            from . import demo
            self.audio = demo.DemoAudio(CFG.audio, self.on_segment, config.DATA_DIR / "demo-voices")
            log.info("DEMO MODE: synthetic audio and fictional traffic around %s", CFG.station.name)
        else:
            self.audio = AudioCapture(CFG.audio, self.on_segment)
        self.post = ThreadPoolExecutor(max_workers=2, thread_name_prefix="post")
        self.last_reject: dict | None = None

    def start(self):
        self.clock.start()
        keepawake.enable()
        self.transcriber.start()
        self.audio.start()
        self.post.submit(self.enricher.check)
        if CFG.flights.enabled:
            self.flights.start()

    # ---- pipeline ----
    def on_segment(self, seg: Segment):
        start_ms = int(self.clock.mono_to_epoch(seg.start_mono) * 1000)
        self.hub.publish({"type": "segment", "start_ms": start_ms, "duration_s": round(seg.duration, 2),
                          "queue": self.transcriber.q.qsize() + 1})
        self.transcriber.submit(seg)

    def on_transcribed(self, seg: Segment, res: Result):
        start_ms = int(self.clock.mono_to_epoch(seg.start_mono) * 1000)
        with self.lock:
            if not res.accepted:
                n = self.db.incr("static_rejects")
                self.last_reject = {"reason": res.reason, "duration_s": round(seg.duration, 2), "at_ms": start_ms}
                self.hub.publish({"type": "reject", "count": n, **self.last_reject})
                return
            end_ms = start_ms + int(seg.duration * 1000)
            local = datetime.fromtimestamp(start_ms / 1000, tz=TZ)
            rel = Path(f"{local:%Y/%m/%d}") / f"{local:%H%M%S}_{start_ms}.ogg"
            try:
                path = self.store.audio / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                nbytes = save_audio(path, seg.audio)
                conv_id = conversations.assign(self.db, start_ms, end_ms, CFG.conversations.gap_s)
                tx_id = self.db.insert_transmission(
                    conversation_id=conv_id, started_ms=start_ms, ended_ms=end_ms,
                    started_utc=datetime.fromtimestamp(start_ms / 1000, tz=timezone.utc).isoformat(),
                    duration_s=round(seg.duration, 2), audio_path=str(rel).replace("\\", "/"), audio_bytes=nbytes,
                    peak_dbfs=round(seg.peak_dbfs, 1), raw_text=res.text, confidence=round(res.confidence, 3),
                    model=res.model or self.transcriber.model_name, callsigns=[], created_ms=self.clock.epoch_ms(),
                    alt_text=res.alt_text, alt_model=res.alt_model, alt_confidence=res.alt_confidence,
                    clip_pct=getattr(seg, "clip_pct", None))
                self.db.refresh_conversation(conv_id)
            except Exception as e:  # noqa: BLE001  (e.g. external drive unplugged)
                self.store.last_error = f"Could not save transmission ({res.text[:60]!r}): {e}"
                log.exception("Saving transmission failed (storage %s)", self.store.root)
                self.hub.publish({"type": "storage_error", "error": self.store.last_error})
                return
            self.store.last_error = None
            gen = self.lib_gen
        self._push_tx(tx_id, conv_id, "new")
        self.post.submit(self._postprocess, tx_id, conv_id, res.text, gen)

    def _postprocess(self, tx_id: int, conv_id: int, text: str, gen: int):
        try:
            e = self.enricher.enrich(text)                       # slow (LLM): outside the lock
            with self.lock:
                if gen != self.lib_gen or not self.db.get_transmission(tx_id, with_flights=False):
                    return                                       # library switched / deleted meanwhile
                self.db.update_transmission(tx_id, clean_text=e["clean_text"], callsigns=e["callsigns"],
                                            aircraft_type=e["aircraft_type"], intent=e["intent"],
                                            runway=e["runway"], enriched=1 if e["llm"] else 2)
                self.db.refresh_conversation(conv_id)
            self._push_tx(tx_id, conv_id, "enriched")
            if CFG.flights.enabled and e["heard"]:
                matches = self.flights.match(e["heard"])
                with self.lock:
                    if gen != self.lib_gen or not self.db.get_transmission(tx_id, with_flights=False):
                        return
                    for m in matches:
                        self.db.insert_flight(transmission_id=tx_id, **m)
                if matches:
                    log.info("Matched %s", [(m["heard_callsign"], m["registration"], m["score"]) for m in matches])
                    self._push_tx(tx_id, conv_id, "flight")
        except Exception:  # noqa: BLE001
            log.exception("post-processing failed for tx %s", tx_id)

    def _push_tx(self, tx_id: int, conv_id: int, stage: str):
        conv, tx = self.db.get_conversation(conv_id, with_children=False), self.db.get_transmission(tx_id)
        if conv and tx:
            self.hub.publish({"type": "tx", "stage": stage, "conversation": conv, "transmission": tx})

    # ---- library management ----
    def delete_conversation(self, conv_id: int, expect_started_ms: int | None = None) -> dict | None:
        if self.reloc.get("state") == "running":
            raise RuntimeError("A storage move is in progress; try again when it finishes.")
        with self.lock:
            if expect_started_ms is not None:
                c = self.db.get_conversation(conv_id, with_children=False)
                if c and c["started_ms"] != expect_started_ms:
                    # Same id but a different conversation (the library was switched): refuse.
                    raise RuntimeError("That conversation no longer matches what is on screen "
                                       "(the library changed). Reload the page and try again.")
            paths = self.db.delete_conversation(conv_id)
            if paths is None:
                return None
            removed, failed = 0, []
            for rel in paths:
                p = (self.store.audio / rel).resolve()
                if self.store.audio.resolve() not in p.parents:
                    continue
                try:
                    p.unlink(missing_ok=True)
                    removed += 1
                    storage.prune_empty(p.parent, keep=self.store.audio)
                except OSError:
                    failed.append(rel)
        log.info("Deleted conversation %s (%d transmissions, %d audio files%s)", conv_id, len(paths), removed,
                 f", {len(failed)} could not be removed" if failed else "")
        self.hub.publish({"type": "deleted", "conversation_id": conv_id})
        self.hub.publish({"type": "status", **self.status()})
        return {"deleted": conv_id, "transmissions": len(paths), "audio_removed": removed, "audio_failed": failed}

    def start_relocation(self, target: str, mode: str) -> dict:
        if self.reloc.get("state") == "running":
            raise ValueError("A storage move is already running.")
        src = self.store.root
        needed = storage.library_bytes(src) if mode in ("move", "copy") else 0
        dst = storage.check_target(target, mode, src, needed)
        self.reloc = {"state": "running", "mode": mode, "from": str(src), "to": str(dst), "phase": "starting",
                      "files_done": 0, "files_total": 0, "bytes_done": 0, "bytes_total": 0, "error": None,
                      "started_ms": self.clock.epoch_ms()}
        threading.Thread(target=self._relocate, args=(src, dst, mode), daemon=True, name="relocate").start()
        return self.reloc

    def _relocate(self, src: Path, dst: Path, mode: str):
        def progress(p: dict):
            self.reloc.update(p)
            self.hub.publish({"type": "storage", **self.reloc})

        swapped = {"old": None}

        def commit(new_db):            # runs under self.lock inside storage.relocate
            swapped["old"], self.db = self.db, new_db
            self.store.adopt(dst)
            if mode == "switch":
                self.lib_gen += 1

        log.info("Storage %s: %s -> %s", mode, src, dst)
        try:
            to_delete = storage.relocate(self.db, self.lock, src, dst, mode, progress, Database, commit)
            swapped["old"].close()
            if to_delete or mode == "move":
                progress({"phase": "removing originals"})
                storage.remove_old(src, to_delete)
            self.reloc.update(state="done", phase="done", finished_ms=self.clock.epoch_ms())
            log.info("Storage %s finished; library now at %s", mode, dst)
        except Exception as e:  # noqa: BLE001
            log.exception("Storage %s to %s failed", mode, dst)
            if swapped["old"] is None and mode in ("move", "copy"):
                storage.remove_old(dst, storage.tree_files(dst))     # undo the partial copy; source untouched
                (dst / (storage.DB_NAME + ".partial")).unlink(missing_ok=True)
            self.reloc.update(state="error", error=str(e))
        self.hub.publish({"type": "storage", **self.reloc})
        self.hub.publish({"type": "status", **self.status()})

    def export_csv(self, date_from: str | None, date_to: str | None) -> dict:
        def day(s):
            return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=TZ) if s else None
        try:
            d0, d1 = day(date_from), day(date_to)
        except ValueError:
            raise ValueError("dates must be YYYY-MM-DD")
        if d0 and d1 and d1 < d0:
            raise ValueError("'to' date is before 'from' date")
        rows = self.db.export_rows(after_ms=int(d0.timestamp() * 1000) if d0 else None,
                                   before_ms=int((d1 + timedelta(days=1)).timestamp() * 1000) if d1 else None)
        stamp = datetime.fromtimestamp(self.clock.epoch(), tz=TZ)          # trusted (NTP) time, never the host clock
        span = f"{date_from or 'start'}_to_{date_to or 'now'}"
        name = f"airscriber_{CFG.station.name}_{span}_exported-{stamp:%Y%m%d-%H%M%S}.csv"
        cols = ["transmission_id", "conversation_id", "start_local", "start_utc", "duration_s", "callsigns",
                "aircraft_type", "intent", "runway", "transcript", "raw_transcript", "confidence", "model",
                "alt_transcript", "alt_model", "corrected_transcript", "clip_pct", "match_registration", "match_type", "match_dist_nm", "match_alt_ft", "match_score", "audio_file"]
        path = self.store.exports / name
        with open(path, "w", newline="", encoding="utf-8-sig") as f:    # BOM so Excel reads UTF-8
            w = csv.writer(f)
            w.writerow(cols)
            for t in rows:
                w.writerow([t["id"], t["conversation_id"],
                            datetime.fromtimestamp(t["started_ms"] / 1000, tz=TZ).isoformat(timespec="seconds"),
                            t["started_utc"], t["duration_s"], " ".join(t["callsigns"] or []), t["aircraft_type"],
                            t["intent"], t["runway"], t["corrected_text"] or t["clean_text"] or t["raw_text"],
                            t["raw_text"], t["confidence"], t["model"], t["alt_text"], t["alt_model"],
                            t["corrected_text"], t["clip_pct"], t["match_registration"], t["match_type"],
                            t["match_dist_nm"], t["match_alt_ft"], t["match_score"],
                            str(self.store.audio / t["audio_path"])])
        log.info("Exported %d transmissions to %s", len(rows), path)
        return {"file": name, "path": str(path), "rows": len(rows), "bytes": path.stat().st_size}

    # ---- corrections & model scoring ----
    def correct(self, tx_id: int, text: str) -> dict | None:
        """Save what was actually said. Updates callsigns/runway from the corrected words, re-scores the models
        and, once enough clips are corrected, makes the more accurate model primary."""
        from . import callsign as cs
        with self.lock:
            t = self.db.get_transmission(tx_id, with_flights=False)
            if not t:
                return None
            text = text.strip()
            fields = {"corrected_text": text or None, "corrected_ms": self.clock.epoch_ms() if text else None}
            if text:
                fields["callsigns"] = [h["callsign"] for h in cs.extract(text)] or t["callsigns"]
                m = re.search(r"runway\s+(\w+)(?:\s+(\w+))?", text.lower())
                if m:
                    digits = "".join(cs._chars(w) or "" for w in m.groups() if w)
                    if digits.isdigit() and 1 <= int(digits) <= 36:
                        fields["runway"] = digits
            self.db.update_transmission(tx_id, **fields)
            self.db.refresh_conversation(t["conversation_id"])
        log.info("Transcript %s for tx %s: %r", "corrected" if text else "correction cleared", tx_id, text[:120])
        self._push_tx(tx_id, t["conversation_id"], "corrected")
        self.maybe_switch_model()
        return self.db.get_transmission(tx_id)

    def asr_scores(self) -> dict:
        from .asr_eval import score_models
        return {**score_models(self.db.corrected()), "primary": self.transcriber.primary,
                "alt": self.transcriber.alt, "auto": storage.load_settings().get("asr_auto", True)}

    def maybe_switch_model(self):
        from .asr_eval import pick_best
        sc = self.asr_scores()
        if not sc["auto"]:
            return
        best = pick_best(sc, self.transcriber.primary)
        if best and self.transcriber.set_primary(best):
            storage.save_settings(asr_primary=best)
            log.info("Auto-selected %s as primary model (WER %s)", best,
                     {m: v["wer"] for m, v in sc["models"].items()})

    def status(self) -> dict:
        return {
            "version": __version__,
            "station": CFG.raw["station"],
            "demo": CFG.demo,
            "read_only": CFG.server.read_only,
            "uptime_s": round(time.monotonic() - self.started_mono),
            "clock": self.clock.status(),
            "audio": self.audio.state(),
            "transcriber": self.transcriber.state(),
            "enrich": {"enabled": CFG.enrich.enabled, "model": CFG.enrich.model,
                       "available": self.enricher.available, "error": self.enricher.error},
            "flights": {"enabled": CFG.flights.enabled, **self.flights.state()},
            "home": places_mod.center(self.places),
            "field": places_mod.field(self.places),
            "stats": self.db.stats(),
            "last_reject": self.last_reject,
            "gap_s": CFG.conversations.gap_s,
            "storage": {**self.store.status(), "db_bytes": _size(self.store.db_path) + _size(
                self.store.db_path.with_name(self.store.db_path.name + "-wal"))},
            "relocation": self.reloc,
        }


def _size(p: Path) -> int:
    try:
        return p.stat().st_size
    except OSError:
        return 0


def save_audio(path: Path, audio: np.ndarray) -> int:
    """Write compact OGG/Opus (fallback: OGG/Vorbis). Returns bytes written."""
    audio = np.clip(audio, -1, 1).astype(np.float32)
    try:
        sf.write(str(path), audio, TARGET_SR, format="OGG", subtype="OPUS", compression_level=0.95)  # ≈16 kbps VBR
    except Exception:  # noqa: BLE001
        log.warning("Opus encode failed; using Vorbis", exc_info=True)
        sf.write(str(path), audio, TARGET_SR, format="OGG", subtype="VORBIS")
    return path.stat().st_size


SVC = Service()


# --------------------------------------------------------------------------- FastAPI
async def _ticker():
    n = 0
    while True:
        await asyncio.sleep(0.1)
        n += 1
        SVC.hub._fanout({"type": "level", "epoch_ms": SVC.clock.epoch_ms(), **SVC.audio.state()})
        if n % 50 == 0:
            SVC.hub._fanout({"type": "status", **SVC.status()})
        if n % 600 == 0:
            keepawake.enable()  # re-assert periodically


@asynccontextmanager
async def lifespan(app: FastAPI):
    SVC.hub.loop = asyncio.get_running_loop()
    SVC.start()
    task = asyncio.create_task(_ticker())
    log.info("AirScriber %s listening on http://%s:%s%s", __version__, os.environ.get("AIRSCRIBER_HOST") or CFG.server.host,
             os.environ.get("AIRSCRIBER_PORT") or CFG.server.port, " (demo mode)" if CFG.demo else "")
    yield
    task.cancel()
    SVC.audio.stop()
    SVC.flights.stop()
    SVC.clock.stop()
    keepawake.disable()


app = FastAPI(title="AirScriber", version=__version__, lifespan=lifespan,
              docs_url=None if CFG.server.read_only else "/docs", redoc_url=None)


@app.middleware("http")
async def _no_cache_ui(request: Request, call_next):
    resp = await call_next(request)
    if not request.url.path.startswith("/audio/"):
        resp.headers["Cache-Control"] = "no-cache"   # always revalidate UI/API after updates
    return resp


@app.get("/api/health")
def health():
    return {"ok": True, "install": config.INSTALL_ID, "demo": CFG.demo}


@app.get("/api/status")
def status():
    return SVC.status()


@app.get("/api/conversations")
def list_conversations(before_ms: int | None = None, date: str | None = None, limit: int = 40):
    limit = max(1, min(limit, 200))
    after_ms = None
    if date:
        try:
            d = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=TZ)
        except ValueError:
            raise HTTPException(400, "date must be YYYY-MM-DD")
        after_ms = int(d.timestamp() * 1000)
        end_ms = int((d + timedelta(days=1)).timestamp() * 1000)
        before_ms = min(before_ms, end_ms) if before_ms else end_ms
    return SVC.db.list_conversations(before_ms=before_ms, after_ms=after_ms, limit=limit)


@app.get("/api/conversations/{conv_id}")
def get_conversation(conv_id: int):
    c = SVC.db.get_conversation(conv_id)
    if not c:
        raise HTTPException(404)
    return c


@app.get("/api/search")
def search(q: str, limit: int = 100):
    return SVC.db.search(q[:200], limit=max(1, min(limit, 300)))


@app.get("/api/nearby")
def nearby():
    return SVC.flights.radar()


@app.get("/api/aircraft/{hex_}")
def aircraft_details(hex_: str):
    if not re.fullmatch(r"[0-9a-fA-F]{6}", hex_):
        raise HTTPException(400, "hex must be 6 hex digits")
    d = SVC.flights.details(hex_)
    if not d:
        raise HTTPException(404, "Aircraft not found")
    return d


@app.get("/audio/{tx_id}.ogg")
def audio(tx_id: int):
    t = SVC.db.get_transmission(tx_id, with_flights=False)
    if not t:
        raise HTTPException(404)
    base = SVC.store.audio.resolve()
    p = (base / t["audio_path"]).resolve()
    if base not in p.parents or not p.exists():
        raise HTTPException(404)
    # Cache keyed by tx id; ids are never reused (AUTOINCREMENT) so a deleted clip can't be confused.
    return FileResponse(p, media_type="audio/ogg", headers={"Cache-Control": "public, max-age=86400"})


_CLEAN_CACHE: dict[tuple, bytes] = {}


@app.get("/audio/{tx_id}.clean.wav")
def audio_clean(tx_id: int, strength: float = 0.7):
    """The same recording with static removed (declip + spectral gating), for listening."""
    strength = round(min(max(strength, 0.0), 1.0), 2)
    key = (tx_id, strength)
    if key not in _CLEAN_CACHE:
        t = SVC.db.get_transmission(tx_id, with_flights=False)
        if not t:
            raise HTTPException(404)
        base = SVC.store.audio.resolve()
        p = (base / t["audio_path"]).resolve()
        if base not in p.parents or not p.exists():
            raise HTTPException(404)
        a, sr = sf.read(str(p), dtype="float32")
        if a.ndim > 1:
            a = a[:, 0]
        y = denoise.clean(a, strength, sr)
        buf = io.BytesIO()
        sf.write(buf, y, sr, format="WAV", subtype="PCM_16")
        if len(_CLEAN_CACHE) > 64:
            _CLEAN_CACHE.pop(next(iter(_CLEAN_CACHE)))
        _CLEAN_CACHE[key] = buf.getvalue()
    return Response(_CLEAN_CACHE[key], media_type="audio/wav", headers={"Cache-Control": "public, max-age=86400"})


# --------------------------------------------------------------------------- admin (local only)
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


def admin_guard(request: Request, need_header: bool = True):
    """Admin actions (delete, storage, export, folder browsing) are local-only:
    - disabled entirely in read_only (public) mode;
    - Host must be localhost (defeats DNS-rebinding from a malicious web page);
    - a custom X-AirScriber header is required, which forces a CORS preflight that this server never
      approves, so other websites open in the same browser can't trigger these endpoints."""
    if CFG.server.read_only:
        raise HTTPException(403, "Disabled in read-only mode.")
    host = (request.headers.get("host") or "").lower().rsplit(":", 1)[0]
    if host not in LOCAL_HOSTS:
        raise HTTPException(403, "Admin actions are only allowed from this computer (http://127.0.0.1).")
    if need_header and request.headers.get("x-airscriber") != "1":
        raise HTTPException(403, "Missing X-AirScriber header.")


async def _json(request: Request) -> dict:
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400, "Expected a JSON body.")
    if not isinstance(body, dict):
        raise HTTPException(400, "Expected a JSON object.")
    return body


@app.delete("/api/conversations/{conv_id}")
def delete_conversation(conv_id: int, request: Request, started_ms: int | None = None):
    admin_guard(request)
    try:
        r = SVC.delete_conversation(conv_id, started_ms)
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    if r is None:
        raise HTTPException(404, "Conversation not found.")
    return r


@app.get("/api/storage")
def storage_status(request: Request):
    admin_guard(request)
    s = SVC.status()
    return {**s["storage"], "relocation": s["relocation"], "library_bytes": storage.library_bytes(SVC.store.root)}


@app.get("/api/fs")
def fs_browse(request: Request, path: str | None = None):
    admin_guard(request)
    try:
        return storage.browse(path, SVC.store.root)
    except (ValueError, FileNotFoundError, PermissionError) as e:
        raise HTTPException(400, str(e))


@app.post("/api/fs/mkdir")
async def fs_mkdir(request: Request):
    admin_guard(request)
    b = await _json(request)
    parent, name = str(b.get("path") or ""), str(b.get("name") or "").strip()
    if not parent or not Path(parent).is_absolute() or not Path(parent).is_dir():
        raise HTTPException(400, "Parent folder not found.")
    if not name or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name in (".", "..") or name.endswith((" ", ".")):
        raise HTTPException(400, "Invalid folder name.")
    p = Path(parent) / name
    try:
        p.mkdir()
    except FileExistsError:
        raise HTTPException(400, "A folder with that name already exists.")
    except OSError as e:
        raise HTTPException(400, f"Could not create folder: {e.strerror or e}")
    return {"path": str(p)}


@app.post("/api/storage")
async def storage_relocate(request: Request):
    admin_guard(request)
    b = await _json(request)
    try:
        return SVC.start_relocation(str(b.get("path") or ""), str(b.get("mode") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/transmissions/{tx_id}/correct")
async def correct_transmission(tx_id: int, request: Request):
    """Save the user's correction of what was actually said (empty text clears it)."""
    admin_guard(request)
    text = str((await _json(request)).get("text") or "")[:2000]
    t = SVC.correct(tx_id, text)
    if t is None:
        raise HTTPException(404, "Transmission not found.")
    return {"transmission": t, "scores": SVC.asr_scores()}


@app.get("/api/asr/scores")
def asr_scores():
    return SVC.asr_scores()


@app.post("/api/asr/settings")
async def asr_settings(request: Request):
    """{"primary": label} to pin a model, or {"auto": true/false} for automatic selection."""
    admin_guard(request)
    b = await _json(request)
    if "auto" in b:
        storage.save_settings(asr_auto=bool(b["auto"]))
    if b.get("primary"):
        if not SVC.transcriber.set_primary(str(b["primary"])) and SVC.transcriber.primary != b["primary"]:
            raise HTTPException(400, "Unknown model.")
        storage.save_settings(asr_primary=SVC.transcriber.primary)
    if b.get("auto"):
        SVC.maybe_switch_model()
    return SVC.asr_scores()


@app.get("/api/audio/devices")
def audio_devices(request: Request):
    admin_guard(request)
    from .audio import physical_inputs
    cur = SVC.audio.device
    inputs = physical_inputs()
    for d in inputs:
        d["active"] = bool(cur and cur["index"] == d["index"])
    return {"inputs": inputs, "selected": CFG.audio.device, "active": cur["name"] if cur else None,
            "output_label": storage.load_settings().get("audio_output_label")}


@app.post("/api/audio/input")
async def audio_input(request: Request):
    admin_guard(request)
    from .audio import find_device
    name = str((await _json(request)).get("name") or "").strip()
    if not name or not find_device(name):
        raise HTTPException(400, "Input device not found.")
    storage.save_settings(audio_input=name)
    SVC.audio.set_device(name)
    log.info("Audio input changed to %r (re-calibrating noise floor)", name)
    return {"selected": name}


@app.get("/api/places")
def get_places():
    return {"places": SVC.places, "defaults": places_mod.defaults(CFG)}


@app.post("/api/places")
async def set_places(request: Request):
    """Replace the radar places list (labels, coordinates, which one is the center / the radio field)."""
    admin_guard(request)
    b = await _json(request)
    try:
        new = places_mod.save(b.get("places"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    SVC.places = new
    c, f = places_mod.center(new), places_mod.field(new)
    SVC.flights.places = new
    SVC.flights.set_location((c["lat"], c["lon"]), (f["lat"], f["lon"]))
    log.info("Radar places updated: center %s, field %s, %d places", c["label"], f["label"], len(new))
    SVC.hub.publish({"type": "radar", **SVC.flights.radar()})
    threading.Thread(target=lambda: SVC.flights.refresh() and SVC.hub.publish({"type": "radar", **SVC.flights.radar()}),
                     daemon=True).start()                      # fetch aircraft around the new center now
    return {"places": new}


@app.get("/api/station")
def get_station():
    return {"station": CFG.raw["station"], "defaults": CFG.raw["station_file"]}


@app.get("/api/station/lookup")
def station_lookup(icao: str, request: Request):
    """Airport facts (name, coordinates, runways, published frequencies) from FAA data for Settings > STATION."""
    admin_guard(request, need_header=False)
    try:
        return station_mod.lookup(icao)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except LookupError as e:
        raise HTTPException(404, str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Airport lookup failed: {e}")


def apply_station(st: dict) -> None:
    """Make a new station identity live: header, prompts, time zone and the radar FIELD place."""
    global TZ
    for k, v in st.items():
        setattr(CFG.station, k, v)
    CFG.raw["station"] = dict(st)
    TZ = ZoneInfo(st["timezone"])
    set_local_names(list(st.get("vocabulary") or []) + [st["name"]])
    new = [dict(p, label=st["name"][:24], lat=st["lat"], lon=st["lon"]) if p["field"] else p for p in SVC.places]
    if new != SVC.places:
        new = places_mod.save(new)
        SVC.places = SVC.flights.places = new
        c, f = places_mod.center(new), places_mod.field(new)
        SVC.flights.set_location((c["lat"], c["lon"]), (f["lat"], f["lon"]))
    SVC.hub.publish({"type": "status", **SVC.status()})


@app.post("/api/station")
async def set_station(request: Request):
    """Save the airport and frequency being logged. The frequency is a log label; AirScriber never tunes a radio."""
    admin_guard(request)
    b = await _json(request)
    try:
        if b.get("reset"):
            station_mod.reset()
            st = station_mod.validate(CFG.raw["station_file"])
        else:
            st = station_mod.save(b.get("station") or {})
    except ValueError as e:
        raise HTTPException(400, str(e))
    apply_station(st)
    log.info("Station set to %s %s MHz (%s)", st["name"], st["frequency"], st["facility"])
    return {"station": st}


@app.post("/api/settings/ui")
async def settings_ui(request: Request):
    """Small per-installation UI preferences (currently: the playback device label)."""
    admin_guard(request)
    b = await _json(request)
    allowed = {k: (str(v)[:200] if v is not None else None) for k, v in b.items() if k in ("audio_output_label",)}
    if not allowed:
        raise HTTPException(400, "Nothing to save.")
    storage.save_settings(**allowed)
    return allowed


@app.post("/api/export")
async def export(request: Request):
    admin_guard(request)
    b = await _json(request)
    try:
        return SVC.export_csv(b.get("from") or None, b.get("to") or None)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except OSError as e:
        raise HTTPException(500, f"Could not write the CSV: {e}")


@app.get("/api/exports/{name}")
def export_download(name: str, request: Request):
    admin_guard(request, need_header=False)   # plain download link; read-only data, no side effects
    if not re.fullmatch(r"[\w.\-]+\.csv", name):
        raise HTTPException(404)
    base = SVC.store.exports.resolve()
    p = (base / name).resolve()
    if p.parent != base or not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="text/csv", filename=name)


@app.post("/api/test/inject")
async def inject(request: Request):
    """Push an audio file (wav/flac/ogg body) through the pipeline as if it was received. Disabled when read_only."""
    if CFG.server.read_only:
        raise HTTPException(403)
    body = await request.body()
    try:
        data, sr = sf.read(io.BytesIO(body), dtype="float32", always_2d=True)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"unreadable audio: {e}")
    a = data[:, 0]
    if sr != TARGET_SR:
        g = gcd(sr, TARGET_SR)
        a = resample_poly(a, TARGET_SR // g, sr // g).astype(np.float32)
    now = time.monotonic()
    SVC.on_segment(Segment(a, now - len(a) / TARGET_SR, now, 20 * np.log10(max(float(np.abs(a).max()), 1e-9))))
    return {"queued": True, "duration_s": round(len(a) / TARGET_SR, 2)}


@app.websocket("/ws")
async def ws(websocket: WebSocket):
    await websocket.accept()
    q: asyncio.Queue = asyncio.Queue()
    SVC.hub.clients.add(q)
    try:
        await websocket.send_json({"type": "status", **SVC.status()})
        while True:
            msg = await q.get()
            await websocket.send_json(msg)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        SVC.hub.clients.discard(q)


@app.exception_handler(Exception)
async def _err(request: Request, exc: Exception):
    log.exception("Unhandled error on %s", request.url.path)
    return JSONResponse({"error": "internal error"}, status_code=500)


app.mount("/", StaticFiles(directory=config.WEB_DIR, html=True), name="web")
