import types

import numpy as np
import pytest

from airscriber import callsign as cs
from airscriber.audio import SquelchDetector
from airscriber.db import Database
from airscriber import conversations
from airscriber.flights import score
from airscriber.transcribe import is_hallucination, judge


# ---------------------------------------------------------------- callsigns
@pytest.mark.parametrize("text,expect", [
    ("Lansing traffic, November one two three alpha bravo, left downwind runway three six", "N123AB"),
    ("Skylane three four five charlie papa departing runway one eight", "345CP"),
    ("Cherokee 8 2 Lima turning final", "82L"),
    ("United twelve thirty four", "UAL1234"),
    ("united 1234 heavy", "UAL1234"),
    ("November niner eight seven six five", "N98765"),
    ("N4321K entering the downwind", "N4321K"),
    ("Bonanza eight two six five x-ray, ten miles south at 7600", "8265X"),
    ("Skyhawk 9 4 7 Tango Alpha 3 miles out", "947TA"),
])
def test_extract(text, expect):
    got = [h["callsign"] for h in cs.extract(text)]
    assert expect in got, got


def test_extract_type_hint():
    h = cs.extract("Skyhawk six seven two delta echo final runway two five")[0]
    assert h["callsign"] == "672DE" and "C172" in h["type_prefixes"]


def test_no_false_runway_or_altitude():
    got = [h["callsign"] for h in cs.extract("runway three six, two thousand five hundred, one two two point eight")]
    assert got == [], got


# ---------------------------------------------------------------- speech filter
CFG = types.SimpleNamespace(min_speech_s=0.3, max_no_speech_prob=0.6, min_avg_logprob=-1.2)


def test_hallucinations():
    for t in ["Thank you.", "you", " ", "the the the the the", "Thanks for watching!",
              "Thank you. We'll be right back.", "Subtitles by the Amara.org community", "Bye bye. Thank you."]:
        assert is_hallucination(t), t
    assert not is_hallucination("Lansing traffic Cessna 345 departing runway 36")
    assert not is_hallucination("Thank you, Skyhawk 345 Charlie Papa clear of runway 36")


def test_judge():
    assert judge("Cessna 345 departing runway 36", 2.0, 0.1, -0.4, CFG)[0]
    assert not judge("Cessna 345 departing", 0.1, 0.1, -0.4, CFG)[0]    # no VAD speech
    assert not judge("Cessna 345 departing", 2.0, 0.9, -0.4, CFG)[0]    # no_speech
    assert not judge("Cessna 345 departing", 2.0, 0.1, -2.0, CFG)[0]    # low confidence


# ---------------------------------------------------------------- squelch detector
def test_squelch_segments():
    sr, blk = 16000, 800
    det = SquelchDetector(sr, blk, open_db=12, min_open_dbfs=-55, open_blocks=2, hang_s=1.0,
                          preroll_s=0.5, min_segment_s=0.4, max_segment_s=60)
    rng = np.random.default_rng(0)
    quiet = lambda: (rng.standard_normal(blk) * 1e-4).astype(np.float32)   # ~ -80 dBFS
    loud = lambda: (np.sin(np.arange(blk) * 0.2) * 0.3).astype(np.float32)
    out, t = [], 0.0
    for seq in ([lambda: (rng.standard_normal(blk) * 3e-3).astype(np.float32)] * 30,  # calibrate on hiss ~-50
                [quiet] * 60, [loud] * 40, [quiet] * 40, [loud] * 3, [quiet] * 40):
        for f in seq:
            out += det.feed(f(), t)
            t += blk / sr
    assert len(out) == 1, [len(o[0]) / sr for o in out]          # the 0.15 s blip is discarded
    audio, start, end, peak = out[0]
    assert 2.0 <= len(audio) / sr <= 3.2
    assert peak > -20


# ---------------------------------------------------------------- conversations
def test_conversation_grouping(tmp_path):
    db = Database(tmp_path / "t.db")

    def add(start, dur=3000):
        cid = conversations.assign(db, start, start + dur, 45)
        db.insert_transmission(conversation_id=cid, started_ms=start, ended_ms=start + dur, started_utc="x",
                               duration_s=dur / 1000, audio_path="a.ogg", raw_text="hello there",
                               callsigns=["N1AB"], created_ms=start)
        db.refresh_conversation(cid)
        return cid

    a = add(1_000_000)
    b = add(1_000_000 + 3000 + 20_000)   # 20 s gap -> same
    c = add(1_000_000 + 3000 + 20_000 + 3000 + 60_000)   # 60 s gap -> new
    assert a == b != c
    assert db.get_conversation(a)["tx_count"] == 2
    assert db.search("hello")[0]["raw_text"] == "hello there"


# ---------------------------------------------------------------- flight scoring
ADSB = [
    {"hex": "a1b2c3", "r": "N345CP", "flight": "N345CP  ", "t": "C182", "alt_baro": 2500, "_dist_nm": 6.0, "seen": 1},
    {"hex": "a9a9a9", "r": "N845CP", "flight": "", "t": "PA28", "alt_baro": 30000, "_dist_nm": 38.0, "seen": 1},
    {"hex": "abcdef", "r": "N123UA", "flight": "UAL1234 ", "t": "B738", "alt_baro": 33000, "_dist_nm": 20.0, "seen": 1},
]


def test_flight_scoring():
    h = cs.extract("Skylane three four five charlie papa")[0]
    scores = sorted(((score(a, h), a["r"]) for a in ADSB), reverse=True)
    assert scores[0][1] == "N345CP" and scores[0][0] >= 70
    al = cs.extract("United 1234")[0]
    assert score(ADSB[2], al) >= 100
    assert score(ADSB[0], al) == 0


# ---------------------------------------------------------------- library management
import threading

from airscriber import storage


def _lib(root, n_conv=2):
    """Build a small library (db + audio files) under root."""
    db = Database(root / storage.DB_NAME)
    for i in range(n_conv):
        start = 1_000_000 + i * 600_000
        cid = conversations.assign(db, start, start + 3000, 45)
        rel = f"2026/11/20/1000{i}_{start}.ogg"
        (root / "audio" / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / "audio" / rel).write_bytes(b"x" * (100 + i))
        tx = db.insert_transmission(conversation_id=cid, started_ms=start, ended_ms=start + 3000, started_utc="x",
                                    duration_s=3, audio_path=rel, raw_text=f"november {i} alpha", callsigns=[f"N{i}A"],
                                    created_ms=start)
        db.insert_flight(transmission_id=tx, heard_callsign=f"N{i}A", registration=f"N{i}A", score=90, observed_ms=start)
        db.refresh_conversation(cid)
    db.incr("static_rejects", 3)
    return db


def test_delete_conversation(tmp_path):
    db = _lib(tmp_path)
    first = db.list_conversations()[-1]["id"]
    paths = db.delete_conversation(first)
    assert paths == ["2026/11/20/10000_1000000.ogg"]
    assert db.get_conversation(first) is None
    assert db.search("november") and all(t["conversation_id"] != first for t in db.search("november"))
    assert db.counts()["flights"] == 1 and db.counts()["transmissions"] == 1
    assert db.delete_conversation(first) is None


def test_export_rows(tmp_path):
    db = _lib(tmp_path)
    rows = db.export_rows()
    assert len(rows) == 2 and rows[0]["match_registration"] == "N0A" and rows[0]["started_ms"] < rows[1]["started_ms"]
    assert len(db.export_rows(after_ms=1_300_000)) == 1


@pytest.mark.parametrize("mode", ["move", "copy"])
def test_relocate_move_copy(tmp_path, mode):
    src, dst = tmp_path / "src", tmp_path / "ext" / "AirScriber"
    src.mkdir()
    db = _lib(src)
    before = db.counts()
    target = storage.check_target(str(dst), mode, src, storage.library_bytes(src))
    got = {}
    to_delete = storage.relocate(db, threading.RLock(), src, target, mode, lambda p: None, Database,
                                 lambda new: got.setdefault("db", new))
    db.close()
    new = got["db"]
    assert new.counts() == before and new.counter("static_rejects") == 3
    assert new.search("alpha")
    assert sorted(storage.tree_files(dst)) == sorted(storage.tree_files(src))
    if mode == "move":
        storage.remove_old(src, to_delete)
        assert not (src / storage.DB_NAME).exists() and storage.tree_files(src) == []
    else:
        assert to_delete == [] and (src / storage.DB_NAME).exists()
    new.close()


def test_relocate_switch_creates_empty_library(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "new"
    src.mkdir()
    db = _lib(src)
    target = storage.check_target(str(dst), "switch", src, 0)
    got = {}
    assert storage.relocate(db, threading.RLock(), src, target, "switch", lambda p: None, Database,
                            lambda new: got.setdefault("db", new)) == []
    assert got["db"].counts()["conversations"] == 0 and (src / storage.DB_NAME).exists()
    got["db"].close()
    db.close()


def test_check_target_rejections(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    _lib(src).close()
    other = tmp_path / "other"
    other.mkdir()
    _lib(other).close()
    with pytest.raises(ValueError, match="absolute"):
        storage.check_target("relative/dir", "move", src, 0)
    with pytest.raises(ValueError, match="already the active"):
        storage.check_target(str(src), "switch", src, 0)
    with pytest.raises(ValueError, match="inside"):
        storage.check_target(str(src / "sub"), "move", src, 0)
    with pytest.raises(ValueError, match="already contains an AirScriber library"):
        storage.check_target(str(other), "copy", src, 0)
    assert storage.check_target(str(other), "switch", src, 0) == other
    with pytest.raises(ValueError, match="free space"):
        storage.check_target(str(tmp_path / "big"), "move", src, 10**15)


# ---------------------------------------------------------------- case normalisation
from airscriber.transcribe import normalize_case


@pytest.mark.parametrize("raw,expect", [
    ("Bringing volume down, does it help? HopING THAT IT HELPS. VOLUME IS AT ABOUT ONE QUARTER",
     "Bringing volume down, does it help? Hoping that it helps. Volume is at about one quarter"),
    ("O'HARE TOWER UNITED FOURTEEN EIGHTY TWO WITH YOU RUNWAY TWO EIGHT CENTER",
     "O'Hare tower united fourteen eighty two with you runway two eight center"),
    ("KORD UNICOM N345CP IS ON THE CTAF", "KORD UNICOM N345CP is on the CTAF"),
    ("Testing don't want the volume level to be too high", "Testing don't want the volume level to be too high"),
    ("i think I HEARD IT", "I think I heard it"),
])
def test_normalize_case(raw, expect):
    from airscriber.transcribe import set_local_names
    set_local_names(["O'Hare", "Chicago", "KORD"])
    assert normalize_case(raw) == expect


# ---------------------------------------------------------------- ADS-B tracker
import httpx

from airscriber import flights as fl

HOME, FIELD = (41.8708, -87.6505), (41.9769, -87.9081)           # synthetic demo: UIC and KORD


class _Clock:
    def epoch(self):
        return 1_800_000_000.0

    def epoch_ms(self):
        return 1_800_000_000_000


def _cfg(**kw):
    base = dict(radius_nm=50, poll_s=10, match_threshold=70, opensky_fallback=False,
                sources=["https://a.example/{lat}/{lon}/{radius}", "https://b.example/{lat}/{lon}/{radius}"])
    base.update(kw)
    return types.SimpleNamespace(**base)


AC = {"hex": "a1b2c3", "r": "N345CP", "flight": "N345CP", "t": "C182", "alt_baro": 2500,
      "lat": 41.96, "lon": -87.85, "seen": 0.5, "seen_pos": 0.5}


def test_home_to_field_distance():
    assert 12.5 < fl.haversine_nm(*HOME, *FIELD) < 13.5


def test_tracker_backoff_and_fallback():
    calls = []

    def handler(req):
        calls.append(req.url.host)
        if req.url.host == "a.example":
            return httpx.Response(429, headers={"Retry-After": "120"})
        return httpx.Response(200, json={"ac": [dict(AC), dict(AC, hex="old", seen_pos=500)]})

    t = fl.FlightTracker(_cfg(), HOME, FIELD, _Clock(), transport=httpx.MockTransport(handler))
    assert t.refresh() is True and t._source == "b.example"
    assert [a["hex"] for a in t.nearby()] == ["a1b2c3"]          # stale position dropped
    a = t.nearby()[0]
    assert a["_dist_field"] < a["_dist_nm"]                      # closer to KORD than to HOME
    st = {s["name"]: s for s in t.state()["sources"]}
    assert not st["a.example"]["ok"] and 100 < st["a.example"]["retry_in_s"] <= 120
    calls.clear()
    t.refresh()
    assert calls == ["b.example"]                                # a.example skipped while backing off
    assert t.state()["stale"] is False and t.state()["offline"] is False


def test_tracker_exponential_backoff_without_retry_after():
    src = fl.Source("x", "u")
    src.failed(0, "HTTP 500", None)
    assert src.backoff_until == fl.BACKOFF_BASE_S
    src.failed(0, "HTTP 500", None)
    assert src.backoff_until == fl.BACKOFF_BASE_S * 2
    for _ in range(10):
        src.failed(0, "HTTP 500", None)
    assert src.backoff_until == fl.BACKOFF_MAX_S
    assert src.succeeded() and src.ready(1)


def test_tracker_offline_when_never_fetched():
    t = fl.FlightTracker(_cfg(), HOME, FIELD, _Clock(),
                         transport=httpx.MockTransport(lambda r: httpx.Response(403)))
    assert t.refresh() is False
    r = t.radar()
    assert r["offline"] and r["aircraft"] == [] and "HTTP 403" in r["error"]


def test_opensky_used_only_when_primaries_down():
    hosts = []

    def handler(req):
        hosts.append(req.url.host)
        if req.url.host == "opensky-network.org":
            return httpx.Response(200, json={"states": [
                ["a1b2c3", "N345CP  ", "US", 1_799_999_995, 1_799_999_998, -87.85, 41.96, 762.0, False, 51.4, 90.0,
                 0, None, 800, "1200", False, 0]]})
        return httpx.Response(429)

    t = fl.FlightTracker(_cfg(opensky_fallback=True), HOME, FIELD, _Clock(), transport=httpx.MockTransport(handler))
    assert t.refresh() is False and "opensky-network.org" not in hosts     # primaries tried first, now backing off
    assert t.refresh() is True and t._source == "opensky-network.org"
    a = t.nearby()[0]
    assert a["r"] == "N345CP" and a["alt_baro"] == 2500 and a["gs"] == 99.9 and a["seen_pos"] == 5.0


# ---------------------------------------------------------------- audio device matching
from airscriber.audio import find_device, physical_inputs

DEVS = [
    {"index": 0, "name": "Microsoft Sound Mapper - Input", "hostapi": "MME"},
    {"index": 1, "name": "Microphone (USB Audio Device)", "hostapi": "MME"},
    {"index": 2, "name": "Microphone (Generic Webcam Micr", "hostapi": "MME"},
    {"index": 11, "name": "Primary Sound Capture Driver", "hostapi": "Windows DirectSound"},
    {"index": 12, "name": "Microphone (USB Audio Device)", "hostapi": "Windows DirectSound"},
    {"index": 13, "name": "Microphone (Generic Webcam Microphone)", "hostapi": "Windows DirectSound"},
    {"index": 30, "name": "Microphone (USB Audio Device)", "hostapi": "Windows WASAPI"},
    {"index": 36, "name": "Microphone (USB Audio Device)", "hostapi": "Windows WDM-KS"},
]


def test_find_device_prefers_mme_and_maps_truncated_names():
    assert find_device("USB Audio Device", DEVS)["index"] == 1                      # config.toml substring
    assert find_device("Microphone (Generic Webcam Microphone)", DEVS)["index"] == 2   # MME truncation
    assert find_device("nope", DEVS) is None


def test_physical_inputs_dedup():
    names = [d["name"] for d in physical_inputs(DEVS)]
    assert names == ["Microphone (Generic Webcam Microphone)", "Microphone (USB Audio Device)"]


# ---------------------------------------------------------------- transcription guards & model scoring
import sqlite3

from airscriber import asr_eval
from airscriber.transcribe import collapse_loops, prompt_echo


def test_collapse_loops():
    assert collapse_loops("traffic noise at two one, two one, two one, two one, two one") == "traffic noise at two one, two one, …"
    assert collapse_loops("contact 2-1-3-9-9-9-9-9-9") == "contact 2 1 3 9 9 …"
    assert collapse_loops("WSNL two six three WSNL two six three") == "WSNL two six three WSNL two six three"
    assert collapse_loops("niner niner") == "niner niner"


def test_prompt_echo():
    prompt = "unicom, KORD, O'Hare, Chicago, Cessna, Skyhawk, Skylane, Piper, Cherokee"
    assert prompt_echo("Cessna Skyhawk Skylane Piper Cherokee", prompt) == 1.0
    assert prompt_echo("Lansing traffic Cessna three four five charlie papa", prompt) == 0.0
    assert prompt_echo("anything", None) == 0.0


def test_wer_normalisation():
    assert asr_eval.wer("Lansing traffic Cessna 345CP", "lansing traffic cessna three four five charlie papa")[0] == 0
    assert asr_eval.wer("November one two three alpha bravo", "N123AB")[0] == 0
    assert asr_eval.wer("niner eight", "9 8")[0] == 0
    e, n = asr_eval.wer("left downwind runway three six", "left base runway three six")
    assert (e, n) == (1, 5)


def test_score_and_pick_best():
    rows = [{"corrected_text": "left downwind runway three six", "model": "large-v3",
             "raw_text": "left downwind runway three six", "alt_model": "atc", "alt_text": "lufthansa runway three"}] * 5
    sc = asr_eval.score_models(rows)
    assert sc["paired"] == 5 and sc["models"]["large-v3"]["wer"] == 0 and sc["models"]["atc"]["wer"] > 0.5
    assert asr_eval.pick_best(sc, "atc") == "large-v3"
    assert asr_eval.pick_best(sc, "large-v3") is None
    assert asr_eval.pick_best({**sc, "paired": 4}, "atc") is None      # not enough evidence yet


def test_db_migration_and_correction(tmp_path):
    p = tmp_path / "old.db"
    con = sqlite3.connect(p)      # an old-schema database (no alt/corrected columns, old FTS)
    con.executescript("""
        CREATE TABLE conversations (id INTEGER PRIMARY KEY AUTOINCREMENT, started_ms INTEGER NOT NULL, ended_ms INTEGER NOT NULL,
            started_utc TEXT NOT NULL, tx_count INTEGER NOT NULL DEFAULT 0, callsigns TEXT NOT NULL DEFAULT '[]', summary TEXT NOT NULL DEFAULT '');
        CREATE TABLE transmissions (id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id INTEGER NOT NULL, started_ms INTEGER NOT NULL,
            ended_ms INTEGER NOT NULL, started_utc TEXT NOT NULL, duration_s REAL NOT NULL, audio_path TEXT NOT NULL,
            audio_bytes INTEGER NOT NULL DEFAULT 0, peak_dbfs REAL, raw_text TEXT NOT NULL, clean_text TEXT, confidence REAL, model TEXT,
            callsigns TEXT NOT NULL DEFAULT '[]', aircraft_type TEXT, intent TEXT, runway TEXT, enriched INTEGER NOT NULL DEFAULT 0,
            created_ms INTEGER NOT NULL);
        CREATE VIRTUAL TABLE tx_fts USING fts5(raw_text, clean_text, callsigns, content='transmissions', content_rowid='id');
        INSERT INTO conversations(started_ms, ended_ms, started_utc) VALUES (1, 2, 'x');
        INSERT INTO transmissions(conversation_id, started_ms, ended_ms, started_utc, duration_s, audio_path, raw_text, created_ms)
            VALUES (1, 1, 2, 'x', 1.0, 'a.ogg', 'lufthansa two seven', 1);
    """)
    con.execute("INSERT INTO tx_fts(tx_fts) VALUES ('rebuild')")
    con.commit()
    con.close()
    db = Database(p)
    assert db.search("lufthansa")
    db.update_transmission(1, corrected_text="lansing traffic", alt_text="x", alt_model="atc")
    assert db.search("lansing") and db.corrected()[0]["corrected_text"] == "lansing traffic"


# ---------------------------------------------------------------- static removal
def test_declip_restores_peaks():
    import numpy as np
    from airscriber.denoise import declip
    tt = np.arange(1600) / 16000
    true = 1.4 * np.sin(2 * np.pi * 200 * tt)
    clipped = np.clip(true, -0.98, 0.98).astype(np.float32)
    y = declip(clipped)
    assert np.abs(y).max() <= 0.95 + 1e-6          # renormalised, no overs
    # shape is closer to the real sine than the flat-topped version was
    ref = true / np.abs(true).max() * 0.95
    flat = clipped / np.abs(clipped).max() * 0.95
    assert np.abs(y - ref).mean() < np.abs(flat - ref).mean()


def test_denoise_reduces_static_keeps_tone():
    import numpy as np
    from scipy.signal import welch
    from airscriber.denoise import denoise
    rng = np.random.default_rng(1)
    tt = np.arange(16000 * 3) / 16000
    tone = 0.3 * np.sin(2 * np.pi * 800 * tt) * (tt > 1)          # "speech" only in the last 2 s
    noise = 0.05 * rng.standard_normal(len(tt))
    y = denoise((tone + noise).astype(np.float32), strength=0.7)
    assert len(y) == len(tt)
    # static-only first second gets much quieter relative to the tone
    before = np.std(noise[:12000]) / 0.3
    after = np.std(y[:12000]) / np.abs(y[20000:]).max()
    assert after < before / 3
    f, p = welch(y[20000:], 16000, nperseg=1024)
    assert abs(f[np.argmax(p)] - 800) < 20


def test_denoise_off_and_short_input_passthrough():
    import numpy as np
    from airscriber.denoise import denoise
    x = np.ones(100, dtype=np.float32) * 0.1
    assert np.array_equal(denoise(x, 0.7), x)
    x = np.random.default_rng(0).standard_normal(16000).astype(np.float32) * 0.1
    assert np.array_equal(denoise(x, 0.0), x)


# ---------------------------------------------------------------- radar places
def _pcfg():
    return types.SimpleNamespace(
        station=types.SimpleNamespace(name="KORD", lat=FIELD[0], lon=FIELD[1]),
        home=types.SimpleNamespace(label="HOME", lat=HOME[0], lon=HOME[1]))


def test_places_defaults_are_home_and_field():
    from airscriber import places
    d = places.defaults(_pcfg())
    assert [(p["label"], p["kind"], p["center"], p["field"]) for p in d] == [
        ("HOME", "home", True, False), ("KORD", "airport", False, True)]
    assert places.validate(d) == d


def test_places_validation():
    import pytest
    from airscriber import places
    d = places.defaults(_pcfg())
    with pytest.raises(ValueError, match="radar center"):
        places.validate([dict(d[0], center=False), d[1]])
    with pytest.raises(ValueError, match="radio field"):
        places.validate([d[0], dict(d[1], field=False)])
    with pytest.raises(ValueError, match="latitude"):
        places.validate([dict(d[0], lat=95), d[1]])
    with pytest.raises(ValueError, match="label"):
        places.validate([dict(d[0], label="  "), d[1]])
    ok = places.validate(d + [{"label": "Navy Pier", "lat": "41.8917", "lon": "-87.6086", "kind": "bogus"}])
    assert ok[2]["kind"] == "landmark" and ok[2]["lat"] == 41.8917 and len({p["id"] for p in ok}) == 3
    assert places.parse_coords("41.8708, -87.6505") == (41.8708, -87.6505)
    assert places.parse_coords("not a place") is None


def test_tracker_set_location_recenters():
    urls = []

    def handler(req):
        urls.append(str(req.url))
        return httpx.Response(200, json={"ac": [dict(AC)]})

    t = fl.FlightTracker(_cfg(), HOME, FIELD, _Clock(), transport=httpx.MockTransport(handler))
    t.refresh()
    d_home = t.nearby()[0]["_dist_nm"]
    t.set_location(FIELD, FIELD)                       # center the radar on the airport instead
    assert t.nearby() == [] and t.radar()["home"]["lat"] == FIELD[0]   # old snapshot dropped
    t.refresh()
    assert str(FIELD[0]) in urls[-1]                   # ADS-B now queried around the new center
    a = t.nearby()[0]
    assert a["_dist_nm"] == a["_dist_field"] != d_home


def test_gate_reduces_static_keeps_tone():
    import numpy as np
    from airscriber.denoise import gate
    rng = np.random.default_rng(3)
    tt = np.arange(16000 * 3) / 16000
    # syllable-like bursts (150 ms on / 250 ms off) after 1 s: a steady tone would itself count as "stationary"
    bursts = ((tt % 0.4) < 0.15) & (tt > 1)
    tone = 0.3 * np.sin(2 * np.pi * 800 * tt) * bursts
    noise = 0.03 * rng.standard_normal(len(tt))
    y = gate((tone + noise).astype(np.float32), 0.6)
    assert len(y) == len(tt)
    assert np.std(y[:12000]) < np.std(noise[:12000]) * 0.6          # static-only part turned down
    on = bursts & (np.arange(len(tt)) > 16500)
    # Known limit: the gate estimates "noise" from the whole clip, so busy speech is partly turned down too
    # (bursts here keep ~60%) - one reason it only helped Whisper slightly in the benchmark.
    assert np.std(y[on]) > 0.5 * np.std((tone + noise)[on])
    assert np.array_equal(gate(tone.astype(np.float32), 0.0), tone.astype(np.float32))


# ---------------------------------------------------------------- station identity
def test_station_validate_and_runway_parse():
    import pytest
    from airscriber import station
    from airscriber.enrich import parse_runway, system_prompt
    st = station.validate({"name": "kord ", "frequency": "120.75", "lat": "41.9769", "lon": "-87.9081",
                           "timezone": "America/Chicago", "runways": "10L/28R, 10C/28C", "vocabulary": "O'Hare, Chicago"})
    assert st["name"] == "KORD" and st["frequency"] == "120.750" and st["runways"] == ["10L/28R", "10C/28C"]
    assert st["vocabulary"] == ["O'Hare", "Chicago"] and st["facility"] == "Tower"
    with pytest.raises(ValueError, match="Frequency"):
        station.validate(dict(st, frequency="abc"))
    with pytest.raises(ValueError, match="time zone"):
        station.validate(dict(st, timezone="Mars/Olympus"))
    assert parse_runway("cleared to land runway two eight center") == "28C"
    assert parse_runway("runway 10L") == "10L" and parse_runway("runway three six") == "36"
    assert parse_runway("runway heading") is None
    p = system_prompt(types.SimpleNamespace(**dict(st, airport="Chicago O'Hare International", city="Chicago, Illinois")))
    assert "120.750" in p and "KORD" in p and "10L/28R" in p and "clearances" in p


def test_pick_gpu_explicit_and_auto_single():
    from airscriber.transcribe import pick_gpu
    assert pick_gpu(1, 3) == 1 and pick_gpu(5, 2) == 1 and pick_gpu("auto", 1) == 0 and pick_gpu("x", 2) == 0


def test_runway_tokens_and_airline_words_end_runs():
    from airscriber.callsign import extract
    got = [h["callsign"] for h in extract("Heading 270, cleared for takeoff 28R, Delta 961.")]
    assert got == ["DAL961"]
    assert [h["callsign"] for h in extract("Cleared to land 27L, American 2207.")] == ["AAL2207"]


def test_inputs_on_macos_and_linux():
    from airscriber.audio import find_device, physical_inputs
    mac = [{"index": 0, "name": "MacBook Pro Microphone", "hostapi": "Core Audio"},
           {"index": 2, "name": "USB Audio Device", "hostapi": "Core Audio"}]
    assert [d["name"] for d in physical_inputs(mac)] == ["MacBook Pro Microphone", "USB Audio Device"]
    assert find_device("USB Audio Device", mac)["index"] == 2
    linux = [{"index": 0, "name": "HDA Intel PCH: ALC892 Analog (hw:0,0)", "hostapi": "ALSA"},
             {"index": 3, "name": "USB Audio Device: - (hw:1,0)", "hostapi": "ALSA"},
             {"index": 7, "name": "pulse", "hostapi": "ALSA"}, {"index": 8, "name": "default", "hostapi": "ALSA"}]
    assert [d["name"] for d in physical_inputs(linux)] == ["HDA Intel PCH: ALC892 Analog (hw:0,0)",
                                                           "USB Audio Device: - (hw:1,0)"]
    assert find_device("USB Audio Device", linux)["index"] == 3


def test_local_config_merge_and_install_id():
    from airscriber import config
    merged = config._merge({"server": {"host": "127.0.0.1", "port": 47823}, "a": 1}, {"server": {"port": 47824}})
    assert merged == {"server": {"host": "127.0.0.1", "port": 47824}, "a": 1}
    assert len(config.INSTALL_ID) == 12


def test_domain_airband_loads_with_labels():
    import pytest
    from airscriber import domain
    d = domain.load("airband")
    assert d.LABELS["tracker_title"] == "PROXIMITY // ADS-B"
    assert [h["callsign"] for h in d.extract_identifiers("United fourteen eighty two, runway 28 center")] == ["UAL1482"]
    assert d.correction_fields("cleared to land runway two eight center") == {"runway": "28C"}
    with pytest.raises(ValueError):
        domain.load("no_such_profile")
