# Architecture

AirScriber is a single Python process with a browser front end.
FastAPI serves the web UI, a JSON API and a WebSocket for live updates.
Worker threads handle audio, transcription, enrichment, ADS-B polling and time sync.

## Data flow

```
 radio ─► USB sound card ─► AudioCapture ─► SquelchDetector ─► Segment
                                                                 │
                                                                 ▼
 browser ◄── WebSocket ◄── Hub ◄── Service.on_transcribed ◄── Transcriber (Whisper)
    ▲                                   │
    │                                   ├─► Database (SQLite + FTS5) and Opus audio files
    │                                   ├─► Enricher (Ollama LLM, callsign parser)
    └──── JSON API ◄────────────────────┴─► FlightTracker (ADS-B) ─► match scores
```

## Modules

| File | Role |
|---|---|
| `airscriber/__main__.py` | Command line entry point with `--demo`, `--port`, `--host` and `--data` |
| `airscriber/main.py` | FastAPI app, the `Service` that wires the pipeline, API routes and the WebSocket hub |
| `airscriber/config.py` | Loads `config.toml`, environment overrides and the saved station |
| `airscriber/audio.py` | Sound-card capture, device lookup, speech-band filter and the squelch detector |
| `airscriber/transcribe.py` | Whisper model loading, GPU choice, decoding and the acceptance tests |
| `airscriber/denoise.py` | Spectral gating, spectral subtraction and declipping |
| `airscriber/enrich.py` | Local language model prompt, runway parser and callsign merge |
| `airscriber/callsign.py` | Phonetic callsign parser and aircraft type table |
| `airscriber/flights.py` | ADS-B polling with backoff, match scoring and aircraft details |
| `airscriber/station.py` | Station validation and the FAA airport lookup |
| `airscriber/places.py` | Radar places: home, airports and landmarks |
| `airscriber/conversations.py` | Groups transmissions into conversations |
| `airscriber/db.py` | SQLite schema, queries and full-text search |
| `airscriber/storage.py` | Data folder, drive checks, library moves and `settings.json` |
| `airscriber/clock.py` | NTP-based trusted clock |
| `airscriber/asr_eval.py` | Word error rate and automatic model selection |
| `airscriber/retranscribe.py` | Command line tool that re-runs stored clips through the models |
| `airscriber/keepawake.py` | Keeps the computer awake during logging. Windows API on Windows, `caffeinate` on macOS |
| `airscriber/supervisor.py` | Windows watchdog that restarts the server and opens the app window. macOS and Linux use the `.command` launchers and systemd |
| `airscriber/demo.py` | Synthetic receiver, voices and fictional traffic for demo mode |
| `web/index.html`, `web/app.js`, `web/style.css` | The single-page UI with no build step |

## Threads

| Thread | Work |
|---|---|
| `audio` | Reads blocks from the sound card and runs the squelch detector. Demo mode uses `demo-audio` |
| `whisper` | Runs Whisper on queued segments one at a time |
| `post` pool | Saves audio, calls the language model and matches aircraft |
| `adsb-poll` | Polls ADS-B every `poll_s` seconds |
| `clock-sync` | Re-syncs time every `resync_s` seconds |
| `relocate` | Moves or copies the library during a storage change |
| asyncio loop | Serves HTTP and WebSocket clients and pushes level updates |

The `Hub` class moves messages from worker threads to the asyncio loop with `call_soon_threadsafe`.
Each browser gets its own queue.
A slow browser drops messages and never blocks the pipeline.

## Storage layout

```
data/
├── airscriber.db          SQLite database with an FTS5 index
├── audio/YYYY/MM/DD/      one Opus file per transmission
├── exports/               CSV exports
└── logs/                  rotating log files
```

The STORAGE tab can move the library to any folder or drive.
Logs always stay in the local `data/logs` folder.

## Database tables

| Table | Holds |
|---|---|
| `conversations` | Start and end times, transmission count, callsigns and summary |
| `transmissions` | Times, duration, audio path, raw and cleaned text, confidence, alternative transcript and correction |
| `flights` | Matched aircraft per transmission with position, altitude and score |
| `counters` | Running totals such as static rejects |
| `tx_fts` | Full-text index over transcripts and callsigns |

## WebSocket messages

The browser connects to `/ws` and receives JSON messages.

| `type` | Trigger |
|---|---|
| `status` | On connect and after station changes |
| `level` | Ten times a second with meter values |
| `segment` | A squelch break ends and a clip enters the queue |
| `tx` | A clip is accepted, and again after enrichment and matching |
| `reject` | A clip is discarded as static |
| `radar` | New ADS-B data arrives |
| `deleted` | A conversation is deleted |
| `storage`, `storage_error` | A library move reports progress or fails |

## Security model

Admin actions need three things.
The request must come from localhost.
It must carry an `X-AirScriber` header.
Read-only mode must be off.
The custom header forces a CORS preflight that the server never approves.
Other web sites in the same browser therefore cannot trigger admin actions.
The localhost check defeats DNS rebinding.
See [tutorial 10](tutorials/10-public-hosting.md) for safe public hosting.
