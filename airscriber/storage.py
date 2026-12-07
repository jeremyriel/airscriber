"""Where AirScriber keeps its library (database, audio, CSV exports), and moving it between drives.

Layout of a data folder:
    <root>/airscriber.db      SQLite (transcripts, conversations, ADS-B matches, counters)
    <root>/audio/YYYY/MM/DD/  Opus recordings
    <root>/exports/           CSV exports
Logs always stay in the local project data/logs folder so the app can still log when an
external drive is missing.
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
import shutil
import sqlite3
import string
import threading
from pathlib import Path
from typing import Callable

from . import config

log = logging.getLogger("storage")

DEFAULT_ROOT = config.DATA_DIR
SETTINGS_FILE = config.SETTINGS_FILE
DB_NAME = "airscriber.db"
SUBDIRS = ("audio", "exports")
MODES = ("move", "copy", "switch")
_DRIVE_TYPES = {2: "removable", 3: "fixed", 4: "network", 5: "cdrom", 6: "ramdisk"}


# --------------------------------------------------------------------------- settings file
def load_settings() -> dict:
    try:
        return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        log.exception("settings.json unreadable; using defaults")
        return {}


def save_settings(**changes) -> dict:
    s = load_settings()
    s.update(changes)
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=2), encoding="utf-8")
    os.replace(tmp, SETTINGS_FILE)
    return s


# --------------------------------------------------------------------------- drive helpers
def drive_info(path: Path) -> dict:
    """Free/total bytes plus (on Windows) drive letter, volume label and type."""
    info: dict = {"free": None, "total": None, "label": None, "type": None, "anchor": path.anchor or None}
    try:
        u = shutil.disk_usage(path)
        info["free"], info["total"] = u.free, u.total
    except OSError:
        pass
    if os.name == "nt" and path.anchor:
        anchor = path.anchor if path.anchor.endswith("\\") else path.anchor + "\\"
        try:
            info["type"] = _DRIVE_TYPES.get(ctypes.windll.kernel32.GetDriveTypeW(anchor), "unknown")
            buf = ctypes.create_unicode_buffer(261)
            if ctypes.windll.kernel32.GetVolumeInformationW(anchor, buf, 261, None, None, None, None, 0):
                info["label"] = buf.value or None
        except Exception:  # noqa: BLE001
            pass
    return info


def list_drives() -> list[dict]:
    if os.name == "nt":
        roots = os.listdrives() if hasattr(os, "listdrives") else [f"{c}:\\" for c in string.ascii_uppercase
                                                                     if os.path.exists(f"{c}:\\")]
    else:
        roots = ["/"] + [str(p) for base in ("/Volumes", "/media", "/mnt") if os.path.isdir(base)
                         for p in Path(base).iterdir() if p.is_dir()]
    out = []
    for r in roots:
        d = drive_info(Path(r))
        if d["type"] == "cdrom" or d["total"] is None:
            continue
        out.append({"path": r, **d})
    return out


def writable(path: Path) -> bool:
    probe = path / ".airscriber_write_test"
    try:
        probe.write_bytes(b"ok")
        probe.unlink()
        return True
    except OSError:
        return False


def tree_files(root: Path) -> list[Path]:
    """All files under the library subfolders, relative to root."""
    out = []
    for sub in SUBDIRS:
        base = root / sub
        if base.is_dir():
            out += [p.relative_to(root) for p in base.rglob("*") if p.is_file()]
    return out


def library_bytes(root: Path) -> int:
    n = sum((root / f).stat().st_size for f in tree_files(root))
    for suffix in ("", "-wal", "-shm"):
        p = root / (DB_NAME + suffix)
        if p.exists():
            n += p.stat().st_size
    return n


def _inside(a: Path, b: Path) -> bool:
    """True if a is b or inside b."""
    return a == b or b in a.parents


# --------------------------------------------------------------------------- storage state
class Storage:
    def __init__(self):
        self.configured = Path(load_settings().get("data_dir") or DEFAULT_ROOT)
        self.fallback = False
        self.warning: str | None = None
        self.last_error: str | None = None
        root = self.configured
        if root != DEFAULT_ROOT and not (root.is_dir() and (root / DB_NAME).exists() and writable(root)):
            self.fallback = True
            self.warning = (f"Storage location {root} is not available (drive missing or disconnected?). "
                            f"Recording to the local fallback folder {DEFAULT_ROOT} until it is reconnected.")
            log.error(self.warning)
            root = DEFAULT_ROOT
        self.set_root(root)

    def set_root(self, root: Path):
        self.root = root
        self.db_path = root / DB_NAME
        self.audio = root / "audio"
        self.exports = root / "exports"
        for d in (root, self.audio, self.exports):
            d.mkdir(parents=True, exist_ok=True)

    def adopt(self, root: Path):
        """Make `root` the active and configured location (after a successful relocation)."""
        self.set_root(root)
        self.configured = root
        self.fallback, self.warning, self.last_error = False, None, None
        save_settings(data_dir=None if root == DEFAULT_ROOT else str(root))

    def available(self) -> bool:
        return self.root.is_dir() and self.db_path.exists()

    def status(self) -> dict:
        ok = self.available()
        return {
            "path": str(self.root), "configured": str(self.configured), "default": str(DEFAULT_ROOT),
            "is_default": self.root == DEFAULT_ROOT, "fallback": self.fallback, "ok": ok,
            "warning": self.warning if ok else f"Storage location {self.root} is not reachable; "
                                               "new recordings cannot be saved.",
            "last_error": self.last_error, "drive": drive_info(self.root) if ok else None,
            "logs": str(config.LOG_DIR),
        }


# --------------------------------------------------------------------------- browsing / validation
def browse(path: str | None, current: Path) -> dict:
    p = Path(path).expanduser() if path else current
    if not p.is_absolute():
        raise ValueError("Path must be absolute (for example E:\\AirScriber).")
    p = Path(os.path.normpath(p))
    if not p.is_dir():
        raise FileNotFoundError(f"Folder not found: {p}")
    dirs = []
    try:
        for e in sorted(os.scandir(p), key=lambda e: e.name.lower()):
            if e.name.startswith((".", "$")) or e.name in ("System Volume Information",):
                continue
            try:
                if e.is_dir():
                    dirs.append(e.name)
            except OSError:
                continue
    except PermissionError:
        raise PermissionError(f"Access denied: {p}")
    parent = str(p.parent) if p.parent != p else None
    return {"path": str(p), "parent": parent, "dirs": dirs, "drives": list_drives(), "drive": drive_info(p),
            "writable": writable(p), "has_library": (p / DB_NAME).exists(), "is_current": p == current}


def check_target(target: str, mode: str, current: Path, needed_bytes: int) -> Path:
    """Validate a relocation request. Returns the normalized target or raises ValueError."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    if not target or not Path(target).is_absolute():
        raise ValueError("Choose an absolute folder path (for example E:\\AirScriber).")
    dst = Path(os.path.normpath(target))
    if not Path(dst.anchor).exists():
        raise ValueError(f"Drive {dst.anchor} is not connected.")
    cur = Path(os.path.normpath(current))
    if dst == cur:
        raise ValueError("That folder is already the active storage location.")
    if mode in ("move", "copy") and (_inside(dst, cur) or _inside(cur, dst)):
        raise ValueError("The new folder can't be inside the current data folder (or contain it).")
    if drive_info(dst)["type"] == "network":
        raise ValueError("Network drives aren't supported: SQLite databases can corrupt over network shares. "
                         "Use a local or USB drive.")
    try:
        dst.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise ValueError(f"Can't create {dst}: {e.strerror or e}")
    if not writable(dst):
        raise ValueError(f"{dst} is not writable.")
    has_lib = (dst / DB_NAME).exists()
    if mode in ("move", "copy"):
        if has_lib:
            raise ValueError("That folder already contains an AirScriber library. Use “Switch” to use it, "
                             "or pick an empty folder.")
        if any((dst / s).exists() and any((dst / s).iterdir()) for s in SUBDIRS):
            raise ValueError("That folder already contains audio/exports files. Pick an empty folder.")
        free = drive_info(dst)["free"]
        if free is not None and free < needed_bytes * 1.1 + 50_000_000:
            raise ValueError(f"Not enough free space on {dst.anchor}: need about "
                             f"{(needed_bytes * 1.1 + 50e6) / 1e9:.2f} GB, {free / 1e9:.2f} GB free.")
    return dst


# --------------------------------------------------------------------------- relocation
def _copy_files(files: list[Path], src: Path, dst: Path, progress: Callable[[dict], None], state: dict):
    for rel in files:
        s, d = src / rel, dst / rel
        size = s.stat().st_size
        if not (d.exists() and d.stat().st_size == size):
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(s, d)
        state["files_done"] += 1
        state["bytes_done"] += size
        if state["files_done"] % 25 == 0:
            progress(dict(state))


def relocate(db, lock: threading.RLock, src: Path, dst: Path, mode: str,
             progress: Callable[[dict], None], open_db: Callable[[Path], object],
             commit: Callable[[object], None]) -> list[Path]:
    """Copy/move the library from src to dst (or just switch to dst).

    Audio is copied first without holding `lock` so recording continues; the final pass (files that
    appeared meanwhile + the database backup + verification + `commit(new_db)`) runs under `lock`,
    which pauses saving of new transmissions for a moment so nothing lands in the old library.
    Returns the source files to delete afterwards ("move" only; deleted only after verification).
    """
    state = {"phase": "scanning", "files_done": 0, "files_total": 0, "bytes_done": 0, "bytes_total": 0}
    if mode == "switch":
        with lock:
            progress({**state, "phase": "switching"})
            commit(open_db(dst / DB_NAME))
        return []

    files = tree_files(src)
    state.update(files_total=len(files), bytes_total=sum((src / f).stat().st_size for f in files),
                 phase="copying audio")
    progress(dict(state))
    _copy_files(files, src, dst, progress, state)                # pass 1: bulk copy, recording continues

    with lock:                                                   # pass 2: quiesced
        state["phase"] = "copying database"
        progress(dict(state))
        late = [f for f in tree_files(src) if not (dst / f).exists()]   # recorded during pass 1
        state["files_total"] += len(late)
        state["bytes_total"] += sum((src / f).stat().st_size for f in late)
        _copy_files(late, src, dst, progress, state)
        tmp = dst / (DB_NAME + ".partial")
        if tmp.exists():
            tmp.unlink()
        db.backup_to(tmp)

        state["phase"] = "verifying"
        progress(dict(state))
        con = sqlite3.connect(str(tmp))
        try:
            if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("database copy failed its integrity check")
            got = {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                   for t in ("conversations", "transmissions", "flights", "counters")}
        finally:
            con.close()
        if got != db.counts():
            raise RuntimeError(f"database copy mismatch: {got} vs {db.counts()}")
        src_files = tree_files(src)
        bad = [f for f in src_files if not (dst / f).exists()
               or (dst / f).stat().st_size != (src / f).stat().st_size]
        if bad:
            raise RuntimeError(f"{len(bad)} files did not copy correctly (first: {bad[0]})")
        os.replace(tmp, dst / DB_NAME)
        commit(open_db(dst / DB_NAME))
    return src_files if mode == "move" else []


def remove_old(src: Path, files: list[Path]):
    """Delete the moved originals (database + library files) and prune empty folders."""
    for rel in files:
        try:
            (src / rel).unlink()
        except OSError:
            log.warning("could not delete %s", src / rel)
    for suffix in ("", "-wal", "-shm"):
        try:
            (src / (DB_NAME + suffix)).unlink(missing_ok=True)
        except OSError:
            log.warning("could not delete %s", src / (DB_NAME + suffix))
    for sub in SUBDIRS:
        prune_empty(src / sub, keep=src / sub)


def prune_empty(start: Path, keep: Path):
    """Remove empty directories below `keep` (bottom-up), never `keep` itself."""
    if not start.exists():
        return
    for d in sorted((p for p in start.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        try:
            d.rmdir()
        except OSError:
            pass
    while start != keep and keep in start.parents:
        try:
            start.rmdir()
        except OSError:
            break
        start = start.parent
