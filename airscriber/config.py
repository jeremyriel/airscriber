"""Configuration loading.

config.toml at the project root holds the defaults. Two environment variables let a second copy run
side by side (the demo uses both):
  AIRSCRIBER_CONFIG  path to a different config file
  AIRSCRIBER_DATA    path to a different data folder (database, audio, logs, settings.json)
An optional config.local.toml next to config.toml overrides any of its values and is never committed.
The station identity (airport, frequency, coordinates) can also be edited in Settings > STATION.
Those edits are saved in settings.json under "station" and override config.toml.
"""
from __future__ import annotations

import hashlib
import json
import os
import tomllib
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
_DATA_ENV = os.environ.get("AIRSCRIBER_DATA")
DATA_DIR = Path(_DATA_ENV).resolve() if _DATA_ENV else ROOT / "data"
AUDIO_DIR = DATA_DIR / "audio"
LOG_DIR = DATA_DIR / "logs"
WEB_DIR = ROOT / "web"
MODELS_DIR = ROOT / "models"
# Identifies this copy of AirScriber. Two copies on one computer must never adopt or stop each other's server.
INSTALL_ID = hashlib.sha1(str(ROOT).lower().encode()).hexdigest()[:12]
LOCAL_CONFIG = ROOT / "config.local.toml"      # optional, untracked overrides (port, devices, paths)
# A normal install keeps settings.json at the project root. A separate data folder gets its own
# settings file, so the demo never touches the real station's settings.
SETTINGS_FILE = (DATA_DIR / "settings.json") if _DATA_ENV else (ROOT / "settings.json")

STATION_DEFAULTS = {
    "name": "KORD",
    "airport": "Chicago O'Hare International",
    "city": "Chicago, Illinois",
    "frequency": "120.750",
    "facility": "Tower",
    "description": "O'Hare Tower",
    "runways": ["04L/22R", "04R/22L", "09C/27C", "09L/27R", "09R/27L", "10C/28C", "10L/28R", "10R/28L"],
    "lat": 41.9769,
    "lon": -87.9081,
    "timezone": "America/Chicago",
    "vocabulary": ["O'Hare", "Chicago"],
}
STATION_KEYS = tuple(STATION_DEFAULTS)
PRODUCT_DEFAULTS = {
    "name": "AirScriber",
    "slug": "airscriber",
    "profile": "airband",
    "tagline": "Airband reception and logging software",
    "logo": "logo-lockup.svg",
}


def _ns(d):
    if isinstance(d, dict):
        return SimpleNamespace(**{k: _ns(v) for k, v in d.items()})
    return d


def _merge(base: dict, over: dict) -> dict:
    for k, v in over.items():
        base[k] = _merge(dict(base.get(k) or {}), v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return base


def saved_station() -> dict:
    try:
        st = json.loads(SETTINGS_FILE.read_text(encoding="utf-8")).get("station")
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def load(path: Path | None = None) -> SimpleNamespace:
    path = path or Path(os.environ.get("AIRSCRIBER_CONFIG") or ROOT / "config.toml")
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    if LOCAL_CONFIG.exists() and not os.environ.get("AIRSCRIBER_CONFIG"):
        with open(LOCAL_CONFIG, "rb") as f:
            raw = _merge(raw, tomllib.load(f))
    for d in (DATA_DIR, AUDIO_DIR, LOG_DIR):
        d.mkdir(parents=True, exist_ok=True)
    station = {**STATION_DEFAULTS, **raw.get("station", {})}
    raw["station_file"] = dict(station)             # config.toml values, used by "reset" in Settings > STATION
    station.update({k: v for k, v in saved_station().items() if k in STATION_KEYS})
    raw["station"] = station
    raw["product"] = {**PRODUCT_DEFAULTS, **raw.get("product", {})}
    cfg = _ns(raw)
    cfg.station = SimpleNamespace(**station)
    cfg.raw = raw
    cfg.demo = bool(os.environ.get("AIRSCRIBER_DEMO"))
    return cfg


def resolve_path(p: str) -> Path:
    path = Path(p)
    return path if path.is_absolute() else ROOT / path
