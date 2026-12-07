"""Airband domain: aircraft callsigns, the airport radio prompt and live ADS-B traffic (AirScriber)."""
from __future__ import annotations

from .. import callsign as _cs

LABELS: dict = {}          # the defaults in domain/__init__.py are the airband wording


def extract_identifiers(text: str) -> list[dict]:
    return _cs.extract(text)


def correction_fields(text: str) -> dict:
    """Database fields re-derived from a typed correction (runway for airband)."""
    from ..enrich import parse_runway
    rwy = parse_runway(text)
    return {"runway": rwy} if rwy else {}


def make_enricher(cfg_enrich, station):
    from ..enrich import Enricher
    return Enricher(cfg_enrich, station)


def make_tracker(cfg_flights, center, field, clock, on_update=None, transport=None):
    from ..flights import FlightTracker
    return FlightTracker(cfg_flights, center, field, clock, on_update=on_update, transport=transport)


def demo_module():
    from .. import demo
    return demo
