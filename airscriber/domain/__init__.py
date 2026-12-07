"""Product domains.

The engine (audio capture, squelch detection, Whisper, storage, conversations, search, export, the web UI shell)
is shared. A domain supplies the parts that depend on what is being listened to:

  extract_identifiers(text)          spoken identifiers (aircraft callsigns, police unit numbers ...)
  correction_fields(text)            database fields re-derived from a typed correction (e.g. runway)
  make_enricher(cfg_enrich, station) the local-LLM enrichment step
  make_tracker(...)                  the live map source behind the radar panel (ADS-B, incidents ...)
  demo_module()                      synthetic audio and map data for --demo
  LABELS                             UI wording for the radar panel, match chips and statistics

config.toml [product] profile selects the domain. AirScriber ships the "airband" domain.
"""
from __future__ import annotations

import importlib

DEFAULT_LABELS = {
    "tracker_title": "PROXIMITY // ADS-B",
    "tracker_hint": "Click an aircraft for details",
    "tracker_source": "ADS-B",
    "tracker_offline": "ADS-B OFFLINE",
    "contacts": "CONTACTS",
    "col_ident": "IDENT",
    "col_type": "TYPE",
    "col_alt": "ALT",
    "match_chip": "✈ ADS-B MATCH",
    "no_match": "◌ NO ADS-B CONTACT MATCHED",
    "stat_matches": "ADS-B MATCHES",
}


def load(profile: str):
    """Import airscriber.domain.<profile>. Raises ValueError for an unknown profile."""
    name = (profile or "airband").strip().lower()
    if not name.isidentifier():
        raise ValueError(f"Invalid product profile {profile!r}")
    try:
        mod = importlib.import_module(f"{__name__}.{name}")
    except ModuleNotFoundError as e:
        raise ValueError(f"Unknown product profile {profile!r}") from e
    mod.LABELS = {**DEFAULT_LABELS, **getattr(mod, "LABELS", {})}
    return mod
