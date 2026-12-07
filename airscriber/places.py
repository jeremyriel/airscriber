"""Radar places: labelled map points (home, airports, landmarks) edited in Settings > RADAR.

Saved in settings.json as "places". One place is the radar CENTER (where the ADS-B search and the
"NM from" distances are measured from); one is the FIELD (the airport whose radio traffic is logged -
used to score which aircraft a heard callsign belongs to). Defaults come from config.toml
[home] and [station], so a fresh install shows HOME and the station airport.
"""
from __future__ import annotations

import re

from . import storage

KINDS = ("home", "airport", "landmark")
MAX_PLACES = 30


def defaults(cfg) -> list[dict]:
    st = cfg.station
    home = getattr(cfg, "home", None)
    out = []
    if home:
        out.append({"id": "home", "label": getattr(home, "label", "HOME"), "lat": home.lat, "lon": home.lon,
                    "kind": "home", "center": True, "field": False})
    out.append({"id": "field", "label": getattr(st, "name", "FIELD"), "lat": st.lat, "lon": st.lon,
                "kind": "airport", "center": not home, "field": True})
    return out


def parse_coords(text: str) -> tuple[float, float] | None:
    """'41.8708, -87.6505' (Google Maps copy) or '41.8708 -87.6505' -> (lat, lon)."""
    nums = re.findall(r"[-+]?\d+(?:\.\d+)?", text or "")
    if len(nums) != 2:
        return None
    lat, lon = float(nums[0]), float(nums[1])
    return (lat, lon) if -90 <= lat <= 90 and -180 <= lon <= 180 else None


def validate(places) -> list[dict]:
    """Clean a list from the UI; raises ValueError with a message for the user."""
    if not isinstance(places, list) or not places:
        raise ValueError("Add at least one place.")
    if len(places) > MAX_PLACES:
        raise ValueError(f"At most {MAX_PLACES} places.")
    out, ids = [], set()
    for i, p in enumerate(places, 1):
        if not isinstance(p, dict):
            raise ValueError(f"Place {i} is not valid.")
        label = re.sub(r"\s+", " ", str(p.get("label") or "")).strip()[:24]
        if not label:
            raise ValueError(f"Place {i} needs a label.")
        try:
            lat, lon = float(p.get("lat")), float(p.get("lon"))
        except (TypeError, ValueError):
            raise ValueError(f"{label}: latitude/longitude must be numbers.") from None
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError(f"{label}: latitude must be -90..90 and longitude -180..180.")
        kind = p.get("kind") if p.get("kind") in KINDS else "landmark"
        pid = re.sub(r"[^\w-]", "", str(p.get("id") or ""))[:40] or f"p{i}"
        while pid in ids:
            pid += "x"
        ids.add(pid)
        out.append({"id": pid, "label": label, "lat": lat, "lon": lon, "kind": kind,
                    "center": bool(p.get("center")), "field": bool(p.get("field"))})
    for flag, what in (("center", "radar center"), ("field", "radio field")):
        n = sum(p[flag] for p in out)
        if n != 1:
            raise ValueError(f"Choose exactly one {what} (currently {n}).")
    return out


def load(cfg) -> list[dict]:
    saved = storage.load_settings().get("places")
    if saved:
        try:
            return validate(saved)
        except ValueError:
            pass
    return defaults(cfg)


def save(places: list[dict]) -> list[dict]:
    places = validate(places)
    storage.save_settings(places=places)
    return places


def center(places: list[dict]) -> dict:
    return next(p for p in places if p["center"])


def field(places: list[dict]) -> dict:
    return next(p for p in places if p["field"])
