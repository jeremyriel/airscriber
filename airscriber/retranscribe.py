"""Re-run transcription on stored recordings with the current models/settings.

    .venv\\Scripts\\python.exe -m airscriber.retranscribe 12 13 14     # specific transmission ids
    .venv\\Scripts\\python.exe -m airscriber.retranscribe --all

Updates the primary transcript (raw_text/model/confidence) and the alternative (alt_text/alt_model) in place.
Corrections you typed are kept. Stored audio is 16 kbps Opus, so results can be slightly worse than live.
Reload the web page afterwards to see the new text.
"""
from __future__ import annotations

import argparse
import logging
import sys

import numpy as np
import soundfile as sf

from . import callsign as cs, config, storage
from .db import Database
from .transcribe import Transcriber


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ids", nargs="*", type=int)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--denoise", type=float, default=None,
                    help="static removal strength 0..1 before Whisper (default: config [transcribe] denoise)")
    a = ap.parse_args(argv)
    if not a.ids and not a.all:
        ap.error("give transmission ids or --all")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    cfg = config.load()
    if a.denoise is not None:
        cfg.transcribe.denoise = a.denoise
    store = storage.Storage()
    db = Database(store.db_path)
    tr = Transcriber(cfg.transcribe, lambda *_: None, primary=storage.load_settings().get("asr_primary"))
    tr.load()
    q = "SELECT id, audio_path, raw_text, conversation_id FROM transmissions" + ("" if a.all else
                                                               f" WHERE id IN ({','.join('?' * len(a.ids))})")
    rows = db._q(q + " ORDER BY id", () if a.all else tuple(a.ids))
    for tx_id, path, old, conv_id in rows:
        audio, sr = sf.read(str(store.audio / path), dtype="float32")
        if audio.ndim > 1:
            audio = audio[:, 0]
        res = tr.transcribe(np.asarray(audio, dtype=np.float32), force_alt=True)
        db.update_transmission(tx_id, raw_text=res.text or old, model=res.model, confidence=round(res.confidence, 3),
                               alt_text=res.alt_text, alt_model=res.alt_model, alt_confidence=res.alt_confidence,
                               clean_text=None, enriched=2, intent=None, aircraft_type=None,   # drop stale LLM fields
                               callsigns=[h["callsign"] for h in cs.extract(res.text or old)])
        db.refresh_conversation(conv_id)
        print(f"tx{tx_id}: {res.model}: {res.text}\n       {res.alt_model}: {res.alt_text}\n       (was: {old})"
              + ("" if res.accepted else f"\n       note: would now be rejected ({res.reason})"))
    db.close()


if __name__ == "__main__":
    sys.exit(main())
