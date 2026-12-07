"""SQLite datastore."""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

CREATE TABLE IF NOT EXISTS conversations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_ms  INTEGER NOT NULL,
    ended_ms    INTEGER NOT NULL,
    started_utc TEXT NOT NULL,
    tx_count    INTEGER NOT NULL DEFAULT 0,
    callsigns   TEXT NOT NULL DEFAULT '[]',
    summary     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_conv_started ON conversations(started_ms);

CREATE TABLE IF NOT EXISTS transmissions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id),
    started_ms      INTEGER NOT NULL,
    ended_ms        INTEGER NOT NULL,
    started_utc     TEXT NOT NULL,
    duration_s      REAL NOT NULL,
    audio_path      TEXT NOT NULL,
    audio_bytes     INTEGER NOT NULL DEFAULT 0,
    peak_dbfs       REAL,
    raw_text        TEXT NOT NULL,
    clean_text      TEXT,
    confidence      REAL,
    model           TEXT,
    callsigns       TEXT NOT NULL DEFAULT '[]',
    aircraft_type   TEXT,
    intent          TEXT,
    runway          TEXT,
    enriched        INTEGER NOT NULL DEFAULT 0,
    created_ms      INTEGER NOT NULL,
    alt_text        TEXT,
    alt_model       TEXT,
    alt_confidence  REAL,
    corrected_text  TEXT,
    corrected_ms    INTEGER,
    clip_pct        REAL
);
CREATE INDEX IF NOT EXISTS ix_tx_conv ON transmissions(conversation_id);
CREATE INDEX IF NOT EXISTS ix_tx_started ON transmissions(started_ms);

CREATE TABLE IF NOT EXISTS flights (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    transmission_id INTEGER NOT NULL REFERENCES transmissions(id),
    heard_callsign TEXT,
    hex            TEXT,
    registration   TEXT,
    callsign       TEXT,
    aircraft_type  TEXT,
    alt_ft         INTEGER,
    gs_kt          REAL,
    track          REAL,
    lat            REAL,
    lon            REAL,
    dist_nm        REAL,
    score          REAL,
    source         TEXT,
    links          TEXT NOT NULL DEFAULT '{}',
    extra          TEXT NOT NULL DEFAULT '{}',
    observed_ms    INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_fl_tx ON flights(transmission_id);

CREATE VIRTUAL TABLE IF NOT EXISTS tx_fts USING fts5(
    raw_text, clean_text, callsigns, corrected_text, content='transmissions', content_rowid='id'
);
CREATE TRIGGER IF NOT EXISTS tx_ai AFTER INSERT ON transmissions BEGIN
    INSERT INTO tx_fts(rowid, raw_text, clean_text, callsigns, corrected_text)
    VALUES (new.id, new.raw_text, coalesce(new.clean_text,''), new.callsigns, coalesce(new.corrected_text,''));
END;
CREATE TRIGGER IF NOT EXISTS tx_ad AFTER DELETE ON transmissions BEGIN
    INSERT INTO tx_fts(tx_fts, rowid, raw_text, clean_text, callsigns, corrected_text)
    VALUES ('delete', old.id, old.raw_text, coalesce(old.clean_text,''), old.callsigns, coalesce(old.corrected_text,''));
END;
CREATE TRIGGER IF NOT EXISTS tx_au AFTER UPDATE ON transmissions BEGIN
    INSERT INTO tx_fts(tx_fts, rowid, raw_text, clean_text, callsigns, corrected_text)
    VALUES ('delete', old.id, old.raw_text, coalesce(old.clean_text,''), old.callsigns, coalesce(old.corrected_text,''));
    INSERT INTO tx_fts(rowid, raw_text, clean_text, callsigns, corrected_text)
    VALUES (new.id, new.raw_text, coalesce(new.clean_text,''), new.callsigns, coalesce(new.corrected_text,''));
END;

CREATE TABLE IF NOT EXISTS counters (name TEXT PRIMARY KEY, value INTEGER NOT NULL);
"""

JSON_FIELDS = {"callsigns", "links", "extra"}
NEW_TX_COLUMNS = [("alt_text", "TEXT"), ("alt_model", "TEXT"), ("alt_confidence", "REAL"),
                  ("corrected_text", "TEXT"), ("corrected_ms", "INTEGER"), ("clip_pct", "REAL")]


def _row(r: sqlite3.Row | None) -> dict | None:
    if r is None:
        return None
    d = dict(r)
    for k in JSON_FIELDS & d.keys():
        try:
            d[k] = json.loads(d[k]) if d[k] else ([] if k == "callsigns" else {})
        except (TypeError, ValueError):
            pass
    return d


class Database:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self._migrate()
        self.conn.executescript(SCHEMA)

    def _migrate(self):
        """Bring older databases up to date (new columns; search index that includes corrections)."""
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(transmissions)")}
        if not cols:
            return                                            # fresh database: SCHEMA creates everything
        for name, typ in NEW_TX_COLUMNS:
            if name not in cols:
                self.conn.execute(f"ALTER TABLE transmissions ADD COLUMN {name} {typ}")
        fts_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(tx_fts)")}
        if fts_cols and "corrected_text" not in fts_cols:
            for t in ("tx_ai", "tx_ad", "tx_au"):
                self.conn.execute(f"DROP TRIGGER IF EXISTS {t}")
            self.conn.execute("DROP TABLE tx_fts")
            self.conn.executescript(SCHEMA)
            self.conn.execute("INSERT INTO tx_fts(tx_fts) VALUES ('rebuild')")

    def close(self):
        with self._lock:
            try:
                self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:
                pass
            self.conn.close()

    def backup_to(self, dest: Path):
        """Consistent online copy of the whole database (WAL included) to `dest`."""
        with self._lock:
            out = sqlite3.connect(str(dest))
            try:
                self.conn.backup(out)
            finally:
                out.close()

    def counts(self) -> dict:
        return {t: self._q(f"SELECT count(*) FROM {t}")[0][0]
                for t in ("conversations", "transmissions", "flights", "counters")}

    # ---- generic helpers ----
    def _q(self, sql, args=()):
        with self._lock:
            return self.conn.execute(sql, args).fetchall()

    def _x(self, sql, args=()):
        with self._lock:
            cur = self.conn.execute(sql, args)
            return cur.lastrowid

    # ---- counters ----
    def incr(self, name: str, by: int = 1) -> int:
        with self._lock:
            self.conn.execute(
                "INSERT INTO counters(name,value) VALUES(?,?) "
                "ON CONFLICT(name) DO UPDATE SET value=value+excluded.value", (name, by))
            return self.conn.execute("SELECT value FROM counters WHERE name=?", (name,)).fetchone()[0]

    def counter(self, name: str) -> int:
        r = self._q("SELECT value FROM counters WHERE name=?", (name,))
        return r[0][0] if r else 0

    # ---- conversations ----
    def last_conversation(self) -> dict | None:
        r = self._q("SELECT * FROM conversations ORDER BY ended_ms DESC LIMIT 1")
        return _row(r[0]) if r else None

    def create_conversation(self, started_ms: int, ended_ms: int, started_utc: str) -> int:
        return self._x("INSERT INTO conversations(started_ms, ended_ms, started_utc) VALUES (?,?,?)",
                       (started_ms, ended_ms, started_utc))

    def refresh_conversation(self, conv_id: int):
        """Recompute aggregate fields of a conversation from its transmissions."""
        with self._lock:
            txs = [_row(r) for r in self.conn.execute(
                "SELECT * FROM transmissions WHERE conversation_id=? ORDER BY started_ms", (conv_id,))]
            if not txs:
                return
            calls: list[str] = []
            for t in txs:
                for c in t["callsigns"] or []:
                    if c not in calls:
                        calls.append(c)
            first = txs[0]
            intent = next((t["intent"] for t in txs if t.get("intent") and t["intent"] != "other"), None)
            text = (first.get("clean_text") or first["raw_text"] or "").strip()
            summary = " · ".join(x for x in [
                calls[0] if calls else None,
                intent.upper() if intent else None,
                text[:90] + ("…" if len(text) > 90 else ""),
            ] if x)
            self.conn.execute(
                "UPDATE conversations SET started_ms=?, ended_ms=?, tx_count=?, callsigns=?, summary=? WHERE id=?",
                (txs[0]["started_ms"], max(t["ended_ms"] for t in txs), len(txs), json.dumps(calls),
                 summary, conv_id))

    def get_conversation(self, conv_id: int, with_children=True) -> dict | None:
        r = self._q("SELECT * FROM conversations WHERE id=?", (conv_id,))
        if not r:
            return None
        conv = _row(r[0])
        if with_children:
            conv["transmissions"] = self.transmissions_for(conv_id)
        else:
            conv["matched"] = self._matched_count(conv_id)
        return conv

    def delete_conversation(self, conv_id: int) -> list[str] | None:
        """Delete a conversation with its transmissions and flight matches in one transaction.
        Returns the audio paths (relative to the audio dir) that should be removed, or None if not found."""
        with self._lock:
            if not self.conn.execute("SELECT 1 FROM conversations WHERE id=?", (conv_id,)).fetchone():
                return None
            paths = [r[0] for r in self.conn.execute(
                "SELECT audio_path FROM transmissions WHERE conversation_id=?", (conv_id,))]
            self.conn.execute("BEGIN")
            try:
                self.conn.execute("DELETE FROM flights WHERE transmission_id IN "
                                  "(SELECT id FROM transmissions WHERE conversation_id=?)", (conv_id,))
                self.conn.execute("DELETE FROM transmissions WHERE conversation_id=?", (conv_id,))  # FTS via trigger
                self.conn.execute("DELETE FROM conversations WHERE id=?", (conv_id,))
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
            return paths

    def export_rows(self, after_ms: int | None = None, before_ms: int | None = None) -> list[dict]:
        """Transmissions (oldest first) with their best flight match, for CSV export."""
        sql = ("SELECT t.*, f.registration AS match_registration, f.aircraft_type AS match_type, "
               "f.dist_nm AS match_dist_nm, f.alt_ft AS match_alt_ft, f.score AS match_score "
               "FROM transmissions t LEFT JOIN flights f ON f.id = ("
               "  SELECT id FROM flights WHERE transmission_id = t.id ORDER BY score DESC LIMIT 1) WHERE 1=1")
        args: list = []
        if after_ms is not None:
            sql += " AND t.started_ms >= ?"
            args.append(after_ms)
        if before_ms is not None:
            sql += " AND t.started_ms < ?"
            args.append(before_ms)
        return [_row(r) for r in self._q(sql + " ORDER BY t.started_ms", args)]

    def _matched_count(self, conv_id: int) -> int:
        return self._q("SELECT count(DISTINCT f.transmission_id) FROM flights f JOIN transmissions t "
                       "ON t.id=f.transmission_id WHERE t.conversation_id=?", (conv_id,))[0][0]

    def list_conversations(self, before_ms: int | None = None, after_ms: int | None = None,
                           limit: int = 50) -> list[dict]:
        sql, args = "SELECT * FROM conversations WHERE 1=1", []
        if before_ms is not None:
            sql += " AND started_ms < ?"
            args.append(before_ms)
        if after_ms is not None:
            sql += " AND started_ms >= ?"
            args.append(after_ms)
        sql += " ORDER BY started_ms DESC LIMIT ?"
        args.append(limit)
        out = []
        for r in self._q(sql, args):
            c = _row(r)
            c["matched"] = self._matched_count(c["id"])
            out.append(c)
        return out

    # ---- transmissions ----
    def insert_transmission(self, **f) -> int:
        f = dict(f)
        f["callsigns"] = json.dumps(f.get("callsigns") or [])
        cols = ",".join(f)
        return self._x(f"INSERT INTO transmissions({cols}) VALUES ({','.join('?' * len(f))})",
                       tuple(f.values()))

    def update_transmission(self, tx_id: int, **f):
        if "callsigns" in f:
            f["callsigns"] = json.dumps(f["callsigns"] or [])
        sets = ",".join(f"{k}=?" for k in f)
        self._x(f"UPDATE transmissions SET {sets} WHERE id=?", (*f.values(), tx_id))

    def get_transmission(self, tx_id: int, with_flights=True) -> dict | None:
        r = self._q("SELECT * FROM transmissions WHERE id=?", (tx_id,))
        if not r:
            return None
        t = _row(r[0])
        if with_flights:
            t["flights"] = self.flights_for(tx_id)
        return t

    def transmissions_for(self, conv_id: int) -> list[dict]:
        out = []
        for r in self._q("SELECT * FROM transmissions WHERE conversation_id=? ORDER BY started_ms", (conv_id,)):
            t = _row(r)
            t["flights"] = self.flights_for(t["id"])
            out.append(t)
        return out

    def search(self, q: str, limit: int = 100) -> list[dict]:
        # Quote each term so user input can't break FTS syntax.
        terms = [t.replace('"', '') for t in q.split() if t.strip()]
        if not terms:
            return []
        fts = " ".join(f'"{t}"*' for t in terms)
        rows = self._q("SELECT t.* FROM tx_fts JOIN transmissions t ON t.id = tx_fts.rowid "
                       "WHERE tx_fts MATCH ? ORDER BY t.started_ms DESC LIMIT ?", (fts, limit))
        out = []
        for r in rows:
            t = _row(r)
            t["flights"] = self.flights_for(t["id"])
            out.append(t)
        return out

    def corrected(self) -> list[dict]:
        """Transmissions the user has corrected, with both model hypotheses (for scoring the models)."""
        return [_row(r) for r in self._q(
            "SELECT id, model, raw_text, alt_model, alt_text, corrected_text FROM transmissions "
            "WHERE corrected_text IS NOT NULL AND corrected_text != '' ORDER BY started_ms")]

    # ---- flights ----
    def insert_flight(self, **f) -> int:
        f = dict(f)
        f["links"] = json.dumps(f.get("links") or {})
        f["extra"] = json.dumps(f.get("extra") or {})
        cols = ",".join(f)
        return self._x(f"INSERT INTO flights({cols}) VALUES ({','.join('?' * len(f))})", tuple(f.values()))

    def flights_for(self, tx_id: int) -> list[dict]:
        return [_row(r) for r in self._q("SELECT * FROM flights WHERE transmission_id=? ORDER BY score DESC",
                                         (tx_id,))]

    # ---- stats ----
    def stats(self) -> dict:
        r = self._q("SELECT count(*), coalesce(sum(audio_bytes),0), coalesce(sum(duration_s),0) FROM transmissions")[0]
        return {
            "transmissions": r[0],
            "audio_bytes": r[1],
            "audio_seconds": round(r[2], 1),
            "conversations": self._q("SELECT count(*) FROM conversations")[0][0],
            "flights_matched": self._q("SELECT count(DISTINCT transmission_id) FROM flights")[0][0],
            "static_rejects": self.counter("static_rejects"),
        }
