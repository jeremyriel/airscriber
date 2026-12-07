# Configuration

AirScriber reads `config.toml` from the project folder at startup.
Restart the app after editing it.
The STATION, AUDIO and RADAR tabs in Settings save their choices to `settings.json`.
Those saved choices win over `config.toml`.

## Local overrides

Create `config.local.toml` next to `config.toml` for settings that belong to your station only.
Any value in it overrides `config.toml`.
Git ignores the file.
Your coordinates and devices never end up in a commit.
Updates to `config.toml` then never clash with your own settings.

```toml
# config.local.toml
[station]
name = "KMDW"
frequency = "135.200"

[server]
port = 47824

[transcribe]
device_index = 1
```

## Environment variables

Two environment variables let you run a second copy side by side:

| Variable | Effect |
|---|---|
| `AIRSCRIBER_CONFIG` | Path to a different config file |
| `AIRSCRIBER_DATA` | Path to a different data folder with its own database, audio, logs and settings |

The command line accepts `--demo`, `--port`, `--host` and `--data`.
Run `python -m airscriber --help` to see them.

## [server]

| Key | Default | Meaning |
|---|---|---|
| `host` | `"127.0.0.1"` | Address the web server binds to. `"0.0.0.0"` exposes it on your network |
| `port` | `47823` | Web UI port |
| `read_only` | `false` | Public-safe mode. Settings, deletes, exports and test endpoints are disabled |

## [station]

The airport and frequency being logged.
You can edit all of these in Settings under STATION.

| Key | Default | Meaning |
|---|---|---|
| `name` | `"KORD"` | ICAO identifier shown in the header and exports |
| `airport` | `"Chicago O'Hare International"` | Airport name used in the language model prompt |
| `city` | `"Chicago, Illinois"` | City used in the language model prompt |
| `frequency` | `"120.750"` | Frequency label in MHz. The app never tunes the radio |
| `facility` | `"Tower"` | Tower, Ground, Approach, CTAF, UNICOM or ATIS. It sets the prompt style |
| `description` | `"O'Hare Tower"` | Short text shown in the header |
| `runways` | eight O'Hare runways | Runway identifiers given to the language model |
| `lat`, `lon` | `41.9769`, `-87.9081` | Airport reference point used for distance scoring |
| `timezone` | `"America/Chicago"` | IANA time zone for display, day filters and exports |
| `vocabulary` | `["O'Hare", "Chicago"]` | Local proper nouns kept capitalized in transcripts |

## [home]

| Key | Default | Meaning |
|---|---|---|
| `label` | `"HOME"` | Name of the radar center marker |
| `lat`, `lon` | `41.8708`, `-87.6505` | Radar center and ADS-B query point. The default is the UIC campus in Chicago |

Set these to your receiver location.
The RADAR tab in Settings edits them too.

## [audio]

| Key | Default | Meaning |
|---|---|---|
| `device` | `"USB Audio Device"` | Part of the input device name. The AUDIO tab sets the exact device |
| `block_ms` | `50` | Analysis block length in milliseconds |
| `open_db` | `12.0` | Decibels above the noise floor that count as a squelch break |
| `min_open_dbfs` | `-55.0` | The threshold never drops below this absolute level |
| `open_blocks` | `2` | Consecutive loud blocks needed to open |
| `hang_s` | `1.2` | Quiet time that ends a transmission |
| `preroll_s` | `0.5` | Audio kept from before the squelch break |
| `min_segment_s` | `0.4` | Shorter breaks are ignored |
| `max_segment_s` | `60.0` | Longer transmissions are split |

The math behind these settings is in [methods.md](methods.md#squelch-break-detection).

## [transcribe]

| Key | Default | Meaning |
|---|---|---|
| `model` | `"large-v3"` | Primary Whisper model. A Hugging Face id, a size name or a local folder |
| `alt_model` | `"models/whisper-atc-ct2"` | Second model for an alternative transcript. `""` disables it |
| `fallback_model` | `"large-v3-turbo"` | Last-resort model after other loads fail |
| `cpu_model` | `"large-v3-turbo"` | Used alone on computers without a CUDA GPU |
| `device` | `"cuda"` | `"cuda"` or `"cpu"`. CUDA falls back to the CPU by itself |
| `device_index` | `"auto"` | GPU number, or `"auto"` for the GPU with the most free memory |
| `compute_type` | `"int8_float32"` | Precision on the GPU. `"float16"` suits RTX cards |
| `cpu_compute_type` | `"int8"` | Precision on the CPU |
| `beam_size` | `5` | Beam search width |
| `preemphasis` | `0.0` | Lifts the high speech band before decoding. Try 0.6 for muffled audio |
| `repetition_penalty` | `1.1` | Discourages decoder loops |
| `denoise` | `0.0` | Static removal strength from 0 to 1 |
| `denoise_method` | `"gate"` | `"gate"` for spectral gating or `"clean"` for declipping plus spectral subtraction |
| `min_speech_s` | `0.3` | Minimum detected speech for a clip to count |
| `max_no_speech_prob` | `0.6` | Clips above this no-speech probability are discarded |
| `min_avg_logprob` | `-1.2` | Clips below this average log probability are discarded |
| `initial_prompt` | `""` | Optional Whisper prompt. Leave it empty for most stations |

## [enrich]

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `true` | Use the local language model |
| `ollama_url` | `"http://127.0.0.1:11434"` | Ollama server address |
| `model` | `"gemma3:4b"` | Ollama model name |
| `timeout_s` | `30` | Request timeout |

## [flights]

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `true` | Fetch live ADS-B traffic |
| `radius_nm` | `25` | Search radius and outer radar ring in nautical miles |
| `poll_s` | `10` | Seconds between ADS-B updates |
| `match_threshold` | `70` | Minimum score for a callsign match |
| `sources` | adsb.fi, adsb.lol | URL templates tried in order |
| `opensky_fallback` | `true` | Use anonymous OpenSky as a last resort |

## [conversations]

| Key | Default | Meaning |
|---|---|---|
| `gap_s` | `45` | Transmissions closer together than this join one conversation |

## [clock]

| Key | Default | Meaning |
|---|---|---|
| `ntp_servers` | NIST, pool.ntp.org, Google, Cloudflare | Servers queried for the time |
| `resync_s` | `600` | Seconds between time checks |

## settings.json

The app writes this file next to `config.toml`.
You rarely need to edit it.

| Key | Written by |
|---|---|
| `station` | Settings, STATION tab |
| `places` | Settings, RADAR tab |
| `audio_input` | Settings, AUDIO tab |
| `audio_output_label` | Settings, AUDIO tab |
| `asr_primary`, `asr_auto` | Settings, AUDIO tab and automatic model selection |
| `data_dir` | Settings, STORAGE tab |
