# Data sources

AirScriber does its heavy work on your computer.
Audio, transcripts and the database stay local.
A few outside services supply aircraft positions, airport facts, the time and the models.
This page lists every one of them, what AirScriber sends and how the answer is used.

Demo mode replaces the ADS-B and aircraft services with synthetic data.
It still uses the time servers and the model downloads.

## Summary

| Service | Purpose | What AirScriber sends | How often |
|---|---|---|---|
| adsb.fi Open Data | Live aircraft positions | Radar center coordinates and radius | Every 10 s |
| adsb.lol | Live aircraft positions, backup | Radar center coordinates and radius | Backup after an adsb.fi failure |
| OpenSky Network | Live aircraft positions, last resort | A bounding box around the radar center | Last resort after all others fail, at most every 4 min |
| adsbdb | Aircraft and route details | An aircraft's ICAO hex code and callsign | Once per aircraft you click |
| hexdb.io | Registered owner | An aircraft's ICAO hex code | Once per matched aircraft |
| aviationweather.gov | Airport lookup | The ICAO code you type | On each press of LOOK UP |
| NTP servers | Accurate time | A standard NTP time request | Every 10 min |
| Google, Cloudflare, NIST web sites | Fallback time | An HTTPS request for the `Date` header | Backup after an NTP failure |
| Hugging Face | Whisper model download | A file download request | Once per model |
| PyTorch package index | Conversion tools for the ATC model | A package download | Once, by `setup_model.py` |
| Ollama | Local language model | Transcripts, sent to your own computer | Every accepted transmission |

No service receives your audio or your transcripts.
The radar center you choose is the only location AirScriber shares.
Place the center at a nearby landmark to keep your exact home private.

## Live aircraft positions (ADS-B)

Aircraft broadcast their position, altitude, speed and identity on 1090 MHz.
Volunteer receivers around the world collect these broadcasts and share them.
AirScriber reads that shared data to see which aircraft are near your airport.

### adsb.fi Open Data

- Endpoint: `https://opendata.adsb.fi/api/v2/lat/{lat}/lon/{lon}/dist/{radius}`
- Sent: the radar center and search radius in nautical miles
- Received: aircraft with hex code, callsign, registration, type, position, altitude, speed, track and age
- Terms: free public API for non-commercial use with a fair-use rate limit. See [adsb.fi](https://adsb.fi).

### adsb.lol

- Endpoint: `https://api.adsb.lol/v2/point/{lat}/{lon}/{radius}`
- Sent and received: the same as adsb.fi
- Used: during adsb.fi backoff periods
- Terms: community service with data under the Open Database License (ODbL). See [adsb.lol](https://adsb.lol).

### OpenSky Network

- Endpoint: `https://opensky-network.org/api/states/all` with a bounding box
- Used: only after every primary source is backing off, at most once every 240 seconds
- Notes: anonymous access allows about 400 requests a day. OpenSky reports positions in a different format, and AirScriber converts them.
- Terms: free for research and non-commercial use. See the [OpenSky terms](https://opensky-network.org/about/terms-of-use).

### How ADS-B data is used

Every snapshot drives the radar and the contact table.
It also supplies candidates for callsign matching.
Positions older than 60 seconds are discarded.
AirScriber stores a matched aircraft's identity, position and altitude next to the transmission.
Raw snapshots are kept in memory only.
The matching math is in [methods.md](methods.md#aircraft-matching).

## Aircraft details

### adsbdb

- Endpoint: `https://api.adsbdb.com/v0/aircraft/{hex}?callsign={callsign}`
- Sent: one aircraft's hex code and callsign, on opening its card
- Received: registration, type, manufacturer, registered owner, photo links and the scheduled route
- Cached: six hours for found aircraft, one hour otherwise
- Terms: free public API. See [adsbdb.com](https://www.adsbdb.com).

### hexdb.io

- Endpoint: `https://hexdb.io/api/v1/aircraft/{hex}`
- Sent: one matched aircraft's hex code
- Received: the registered owner and aircraft type
- Cached: for the life of the app

### Outbound links

Aircraft cards and matches link to ADS-B Exchange, adsb.lol, FlightAware and the FAA aircraft registry.
These are plain links.
AirScriber contacts these sites only on a click.

## Airport lookup

### aviationweather.gov

- Endpoint: `https://aviationweather.gov/api/data/airport?ids={ICAO}&format=json`
- Operator: the NOAA Aviation Weather Center, serving FAA airport data
- Sent: the ICAO code you type in Settings under STATION
- Received: airport name, city, reference point, runways, tower status and published frequencies
- Used: to fill the station form. Nothing is saved until you press SAVE.
- Terms: US government data in the public domain

## Time

### NTP servers

The defaults are `time.nist.gov`, `pool.ntp.org`, `time.google.com` and `time.cloudflare.com`.
AirScriber sends a standard NTP request to each one every 10 minutes.
It uses the median answer to correct its own clock.
The math is in [methods.md](methods.md#trusted-time).

### HTTPS date fallback

Some networks block NTP.
AirScriber then reads the `Date` header from Google, Cloudflare and NIST web sites.
This fallback has one-second resolution.

## Models

### Whisper large-v3 and large-v3-turbo

- Source: [Hugging Face](https://huggingface.co/Systran), converted for faster-whisper
- Download: about 3 GB for large-v3 and 1.6 GB for large-v3-turbo, once, on first start
- License: MIT, from [OpenAI Whisper](https://github.com/openai/whisper)
- Runs: entirely on your computer

### ATC fine-tune (optional)

- Source: `jacktol/whisper-large-v3-finetuned-for-ATC` on Hugging Face, with `jlvdoorn/whisper-large-v3-atco2-asr` as a backup
- Download: by `setup_model.py`, which also installs CPU PyTorch and Transformers for the conversion
- Training data: ATCO2 and ATCOSIM European air traffic control recordings
- Runs: entirely on your computer

### Ollama and gemma3:4b (optional)

- Source: [Ollama](https://ollama.com) with the Google Gemma 3 4B model
- Sent: each accepted transcript plus a station prompt, to `127.0.0.1:11434` on your own computer
- Received: a cleaned transcript, callsigns, aircraft type, intent, runway and position report
- License: Gemma models use the [Gemma terms of use](https://ai.google.dev/gemma/terms)

## Bundled assets

| Asset | License |
|---|---|
| Saira Stencil One font | SIL Open Font License 1.1 |
| Orbitron font | SIL Open Font License 1.1 |
| Rajdhani font | SIL Open Font License 1.1 |
| JetBrains Mono font | SIL Open Font License 1.1 |

The fonts ship inside `web/fonts` with their license files.
The app loads nothing from font CDNs.

## Demo data

Demo mode makes all audio and traffic on your computer.
Its sources are described in [synthetic-data.md](synthetic-data.md).
