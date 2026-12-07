"""Match heard callsigns against live public ADS-B data around the station."""
from __future__ import annotations

import logging
import math
import re
import threading
import time

import httpx

from .callsign import normalize

log = logging.getLogger("flights")
UA = {"User-Agent": "AirScriber/1.0 (airband logger)"}


def haversine_nm(lat1, lon1, lat2, lon2) -> float:
    r = 3440.065
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def score(ac: dict, heard: dict) -> float:
    """Score how well an ADS-B aircraft matches a heard callsign dict (from callsign.extract)."""
    cs = normalize(heard["callsign"])
    reg = normalize(ac.get("r", ""))
    flight = normalize(ac.get("flight", ""))
    actype = (ac.get("t") or "").upper()
    s = 0.0
    if heard["kind"] in ("tail", "airline"):
        if cs and (cs == reg or cs == flight):
            s = 100
        elif heard["kind"] == "tail" and len(cs) >= 4 and (reg.endswith(cs[1:]) or flight.endswith(cs[1:])):
            s = 80
    else:  # partial tail
        if len(cs) >= 2 and (reg.endswith(cs) or flight.endswith(cs)):
            s = 65 + min(len(cs), 5) * 2
    if s == 0:
        return 0.0
    prefixes = heard.get("type_prefixes") or []
    if prefixes and actype:
        s += 15 if any(actype.startswith(p) for p in prefixes) else -25
    d = ac.get("_dist_field", ac.get("_dist_nm"))   # distance from the airport
    if d is not None:
        s += 10 if d < 15 else (0 if d < 30 else -10)
    alt = ac.get("alt_baro")
    if isinstance(alt, (int, float)) and alt < 6000:
        s += 5
    elif alt == "ground":
        s += 5
    if (ac.get("seen") or 0) > 60:
        s -= 15
    return s


BACKOFF_BASE_S = 30
BACKOFF_MAX_S = 900
STALE_S = 45          # snapshot older than this -> radar shows STALE
OFFLINE_S = 300       # no successful fetch for this long -> radar empties and shows OFFLINE
MAX_POS_AGE_S = 60    # drop aircraft whose last position report is older than this
OPENSKY_MIN_INTERVAL_S = 240
_NNUM = re.compile(r"^N[0-9][0-9A-Z]{0,4}$")


class Source:
    """One ADS-B endpoint with its own backoff state."""

    def __init__(self, name: str, url: str, kind: str = "readsb", min_interval_s: float = 0.0):
        self.name, self.url, self.kind, self.min_interval_s = name, url, kind, min_interval_s
        self.fails = 0
        self.backoff_until = 0.0          # monotonic
        self.last_try = -1e9              # monotonic
        self.last_error: str | None = None

    def ready(self, now: float) -> bool:
        return now >= self.backoff_until and now - self.last_try >= self.min_interval_s

    def failed(self, now: float, err: str, retry_after: float | None) -> bool:
        """Record a failure; returns True on the first failure (a state change worth logging)."""
        first = self.fails == 0
        self.fails += 1
        delay = retry_after if retry_after else min(BACKOFF_BASE_S * 2 ** (self.fails - 1), BACKOFF_MAX_S)
        self.backoff_until = now + delay
        self.last_error = err
        return first

    def succeeded(self) -> bool:
        recovered = self.fails > 0
        self.fails, self.backoff_until, self.last_error = 0, 0.0, None
        return recovered

    def state(self, now: float) -> dict:
        return {"name": self.name, "ok": self.fails == 0, "fails": self.fails, "error": self.last_error,
                "retry_in_s": max(0, round(self.backoff_until - now)) if self.fails else 0}


def _retry_after(resp) -> float | None:
    try:
        v = float(resp.headers.get("retry-after", ""))
        return max(5.0, min(v, BACKOFF_MAX_S))
    except (TypeError, ValueError):
        return None


def bbox(lat: float, lon: float, radius_nm: float) -> tuple[float, float, float, float]:
    dlat = radius_nm / 60.0
    dlon = radius_nm / (60.0 * max(math.cos(math.radians(lat)), 0.01))
    return lat - dlat, lon - dlon, lat + dlat, lon + dlon


def from_opensky(states: list, now_epoch: float) -> list[dict]:
    """Convert OpenSky /states/all rows into the readsb-style dicts used everywhere else."""
    out = []
    for st in states or []:
        try:
            icao, callsign, _country, t_pos, last_contact, lon, lat, baro_m, on_ground, vel, track = st[:11]
        except (TypeError, ValueError):
            continue
        if lat is None or lon is None:
            continue
        cs = (callsign or "").strip()
        out.append({
            "hex": (icao or "").lower(), "flight": cs, "r": cs if _NNUM.match(cs) else None, "t": None,
            "alt_baro": "ground" if on_ground else (round(baro_m * 3.28084) if baro_m is not None else None),
            "gs": round(vel * 1.943844, 1) if vel is not None else None, "track": track,
            "lat": lat, "lon": lon, "seen": max(0.0, round(now_epoch - (last_contact or now_epoch), 1)),
            "seen_pos": max(0.0, round(now_epoch - (t_pos or last_contact or now_epoch), 1)),
            "squawk": st[14] if len(st) > 14 else None,
        })
    return out


class FlightTracker:
    """Polls public ADS-B in the background (one request per poll, whatever the number of viewers),
    backs off rate-limited sources, and serves the latest snapshot to the radar and callsign matching."""

    def __init__(self, cfg, home: tuple[float, float], field: tuple[float, float], clock,
                 on_update=None, transport=None):
        self.cfg, self.clock, self.on_update = cfg, clock, on_update
        self.lat, self.lon = home
        self.field_lat, self.field_lon = field
        self.radius = cfg.radius_nm
        self.places: list[dict] = []          # labelled map points for the radar (Settings > RADAR)
        self.sources = self._build_sources()
        self._cache: list[dict] = []
        self._fetched_mono: float | None = None
        self._fetched_epoch: float | None = None
        self._source: str | None = None
        self._lock = threading.Lock()
        self._hexdb: dict[str, dict] = {}
        self._adsbdb: dict[tuple, tuple] = {}
        self.error: str | None = None
        self.client = httpx.Client(timeout=10, headers=UA, follow_redirects=True, transport=transport)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="adsb-poll", daemon=True)

    def _build_sources(self) -> list[Source]:
        sources = [Source(u.split("/")[2], u.format(lat=self.lat, lon=self.lon, radius=self.radius))
                   for u in self.cfg.sources]
        if getattr(self.cfg, "opensky_fallback", False):
            la0, lo0, la1, lo1 = bbox(self.lat, self.lon, self.radius)
            sources.append(Source(
                "opensky-network.org", f"https://opensky-network.org/api/states/all?lamin={la0:.4f}&lomin={lo0:.4f}"
                f"&lamax={la1:.4f}&lomax={lo1:.4f}", kind="opensky", min_interval_s=OPENSKY_MIN_INTERVAL_S))
        return sources

    def set_location(self, home: tuple[float, float], field: tuple[float, float]):
        """Move the radar center / radio field (Settings > RADAR). Keeps backoff state of each source."""
        with self._lock:
            moved = (self.lat, self.lon) != tuple(home)
            self.lat, self.lon = home
            self.field_lat, self.field_lon = field
            if moved:
                old = {s.name: s for s in self.sources}
                self.sources = self._build_sources()
                for s in self.sources:                    # don't forget a source is rate-limiting us
                    if s.name in old:
                        o = old[s.name]
                        s.fails, s.backoff_until, s.last_try = o.fails, o.backoff_until, o.last_try
                        s.last_error = getattr(o, "last_error", None)
                self._cache, self._fetched_mono = [], None
            else:
                for ac in self._cache:
                    ac["_dist_field"] = round(haversine_nm(self.field_lat, self.field_lon, ac["lat"], ac["lon"]), 1)

    # ---- polling ----
    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _loop(self):
        while not self._stop.is_set():
            try:
                if self.refresh() and self.on_update:
                    self.on_update(self.radar())
            except Exception:  # noqa: BLE001
                log.exception("ADS-B poll crashed")
            self._stop.wait(getattr(self.cfg, "poll_s", 10))

    def age_s(self) -> float | None:
        return None if self._fetched_mono is None else time.monotonic() - self._fetched_mono

    def refresh(self) -> bool:
        """Try the sources in order, skipping ones that are backing off. True if new data arrived."""
        with self._lock:
            now = time.monotonic()
            primaries_down = all(not s.ready(now) for s in self.sources if s.kind != "opensky")
            for src in self.sources:
                if (src.kind == "opensky" and not primaries_down) or not src.ready(now):
                    continue
                src.last_try = now
                try:
                    r = self.client.get(src.url)
                    r.raise_for_status()
                    data = r.json()
                    if src.kind == "opensky":
                        acs = from_opensky(data.get("states"), self.clock.epoch())
                    else:
                        acs = data.get("ac") or data.get("aircraft") or []
                except Exception as e:  # noqa: BLE001
                    resp = getattr(e, "response", None)
                    msg = (f"HTTP {resp.status_code}" if resp is not None else (str(e) or type(e).__name__))[:120]
                    if src.failed(now, msg, _retry_after(resp) if resp is not None else None):
                        log.warning("ADS-B source %s failed (%s); backing off %ds", src.name, msg,
                                    round(src.backoff_until - now))
                    continue
                if src.succeeded():
                    log.info("ADS-B source %s recovered", src.name)
                self._store(acs, src.name)
                self.error = None
                return True
            down = [s for s in self.sources if s.fails]
            if down:
                self.error = "; ".join(f"{s.name}: {s.last_error}" for s in down)
            return False

    def _store(self, acs: list[dict], source: str):
        keep = []
        for ac in acs:
            if ac.get("lat") is None or ac.get("lon") is None:
                continue
            pos_age = ac.get("seen_pos") if ac.get("seen_pos") is not None else (ac.get("seen") or 0)
            if pos_age > MAX_POS_AGE_S:
                continue
            ac["_dist_nm"] = round(haversine_nm(self.lat, self.lon, ac["lat"], ac["lon"]), 1)
            ac["_dist_field"] = round(haversine_nm(self.field_lat, self.field_lon, ac["lat"], ac["lon"]), 1)
            if ac["_dist_nm"] <= self.radius:
                keep.append(ac)
        self._cache = sorted(keep, key=lambda a: a["_dist_nm"])
        self._fetched_mono = time.monotonic()
        self._fetched_epoch = self.clock.epoch()
        self._source = source

    def nearby(self, max_age: float | None = None) -> list[dict]:
        """Latest snapshot; if older than max_age, try one immediate refresh (backoff still applies)."""
        age = self.age_s()
        if max_age is not None and (age is None or age > max_age):
            self.refresh()
            age = self.age_s()
        if age is None or age > OFFLINE_S:
            return []
        return self._cache

    def state(self) -> dict:
        now, age = time.monotonic(), self.age_s()
        return {"source": self._source, "age_s": None if age is None else round(age, 1),
                "stale": age is None or age > STALE_S, "offline": age is None or age > OFFLINE_S,
                "error": self.error, "sources": [s.state(now) for s in self.sources]}

    def radar(self) -> dict:
        out = []
        for a in self.nearby():
            out.append({
                "hex": a.get("hex"), "flight": (a.get("flight") or "").strip(), "r": a.get("r"),
                "t": a.get("t"), "alt": a.get("alt_baro"), "gs": a.get("gs"), "track": a.get("track"),
                "lat": a["lat"], "lon": a["lon"], "dist": a.get("_dist_nm"), "dist_field": a.get("_dist_field"),
                "seen": a.get("seen"),
            })
        return {**self.state(), "aircraft": out, "fetched_epoch": self._fetched_epoch,
                "home": {"lat": self.lat, "lon": self.lon}, "field": {"lat": self.field_lat, "lon": self.field_lon},
                "places": self.places, "radius_nm": self.radius}

    def details(self, hex_: str) -> dict | None:
        """Everything known about one aircraft for the radar's info card: live position from the latest
        snapshot plus aircraft/route data from adsbdb.com (cached; routes are scheduled routes by callsign)."""
        hex_ = hex_.lower()
        live = next((a for a in self._cache if (a.get("hex") or "").lower() == hex_), None)
        flight = normalize((live or {}).get("flight", ""))
        key = (hex_, flight)
        hit = self._adsbdb.get(key)
        if hit is None or time.monotonic() - hit[0] > (21600 if hit[1] else 3600):
            info = {}
            try:
                url = f"https://api.adsbdb.com/v0/aircraft/{hex_}" + (f"?callsign={flight}" if flight else "")
                r = self.client.get(url, timeout=8)
                if r.status_code == 200 and isinstance(r.json().get("response"), dict):
                    info = r.json()["response"]
            except Exception as e:  # noqa: BLE001
                log.debug("adsbdb failed for %s: %s", hex_, e)
            if len(self._adsbdb) > 2000:
                self._adsbdb.clear()
            hit = self._adsbdb[key] = (time.monotonic(), info)
        info = hit[1]
        if not live and not info:
            return None
        ac, rt = info.get("aircraft") or {}, info.get("flightroute") or {}

        def apt(a):
            return {k: a.get(k) for k in ("iata_code", "icao_code", "name", "municipality")} if a else None

        base = live or {"hex": hex_, "r": ac.get("registration"), "t": ac.get("icao_type")}
        return {
            "hex": hex_, "registration": base.get("r") or ac.get("registration"),
            "flight": (base.get("flight") or "").strip() or None,
            "icao_type": base.get("t") or ac.get("icao_type"), "type": ac.get("type"),
            "manufacturer": ac.get("manufacturer"), "owner": ac.get("registered_owner"),
            "photo": ac.get("url_photo_thumbnail"), "photo_full": ac.get("url_photo"),
            "airline": (rt.get("airline") or {}).get("name"),
            "origin": apt(rt.get("origin")), "destination": apt(rt.get("destination")),
            "live": None if not live else {
                "alt": live.get("alt_baro"), "gs": live.get("gs"), "track": live.get("track"),
                "squawk": live.get("squawk"), "dist_home": live.get("_dist_nm"), "dist_field": live.get("_dist_field"),
                "seen": live.get("seen"), "lat": live.get("lat"), "lon": live.get("lon")},
            "links": self.links(base if base.get("r") else {**base, "r": ac.get("registration")}),
        }

    def hexdb(self, hex_: str) -> dict:
        if not hex_:
            return {}
        if hex_ in self._hexdb:
            return self._hexdb[hex_]
        info = {}
        try:
            r = self.client.get(f"https://hexdb.io/api/v1/aircraft/{hex_}")
            if r.status_code == 200:
                info = r.json()
        except Exception as e:  # noqa: BLE001
            log.debug("hexdb failed for %s: %s", hex_, e)
        self._hexdb[hex_] = info
        return info

    @staticmethod
    def links(ac: dict) -> dict:
        hex_ = (ac.get("hex") or "").lower()
        reg = (ac.get("r") or "").upper()
        flight = normalize(ac.get("flight", ""))
        links = {}
        if hex_:
            links["ADS-B Exchange"] = f"https://globe.adsbexchange.com/?icao={hex_}"
            links["adsb.lol"] = f"https://adsb.lol/?icao={hex_}"
        ident = flight or reg
        if ident:
            links["FlightAware"] = f"https://www.flightaware.com/live/flight/{ident}"
        if reg.startswith("N"):
            links["FAA Registry"] = ("https://registry.faa.gov/AircraftInquiry/Search/NNumberResult?nNumberTxt="
                                     + reg[1:])
        return links

    def match(self, heard: list[dict]) -> list[dict]:
        """Return best match per heard callsign, as dicts ready for db.insert_flight (minus transmission_id)."""
        if not heard:
            return []
        acs = self.nearby(max_age=15)
        results = []
        for h in heard:
            scored = sorted(((score(a, h), a) for a in acs), key=lambda x: -x[0])
            scored = [(s, a) for s, a in scored if s >= self.cfg.match_threshold]
            if not scored:
                continue
            s, a = scored[0]
            alts = [{"r": x.get("r"), "flight": (x.get("flight") or "").strip(), "score": round(sx, 1)}
                    for sx, x in scored[1:4]]
            extra = {"hexdb": self.hexdb(a.get("hex")), "alternates": alts,
                     "category": a.get("category"), "squawk": a.get("squawk"),
                     "baro_rate": a.get("baro_rate"), "desc": a.get("desc"), "ownOp": a.get("ownOp"),
                     "year": a.get("year")}
            alt = a.get("alt_baro")
            results.append({
                "heard_callsign": h["callsign"], "hex": a.get("hex"), "registration": a.get("r"),
                "callsign": (a.get("flight") or "").strip() or None, "aircraft_type": a.get("t"),
                "alt_ft": 0 if alt == "ground" else (int(alt) if isinstance(alt, (int, float)) else None),
                "gs_kt": a.get("gs"), "track": a.get("track"), "lat": a.get("lat"), "lon": a.get("lon"),
                "dist_nm": a.get("_dist_field", a.get("_dist_nm")), "score": round(s, 1), "source": self._source,
                "links": self.links(a), "extra": extra, "observed_ms": self.clock.epoch_ms(),
            })
        return results
