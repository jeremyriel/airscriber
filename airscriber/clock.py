"""Trusted clock.

A PC's system clock can drift or be set wrong, so every timestamp in AirScriber comes from this module.
We sync against several NTP servers, take the median offset, and anchor that to ``time.monotonic()`` so
later changes to the system clock have no effect between syncs.
"""
from __future__ import annotations

import email.utils
import logging
import statistics
import threading
import time
from datetime import datetime, timezone

import httpx
import ntplib

log = logging.getLogger("clock")

# Latest measured (true - system) offset, for code that only has time.time() (e.g. log formatting).
SYSTEM_OFFSET: float | None = None


def true_time() -> tuple[float, bool]:
    """(true epoch seconds, synced?) using the last NTP measurement; unsynced = raw system clock."""
    return time.time() + (SYSTEM_OFFSET or 0.0), SYSTEM_OFFSET is not None


class TrustedClock:
    def __init__(self, servers: list[str], resync_s: float = 600):
        self.servers = servers
        self.resync_s = resync_s
        # Until the first sync we have nothing better than the system clock.
        self._anchor_epoch = time.time()
        self._anchor_mono = time.monotonic()
        self.synced = False
        self.source = "system (unsynced)"
        self.system_offset_s = 0.0      # how wrong the system clock is
        self.last_sync_mono: float | None = None
        self.dispersion_ms = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="clock-sync", daemon=True)

    # ---- public API -------------------------------------------------------
    def epoch(self) -> float:
        """Current true time as a UNIX epoch (seconds)."""
        with self._lock:
            return self._anchor_epoch + (time.monotonic() - self._anchor_mono)

    def epoch_ms(self) -> int:
        return int(self.epoch() * 1000)

    def now(self) -> datetime:
        return datetime.fromtimestamp(self.epoch(), tz=timezone.utc)

    def mono_to_epoch(self, mono: float) -> float:
        """Convert a time.monotonic() reading to true epoch seconds."""
        with self._lock:
            return self._anchor_epoch + (mono - self._anchor_mono)

    def status(self) -> dict:
        age = None if self.last_sync_mono is None else time.monotonic() - self.last_sync_mono
        return {
            "synced": self.synced,
            "source": self.source,
            "system_offset_s": round(self.system_offset_s, 3),
            "dispersion_ms": self.dispersion_ms,
            "last_sync_age_s": None if age is None else round(age, 1),
            "epoch_ms": self.epoch_ms(),
        }

    def start(self):
        self.sync()
        self._thread.start()

    def stop(self):
        self._stop.set()

    # ---- internals --------------------------------------------------------
    def _loop(self):
        while not self._stop.wait(self.resync_s if self.synced else 30):
            self.sync()

    def sync(self) -> bool:
        client = ntplib.NTPClient()
        offsets, used = [], []
        for server in self.servers:
            try:
                r = client.request(server, version=3, timeout=3)
                offsets.append(r.offset)
                used.append(server)
            except Exception as e:  # noqa: BLE001
                log.debug("NTP %s failed: %s", server, e)
        if offsets:
            off = statistics.median(offsets)
            spread = (max(offsets) - min(offsets)) * 1000 if len(offsets) > 1 else 0.0
            self._set(time.time() + off, time.monotonic(), off, "NTP " + ", ".join(used))
            self.dispersion_ms = round(spread, 1)
            log.info("Clock synced via NTP (%d servers). System clock offset %+.3f s, spread %.1f ms",
                     len(offsets), off, spread)
            return True
        # Fallback: HTTPS Date header (1 s resolution).
        for url in ("https://www.google.com", "https://www.cloudflare.com", "https://www.nist.gov"):
            try:
                t0 = time.monotonic()
                r = httpx.head(url, timeout=5, follow_redirects=True)
                t1 = time.monotonic()
                dt = email.utils.parsedate_to_datetime(r.headers["date"])
                true_epoch = dt.timestamp() + 0.5 + (t1 - t0) / 2
                self._set(true_epoch, t1, true_epoch - time.time(), f"HTTP Date ({url})")
                self.dispersion_ms = 1000.0
                log.warning("NTP unavailable; clock synced from HTTP Date header of %s", url)
                return True
            except Exception as e:  # noqa: BLE001
                log.debug("HTTP time %s failed: %s", url, e)
        log.error("Clock sync failed - using %s", "previous sync" if self.synced else "system clock")
        return False

    def _set(self, epoch: float, mono: float, offset: float, source: str):
        with self._lock:
            self._anchor_epoch = epoch
            self._anchor_mono = mono
        self.system_offset_s = offset
        global SYSTEM_OFFSET
        SYSTEM_OFFSET = offset
        self.source = source
        self.synced = True
        self.last_sync_mono = time.monotonic()
