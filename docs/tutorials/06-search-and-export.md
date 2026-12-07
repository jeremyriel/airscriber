# Tutorial 6: Search and export the log

You will find calls by word or callsign and export a date range to a spreadsheet.

## Step 1: Search

Type in the search box above the log.
Try a callsign such as `UAL1482` or a phrase such as `cleared to land`.
Press Enter.

![Search results](../assets/screenshots/12-search.png)

![Typing a search](../assets/gifs/search.gif)

Matching words are highlighted.
Search covers transcripts, corrections and callsigns.

## Step 2: Filter by day

Pick a date in the date box next to the search.
The log shows that station-time day only.
Press LIVE to return to the live feed.

## Step 3: Export

Open SETTINGS and choose CSV EXPORT.
Pick a FROM and TO date, or leave both empty for everything.
Press EXPORT CSV.

![CSV export](../assets/screenshots/19-settings-export.png)

The file downloads to your browser.
A copy stays in the `exports` folder of the library.

## Columns in the export

| Column | Content |
|---|---|
| `transmission_id`, `conversation_id` | Database ids |
| `start_local`, `start_utc` | Start time in station time and in UTC |
| `duration_s` | Length in seconds |
| `callsigns` | Callsigns heard |
| `aircraft_type`, `intent`, `runway` | Details from the language model and parsers |
| `transcript` | Corrected text, or the cleaned text |
| `raw_transcript`, `confidence`, `model` | Primary model output |
| `alt_transcript`, `alt_model` | Alternative model output |
| `corrected_transcript` | Your correction |
| `clip_pct` | Share of clipped samples |
| `match_registration`, `match_type`, `match_dist_nm`, `match_alt_ft`, `match_score` | Matched aircraft |
| `audio_file` | Full path to the Opus clip |

Next: [add radar places](07-radar-places.md).
