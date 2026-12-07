# Synthetic data

Every screenshot, GIF and tutorial in this repository uses synthetic data.
No real radio recording, real flight track or personal location appears anywhere in the docs.
This page explains how that data is made and how to reproduce it.

## Start the demo

```bash
python -m airscriber --demo
```

You can also double-click `launch_demo.bat` on Windows or `launch_demo.command` on macOS and Linux.
The demo listens on the usual port, 47823.
Add `--port 47830` to run it beside a real station.

The demo keeps its library in `data-demo/`.
That folder has its own database, audio, logs and `settings.json`.
A real station's data stays untouched.

## The demo setting

| Item | Value |
|---|---|
| Airport | KORD, Chicago O'Hare International |
| Frequency label | 120.750 MHz, O'Hare Tower |
| Radar center (HOME) | University of Illinois Chicago, 41.8708 N, 87.6505 W |
| Time zone | America/Chicago |

The frequency comes from the FAA airport data for O'Hare.
AirScriber only uses it as a label.

## Synthetic audio

Source: `airscriber/demo.py`

### The script

The demo follows a script of twelve short exchanges between O'Hare Tower and fictional flights.
It includes landing clearances, takeoff clearances, a speed restriction, a frequency change and a runway exit.
One exchange is a burst of static with no speech.
That burst tests the speech filter and should land in STATIC REJECTS.

### The voices

The script is spoken by the text-to-speech engine of your operating system.

| System | Engine |
|---|---|
| Windows | System.Speech with the built-in David and Zira voices |
| macOS | the `say` command with built-in voices |
| Linux | `espeak-ng` or `espeak` |

Each speaker gets its own voice, rate and pitch.
The tower uses one voice and four pilot voices answer.
Rendered lines are cached in `data-demo/demo-voices/`.
The repository ships no voice recordings.

### The radio effect

Clean speech sounds too clear for airband.
Each line passes through a short effect chain.

1. Trim silence and normalize to full scale.
2. Band-pass from 350 Hz to 2.8 kHz for pilots or 3.2 kHz for the tower.
3. Soft-clip with a hyperbolic tangent curve to imitate AM compression.
4. Mix in band-limited hiss at about −30 to −34 dBFS.
5. Add an 80 ms key-up click and a 180 ms squelch tail.

### The fake receiver

The demo replaces the sound card with a generator that streams audio in real time.
Between calls it sends near-silence at about −58 dBFS, like a radio with its squelch closed.
Exchanges start 9 to 20 seconds apart.
Lines within an exchange sit 1.8 to 2.8 seconds apart.

The stream passes through the real speech-band filter and the real squelch detector.
Whisper, the speech filter, the language model and the callsign matcher all run for real.
The transcripts in the screenshots are therefore genuine model output, mistakes included.

The demo shortens the conversation gap to 6 seconds.
Each scripted exchange then shows as its own conversation.

## Synthetic traffic

Source: `airscriber/demo.py`

### The fleet

Twelve fictional aircraft fly around O'Hare.

| Callsign | Type | Role |
|---|---|---|
| UAL1482 | B738 | Arrival |
| AAL2207 | A321 | Arrival |
| DAL961 | A320 | Departure |
| SKW5634 | E75L | Arrival |
| ENY3529 | E170 | Departure |
| JBU1127 | A320 | Arrival |
| FDX1219 | B77L | Arrival |
| UAL227 | B789 | Departure |
| ASA318 | B39M | Overflight |
| FFT2216 | A20N | Overflight |
| AAL1031 | B738 | Arrival |
| N345CP | C182 | Lakefront sightseeing flight |

Flight numbers, ICAO hex codes, registrations, operators and routes are invented.
Any match with a real aircraft is a coincidence.
The aircraft details card labels every record as demo data.

### The paths

The traffic pattern repeats every 15 minutes.

- Arrivals fly a 20 NM straight-in final from the east at 140 knots on a 3 degree glidepath.
- Departures climb west and turn northwest out to 22 NM.
- Overflights cross the area from southwest to northeast at 35,000 feet.
- The Cessna orbits the lakefront at 1,700 feet.
- Airliners park at the terminal between flights and report `ground` altitude.

### Delivery

The flight tracker receives this traffic through an in-process mock HTTP transport.
The ADS-B code path matches live operation exactly, including parsing, filtering and matching.
The SYSTEM panel shows the source as `synthetic-traffic.demo`.
The demo sends nothing to the ADS-B services.

## What still uses the network

- NTP time servers, for the clock
- Hugging Face, for the first Whisper model download
- aviationweather.gov, on each press of LOOK UP in the STATION tab

## Reproducing the screenshots

1. Start the demo on port 47830 with `python -m airscriber --demo --port 47830`.
2. Let it run about ten minutes to fill the log.
3. Install the capture tools with `pip install playwright pillow` in a separate environment.
4. Run `python tools/capture/capture.py`.

The capture script drives Google Chrome through Playwright.
It replaces local folder paths and sound-card names in every API and WebSocket message.
Captures therefore show generic values only.
Screenshots go to `docs/assets/screenshots/` and GIFs to `docs/assets/gifs/`.
