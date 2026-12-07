# Changelog

## 1.0.1 (2026-12)

### Added

- A product and domain layer. The engine stays shared, and a domain supplies identifiers, enrichment, the live map source and UI wording. AirScriber ships the airband domain.
- Autostart task and shortcut names follow the product name in config.toml.

### Fixed

- Typed corrections now read runway sides such as 28C.

## 1.0.0 (2026-12)

First public release.

### Added

- Squelch-break capture with an adaptive noise floor, pre-roll and hang time
- Two-model Whisper transcription with automatic model selection from your corrections
- Static filter with voice activity detection, confidence limits and a hallucination list
- Phonetic callsign parser plus optional local language model cleanup through Ollama
- Live ADS-B matching with a proximity radar and aircraft detail cards
- Conversation grouping, click-to-play Opus audio, full-text search and CSV export
- Station settings with FAA airport lookup for name, runways and published frequencies
- Automatic GPU selection
- NTP-based trusted time
- Demo mode with synthetic voices and fictional traffic around Chicago O'Hare
- Bundled fonts for fully offline use
- Full documentation, ten tutorials and a press kit

### Fixed

- Sound devices are rescanned before every reopen. A swapped USB card can no longer leave the app on the wrong input.
- Runway designators such as "28R" are no longer read as partial callsigns.
