<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/brand/logo-lockup-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/brand/logo-lockup-light.svg">
    <img src="docs/assets/brand/logo-lockup-light.svg" alt="AirScriber" width="75%">
  </picture>
</p>

<h3 align="center">Airband reception and logging software</h3>

<p align="center">
  Live airband transcription that runs on your own computer.<br>
  Plug in a scanner, pick an airport, and every transmission becomes a searchable, playable, timestamped log.
</p>

<p align="center">
  <a href="LICENSE"><img alt="MIT License" src="https://img.shields.io/badge/license-MIT-00c853?style=flat-square&labelColor=0a0a0a"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-00c853?style=flat-square&labelColor=0a0a0a">
  <img alt="Local processing" src="https://img.shields.io/badge/processing-local-00c853?style=flat-square&labelColor=0a0a0a">
  <img alt="Windows, macOS, Linux" src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-00c853?style=flat-square&labelColor=0a0a0a">
</p>

<p align="center">
  <img src="docs/assets/gifs/hero.gif" alt="AirScriber catching a tower transmission, transcribing it and matching the aircraft on radar" width="100%">
</p>

<p align="center"><sub>Demo footage. The audio is synthetic speech and the traffic is fictional. See <a href="docs/synthetic-data.md">synthetic data</a>.</sub></p>

---

## Meet AirScriber

AirScriber listens to an aviation radio through an ordinary USB sound card.
It wakes up the moment a transmission breaks squelch.
Whisper turns the audio into text in a few seconds.
A local language model pulls out callsigns, runways and intent.
Live ADS-B data shows which aircraft is talking.
Everything lands in a clean dashboard with click-to-play audio and full-text search.

Your recordings stay on your machine.
The app needs no account or subscription.
Transcription and language models run offline on your own hardware.

## Features

| | |
|---|---|
| Squelch-break capture | An adaptive noise floor detects each transmission and trims it with pre-roll and hang time. |
| Two-model transcription | Whisper large-v3 and an ATC fine-tune both transcribe every call. You see the best one first. |
| Static filter | Voice activity detection, confidence limits and a hallucination list keep noise out of the log. |
| Callsign extraction | A phonetic parser and a local LLM read "United fourteen eighty two" as UAL1482. |
| Aircraft matching | Heard callsigns are scored against live ADS-B traffic around your airport. |
| Proximity radar | A live scope shows nearby aircraft, your home point and any landmarks you add. |
| Conversations | Calls that follow each other are grouped into one expandable thread. |
| Click-to-play audio | Every clip is stored as compact Opus audio and plays straight from the log. |
| Corrections that teach | Fix a transcript and AirScriber scores both models, then promotes the more accurate one. |
| Search and export | Full-text search across transcripts and callsigns plus CSV export for any date range. |
| Any airport | Look up an ICAO code to load runways and published frequencies from FAA data. |
| Trusted time | Timestamps come from NTP. A drifting PC clock never corrupts the log. |
| Demo mode | Synthetic voices and fictional traffic show the whole pipeline with no radio attached. |

See every feature with screenshots in [docs/features.md](docs/features.md).

## Quick start

Try the demo first. It needs no radio.

| Platform | One click |
|---|---|
| Windows | Double-click `launch_demo.bat` |
| macOS | Run `chmod +x launch_demo.command` once, then double-click it |
| Linux | Run `chmod +x launch_demo.command` once, then `./launch_demo.command` |

Or use the command line.

#### Windows

```bat
git clone https://github.com/jeremyriel/airscriber.git
cd airscriber
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m airscriber --demo
```

#### macOS and Linux

```bash
git clone https://github.com/jeremyriel/airscriber.git
cd airscriber
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m airscriber --demo
```

Open <http://127.0.0.1:47823> in a browser.
Synthetic O'Hare Tower traffic starts arriving within a minute.

Linux needs PortAudio first, for example `sudo apt install libportaudio2`.
Platform details live in [docs/getting-started.md](docs/getting-started.md).

## What you need

- A receiver that covers the airband (118 to 137 MHz AM). A handheld scanner works well.
- A USB sound card with a microphone or line input, plus a 3.5 mm audio cable.
- A Windows, macOS or Linux computer with Python 3.11 or newer.
- Optional: an NVIDIA GPU on Windows or Linux for fast transcription. CPUs and Apple Silicon Macs work too.
- Optional: [Ollama](https://ollama.com) with `gemma3:4b` for transcript cleanup and smarter callsign extraction.

## Documentation

| Guide | What you will find |
|---|---|
| [Getting started](docs/getting-started.md) | Install, first run and connecting a radio |
| [Features](docs/features.md) | A screenshot tour of every part of the app |
| [Tutorials](docs/tutorials/README.md) | Ten step-by-step guides from demo to public hosting |
| [Configuration](docs/configuration.md) | Every setting in `config.toml` explained |
| [Data sources](docs/data-sources.md) | Each outside service, what it receives and how its data is used |
| [Methods](docs/methods.md) | The signal processing, scoring and timing math |
| [Architecture](docs/architecture.md) | How the pieces fit together |
| [HTTP API](docs/api.md) | Endpoints for scripts and integrations |
| [Synthetic data](docs/synthetic-data.md) | How the demo audio and traffic are generated |
| [FAQ](docs/faq.md) | Common questions and fixes |
| [Disclaimer](docs/disclaimer.md) | No warranty, legal notes and privacy |
| [About](docs/about.md) | Who made AirScriber |

## Good to know

AirScriber is a listening and logging tool.
It never transmits and never tunes your radio.
The frequency you enter is a label for the log.
Rules about receiving and recording airband radio differ between countries.
Check yours first.
AirScriber is unfit for navigation, air traffic control or any safety-of-life use.
Read the full [disclaimer](docs/disclaimer.md).

## License

AirScriber is released under the [MIT License](LICENSE).
Copyright © 2026 Jeremy Riel.
Bundled fonts use the SIL Open Font License. Their license files sit in [web/fonts](web/fonts).

<p align="center"><img src="docs/assets/brand/logo-mark-tile.svg" width="48" alt=""></p>
<p align="center"><sub>Made by <a href="https://www.jeremyriel.com">Jeremy Riel</a></sub></p>
