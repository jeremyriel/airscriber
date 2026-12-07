"""Post-transcription enrichment through a local Ollama LLM."""
from __future__ import annotations

import json
import logging
import re
import time

import httpx

from . import callsign as cs

log = logging.getLogger("enrich")

SYSTEM = """You are an aviation radio analyst. You receive a raw speech-to-text transcript of ONE radio
transmission heard on {freq} MHz, the {facility} frequency for {station} ({airport}) near {city}.
Runways: {runways}. {style}

Return ONLY a JSON object with these keys:
  "clean_text": the transcript with ONLY obvious speech-to-text mistakes corrected (misheard aviation words,
                callsigns, place names). Keep the original wording and keep numbers exactly as given
                (never rewrite digits as words or change their values). Do not add content. If nothing needs
                fixing, return the transcript unchanged.
  "callsigns": list of aircraft callsigns heard, normalized: US tail numbers as N-numbers when "November" is
               said (e.g. "N345CP"), otherwise the spoken tail suffix (e.g. "345CP"); airlines as ICAO code
               + number (e.g. "UAL1234"). Empty list if none.
  "aircraft_type": aircraft type spoken (e.g. "Skyhawk", "Cherokee") or null.
  "intent": one of "departing", "arriving", "pattern", "taxi", "overflight", "clearance", "unicom", "advisory", "other".
  "runway": runway mentioned like "28C" or "9" or null.
  "position_report": short position/altitude summary or null.
"""


SIDES = {"left": "L", "center": "C", "centre": "C", "right": "R", "l": "L", "c": "C", "r": "R"}


def parse_runway(text: str) -> str | None:
    """'runway 28 center', 'runway two eight left', 'runway 10L', 'runway three six' -> '28C', '28L', '10L', '36'."""
    m = re.search(r"runway\s+(\w+)(?:\s+(\w+))?(?:\s+(\w+))?", text.lower())
    if not m:
        return None
    digits, side = "", ""
    for w in (x for x in m.groups() if x):
        if re.fullmatch(r"\d{1,2}[lcr]", w):
            digits, side = digits + w[:-1], SIDES[w[-1]]
            break
        if w in SIDES and len(w) > 1:
            side = SIDES[w]
            break
        ch = cs._chars(w) or ""
        if not ch.isdigit() or len(digits + ch) > 2:
            break
        digits += ch
    if digits.isdigit() and 1 <= int(digits) <= 36:
        return digits + side
    return None


TOWERED = ("tower", "ground", "approach", "departure", "clearance", "center", "atis")


def system_prompt(st) -> str:
    """The LLM system prompt for the configured station (Settings > STATION or config.toml [station])."""
    facility = str(getattr(st, "facility", "") or "CTAF")
    runways = ", ".join(getattr(st, "runways", None) or []) or "unknown"
    if facility.lower() in TOWERED:
        style = ("Controllers and pilots exchange clearances, e.g. "
                 '"United 1482, runway 28 center, cleared to land" and the readback.')
    else:
        style = ("Pilots self-announce position at a non-towered field, e.g. "
                 '"Traffic, Skyhawk 345 Charlie Papa, left downwind runway 36".')
    return SYSTEM.format(freq=st.frequency, facility=facility, station=st.name,
                         airport=getattr(st, "airport", "") or st.description, city=getattr(st, "city", "") or "the station",
                         runways=runways, style=style)


class Enricher:
    def __init__(self, cfg, station):
        self.cfg, self.station = cfg, station
        self.available: bool | None = None
        self.error: str | None = None
        self.client = httpx.Client(timeout=cfg.timeout_s)

    def check(self) -> bool:
        try:
            tags = self.client.get(f"{self.cfg.ollama_url}/api/tags").json()
            names = [m["name"] for m in tags.get("models", [])]
            self.available = any(n == self.cfg.model or n.split(":")[0] == self.cfg.model for n in names)
            self.error = None if self.available else f"model {self.cfg.model} not pulled in Ollama"
        except Exception as e:  # noqa: BLE001
            self.available, self.error = False, f"Ollama unreachable: {e}"
        if self.available and self.cfg.enabled:
            self.warm_up()
        return bool(self.available)

    def warm_up(self) -> None:
        """Preload the model so the first real transmission doesn't hit the request timeout
        (a cold gemma3:4b load takes ~20 s)."""
        t = time.monotonic()
        try:
            r = httpx.post(f"{self.cfg.ollama_url}/api/generate", timeout=180,
                           json={"model": self.cfg.model, "keep_alive": "60m"})  # empty prompt = load only
            r.raise_for_status()
            log.info("Ollama %s loaded (%.1f s)", self.cfg.model, time.monotonic() - t)
        except Exception as e:  # noqa: BLE001
            log.warning("Ollama warm-up failed: %s", e)

    def enrich(self, raw_text: str) -> dict:
        """Always returns a dict; falls back to the regex parser if the LLM fails."""
        heard = cs.extract(raw_text)
        result = {"clean_text": None, "callsigns": [h["callsign"] for h in heard], "aircraft_type": None,
                  "intent": None, "runway": None, "position_report": None, "heard": heard, "llm": False}
        result["runway"] = parse_runway(raw_text)
        if not self.cfg.enabled or (self.available is False and not self.check()):
            return result
        try:
            st = self.station
            r = self.client.post(f"{self.cfg.ollama_url}/api/chat", json={
                "model": self.cfg.model, "stream": False, "format": "json", "keep_alive": "60m",
                "options": {"temperature": 0},
                "messages": [
                    {"role": "system", "content": system_prompt(st)},
                    {"role": "user", "content": raw_text},
                ],
            })
            r.raise_for_status()
            data = json.loads(r.json()["message"]["content"])
            self.available, self.error = True, None
        except Exception as e:  # noqa: BLE001
            self.error = f"LLM enrich failed: {e}"
            log.warning(self.error)
            return result
        result["llm"] = True
        result["clean_text"] = (data.get("clean_text") or "").strip() or None
        parsed_rwy = result["runway"]
        for k in ("aircraft_type", "intent", "runway", "position_report"):
            v = data.get(k)
            result[k] = str(v).strip() if v not in (None, "", "null") else result[k]
        # The parser keeps L/C/R. A small LLM often drops it ("28" for "28 center"): keep the fuller answer.
        if parsed_rwy and result["runway"] and parsed_rwy.startswith(result["runway"].lstrip("0") or "0")                 and len(parsed_rwy) > len(result["runway"]):
            result["runway"] = parsed_rwy
        # Merge LLM callsigns with the parser's; also parse the clean text.
        if result["clean_text"]:
            for h in cs.extract(result["clean_text"]):
                if h["callsign"] not in [x["callsign"] for x in heard]:
                    heard.append(h)
        # The deterministic parser is more reliable than a small LLM; use LLM callsigns only as a fallback.
        for c in ([] if heard else (data.get("callsigns") or [])):
            n = cs.normalize(str(c))
            if 2 <= len(n) <= 8 and n not in [x["callsign"] for x in heard] \
                    and any(ch.isdigit() for ch in n):
                kind = "tail" if n.startswith("N") and cs.TAIL_RE.match(n) else \
                       ("airline" if n[:3].isalpha() and n[3:].isdigit() and len(n) > 3 else "partial")
                tw = (result["aircraft_type"] or "").lower().replace(" ", "")
                heard.append({"callsign": n, "kind": kind, "type": tw or None,
                              "type_prefixes": cs.TYPES.get(tw, []), "spoken": "llm"})
        # If we have a full N-number, drop partials that are its suffix.
        fulls = [h["callsign"] for h in heard if h["kind"] == "tail"]
        heard = [h for h in heard if not (h["kind"] == "partial" and any(f.endswith(h["callsign"]) for f in fulls))]
        result["heard"] = heard
        result["callsigns"] = [h["callsign"] for h in heard]
        return result
