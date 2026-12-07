# HTTP API

AirScriber serves a JSON API on the same port as the UI.
The base address is `http://127.0.0.1:47823` by default.
FastAPI's interactive docs live at `/docs` outside read-only mode.

## Access rules

Endpoints marked admin follow three rules.

- The request must reach the server as `127.0.0.1` or `localhost`.
- The request must carry the header `X-AirScriber: 1`.
- Read-only mode must be off.

Read-only mode also disables `/api/test/inject`.

## Status

| Method | Path | Returns |
|---|---|---|
| GET | `/api/health` | `{"ok": true}` |
| GET | `/api/status` | Station, clock, audio, transcriber, language model, ADS-B, places, statistics and storage |

## Log

| Method | Path | Notes |
|---|---|---|
| GET | `/api/conversations?before_ms=&date=YYYY-MM-DD&limit=40` | Newest first. `date` filters one station-time day |
| GET | `/api/conversations/{id}` | One conversation with all its transmissions and matches |
| GET | `/api/search?q=&limit=100` | Full-text search over transcripts and callsigns |
| DELETE | `/api/conversations/{id}` | Admin. Deletes rows and audio files |
| POST | `/api/transmissions/{id}/correct` | Admin. Body `{"text": "..."}` saves a correction. An empty text removes it |

## Audio

| Method | Path | Notes |
|---|---|---|
| GET | `/audio/{id}.ogg` | The stored Opus clip |
| GET | `/audio/{id}.clean.wav?strength=0.7` | The clip with static reduced, made on request |

## Aircraft

| Method | Path | Notes |
|---|---|---|
| GET | `/api/nearby` | Latest radar snapshot with aircraft, places and source state |
| GET | `/api/aircraft/{hex}` | Details for one aircraft by 6-digit ICAO hex code |

## Station and places

| Method | Path | Notes |
|---|---|---|
| GET | `/api/station` | Current station and the `config.toml` defaults |
| GET | `/api/station/lookup?icao=KORD` | Admin. FAA airport facts with runways and frequencies |
| POST | `/api/station` | Admin. Body `{"station": {...}}` saves it. Body `{"reset": true}` restores `config.toml` values |
| GET | `/api/places` | Radar places and defaults |
| POST | `/api/places` | Admin. Body `{"places": [...]}` with exactly one center and one field |

A station body takes the keys `name`, `airport`, `city`, `frequency`, `facility`, `description`, `runways`, `lat`, `lon`, `timezone` and `vocabulary`.

## Audio input and models

| Method | Path | Notes |
|---|---|---|
| GET | `/api/audio/devices` | Admin. Input devices and the active one |
| POST | `/api/audio/input` | Admin. Body `{"name": "..."}` switches input live |
| GET | `/api/asr/scores` | Word error rates per model from corrections |
| POST | `/api/asr/settings` | Admin. Sets the primary model or automatic selection |
| POST | `/api/settings/ui` | Admin. Saves the playback device label |

## Storage and export

| Method | Path | Notes |
|---|---|---|
| GET | `/api/storage` | Admin. Library location, drive and size |
| GET | `/api/fs?path=` | Admin. Folder browser |
| POST | `/api/fs/mkdir` | Admin. Creates a folder |
| POST | `/api/storage` | Admin. Moves, copies or switches the library |
| POST | `/api/export` | Admin. Body `{"from": "YYYY-MM-DD", "to": "YYYY-MM-DD"}` writes a CSV |
| GET | `/api/exports/{name}` | Downloads a written CSV |

## Testing

| Method | Path | Notes |
|---|---|---|
| POST | `/api/test/inject` | Body is a WAV, FLAC or OGG file. The audio runs through the whole pipeline |

```bash
curl -X POST --data-binary @call.wav http://127.0.0.1:47823/api/test/inject
```

## Live updates

Connect a WebSocket to `/ws` for live messages.
The message types are listed in [architecture.md](architecture.md#websocket-messages).

## Examples

Fetch the ten newest conversations:

```bash
curl "http://127.0.0.1:47823/api/conversations?limit=10"
```

Search for a callsign:

```bash
curl "http://127.0.0.1:47823/api/search?q=UAL1482"
```

Set the station from a script:

```bash
curl -X POST http://127.0.0.1:47823/api/station \
  -H "X-AirScriber: 1" -H "Content-Type: application/json" \
  -d '{"station": {"name": "KMDW", "frequency": "135.200", "facility": "Tower", "lat": 41.7856, "lon": -87.7527, "timezone": "America/Chicago"}}'
```
