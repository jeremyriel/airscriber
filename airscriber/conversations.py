"""Group transmissions into conversations by idle gap."""
from __future__ import annotations

import threading
from datetime import datetime, timezone

from .db import Database

_lock = threading.Lock()


def assign(db: Database, started_ms: int, ended_ms: int, gap_s: float) -> int:
    """Return the conversation id a new transmission belongs to (creating one if needed)."""
    with _lock:
        last = db.last_conversation()
        if last and started_ms - last["ended_ms"] <= gap_s * 1000:
            return last["id"]
        utc = datetime.fromtimestamp(started_ms / 1000, tz=timezone.utc).isoformat()
        return db.create_conversation(started_ms, ended_ms, utc)
