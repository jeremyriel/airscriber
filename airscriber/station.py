"""Station identity: the airport and frequency being logged (Settings > STATION).

AirScriber never tunes the radio. The frequency is a label stored with the log, shown in the header and
written into exports. The airport lookup fills in name, coordinates, runways and published frequencies
from the FAA airport data served by aviationweather.gov (US government, public domain).
"""
from __future__ import annotations

import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from . import config, storage

LOOKUP_URL = "https://aviationweather.gov/api/data/airport?ids={icao}&format=json"
FREQ_TYPES = {"LCL/P": "Tower", "LCL/S": "Tower", "GND/P": "Ground", "GND/S": "Ground", "D-ATIS": "ATIS",
              "ATIS": "ATIS", "CTAF": "CTAF", "UNIC": "UNICOM", "APCH/P": "Approach", "DEP/P": "Departure",
              "CD/P": "Clearance", "AWOS": "AWOS", "ASOS": "ASOS"}


def _clean(s, n: int) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()[:n]


def validate(d: dict) -> dict:
    """Clean a station dict from the UI. Raises ValueError with a message for the user."""
    if not isinstance(d, dict):
        raise ValueError("Station settings are not valid.")
    name = re.sub(r"[^A-Za-z0-9]", "", str(d.get("name") or "")).upper()[:6]
    if not name:
        raise ValueError("Enter the airport identifier, for example KORD.")
    freq = str(d.get("frequency") or "").strip()
    try:
        f = float(freq)
    except ValueError:
        raise ValueError("Frequency must be a number in MHz, for example 120.750.") from None
    if not 30 <= f <= 400:
        raise ValueError("Frequency must be between 30 and 400 MHz.")
    try:
        lat, lon = float(d.get("lat")), float(d.get("lon"))
    except (TypeError, ValueError):
        raise ValueError("Latitude and longitude must be numbers.") from None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Latitude must be -90 to 90 and longitude -180 to 180.")
    tz = _clean(d.get("timezone"), 64) or "UTC"
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"Unknown time zone {tz!r}. Use a name like America/Chicago.") from None
    runways = d.get("runways") or []
    if isinstance(runways, str):
        runways = [r for r in re.split(r"[,\s]+", runways) if r]
    runways = [_clean(r, 12).upper() for r in runways][:20]
    vocab = d.get("vocabulary") or []
    if isinstance(vocab, str):
        vocab = [v for v in (x.strip() for x in vocab.split(",")) if v]
    vocab = [_clean(v, 40) for v in vocab][:30]
    return {
        "name": name,
        "airport": _clean(d.get("airport"), 80),
        "city": _clean(d.get("city"), 80),
        "frequency": f"{f:.3f}",
        "facility": _clean(d.get("facility"), 24) or "Tower",
        "description": _clean(d.get("description"), 80),
        "runways": runways,
        "lat": round(lat, 6),
        "lon": round(lon, 6),
        "timezone": tz,
        "vocabulary": vocab,
    }


def save(d: dict) -> dict:
    st = validate(d)
    storage.save_settings(station=st)
    return st


def reset() -> None:
    storage.save_settings(station=None)


ABBREV = {"INTL": "International", "RGNL": "Regional", "MUNI": "Municipal", "FLD": "Field", "ARPT": "Airport",
          "CO": "County", "MEM": "Memorial", "EXEC": "Executive", "APT": "Airport", "ST": "St."}


def _title(s: str) -> str:
    """FAA names arrive in capitals with abbreviations: 'CHICAGO O'HARE INTL' -> "Chicago O'Hare International"."""
    def word(w: str) -> str:
        if w.upper() in ABBREV:
            return ABBREV[w.upper()]
        return re.sub(r"[A-Za-z]+", lambda m: m.group(0).capitalize(), w.lower())
    return " ".join(word(w) for w in re.sub(r"\s+", " ", s).strip().split(" ") if w)


def lookup(icao: str, timeout: float = 15.0) -> dict:
    """Airport facts for an ICAO identifier, shaped like the station settings plus a frequency list."""
    icao = re.sub(r"[^A-Za-z0-9]", "", icao or "").upper()[:6]
    if not icao:
        raise ValueError("Enter an airport identifier.")
    r = httpx.get(LOOKUP_URL.format(icao=icao), timeout=timeout, headers={"User-Agent": "AirScriber"})
    r.raise_for_status()
    rows = r.json() if r.content.strip() else []
    if not rows:
        raise LookupError(f"No airport found for {icao}.")
    a = rows[0]
    raw_name = a.get("name") or icao
    city, _, airport = raw_name.partition("/") if "/" in raw_name else ("", "", raw_name)
    freqs = []
    for part in (a.get("freqs") or "").split(";"):
        kind, _, mhz = part.partition(",")
        try:
            mhz_f = float(mhz)
        except ValueError:
            continue
        item = {"type": FREQ_TYPES.get(kind.strip(), kind.strip()), "code": kind.strip(), "mhz": f"{mhz_f:.3f}"}
        if item not in freqs:
            freqs.append(item)
    runways = [rw["id"] for rw in a.get("runways") or [] if rw.get("id") and not str(rw["id"]).startswith("H")]
    state = a.get("state") or ""
    return {
        "name": a.get("icaoId") or icao,
        "airport": _title(airport),
        "city": ", ".join(x for x in (_title(city), state) if x),
        "lat": a.get("lat"),
        "lon": a.get("lon"),
        "runways": runways,
        "towered": a.get("tower") == "T",
        "frequencies": freqs,
        "source": "FAA via aviationweather.gov",
    }


def defaults() -> dict:
    return dict(config.STATION_DEFAULTS)
