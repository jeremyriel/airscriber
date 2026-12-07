# Features

This page walks through every part of AirScriber.
All screenshots come from demo mode with synthetic audio and fictional traffic around Chicago O'Hare.

![The full AirScriber window](assets/screenshots/01-overview.png)

## The header

![Header with station, signal meter, scope and clock](assets/screenshots/02-header.png)

The header shows the station you are logging on the left.
It reads the airport identifier, the frequency and a short description.
A DEMO DATA badge appears in demo mode.

The round RX lamp lights red during a transmission.
It turns amber during transcription.

The SIGNAL meter shows the live input level in dBFS.
A red tick marks the squelch-break threshold.
A grey tick marks the measured noise floor.
A CLIP warning flags an overloaded input.

Under the meter, a scrolling scope draws the recent signal envelope.

The clock on the right shows station time from NTP.
The SYNC badge reports the measured accuracy of that time.

![The signal meter and RX lamp during a transmission](assets/gifs/signal-meter.gif)

## The transmission log

![The live transmission log](assets/screenshots/03-feed.png)

New conversations appear at the top of the log within seconds.
Each card shows the start time, the callsigns heard, a summary line, the number of transmissions and the total duration.
The play button on the right plays the whole conversation in order.

![A new conversation card arriving](assets/gifs/new-card.gif)

The toolbar above the log holds four controls:

- the search box for transcripts and callsigns
- a date picker that shows one day of the log
- the LIVE button, which returns to the live feed
- the SETTINGS button

The pipeline indicator at the far right shows what the transcriber is doing.

## Conversations

![An expanded conversation](assets/screenshots/09-conversation.png)

Click a card to expand it.
Each transmission inside has its own player, its timestamp and its transcript.
The transcript you see first is the cleaned primary text.
The raw output of the primary model sits underneath.
The second model's transcript appears below that as an alternative.

Tags show the matched aircraft, the runway and the intent the language model found.
A matched aircraft links out to public flight tracking pages.
NO ADS-B CONTACT MATCHED means no nearby aircraft fit the callsign.

## Audio playback

![The audio player bar](assets/screenshots/10-playback.png)

![Playback in motion](assets/gifs/playback.gif)

Press play on any transmission to hear it.
The player bar at the bottom shows progress and lets you seek.
The CLEAN button plays a version with static reduced.
Audio is stored as Opus at about 16 kbps, which keeps an hour of traffic under 10 MB.

## Correcting transcripts

![The correction editor](assets/screenshots/11-correction.png)

Click CORRECT TRANSCRIPT under any transmission to type what was really said.
Corrected transmissions show a VERIFIED chip.
Each correction scores both Whisper models by word error rate.
AirScriber can switch to the more accurate model after five corrected clips.
The scoring math is in [methods.md](methods.md#model-scoring).

## Search

![Search results for "cleared to land"](assets/screenshots/12-search.png)

![Searching the log](assets/gifs/search.gif)

Type in the search box to find words in any transcript or callsign.
Matches are highlighted in the results.
Search uses the SQLite FTS5 full-text index.
Results arrive instantly even across months of traffic.

## Proximity radar

![The proximity radar](assets/screenshots/04-radar.png)

![The radar sweep](assets/gifs/radar.gif)

The radar centers on your HOME place.
Rings mark distance in nautical miles out to the search radius.
Each aircraft shows its callsign, its altitude in hundreds of feet and a heading arrow.
Your airport and any landmarks you add appear as labeled markers.
The table under the scope lists every contact with type, altitude and distance.

## Aircraft details

![Aircraft details card](assets/screenshots/08-aircraft-card.png)

Click an aircraft on the scope or in the table to open its card.
The card shows registration, type, operator, route and live position data.
Links lead to public tracking sites for more history.

## System panel

![The system panel](assets/screenshots/05-system.png)

The SYSTEM panel reports the health of each part of the pipeline.
It lists the audio input, the Whisper models and the compute device.
It also shows the time of the last decode, the language model state, the ADS-B source and the grouping rule.
Warnings appear here in amber.

## Log statistics

![Log statistics](assets/screenshots/06-statistics.png)

The statistics panel counts conversations, transmissions, stored audio, matched flights and static rejects.
A static reject is a squelch break that held no speech.

## Event stream

![Event stream](assets/screenshots/07-events.png)

The event stream is a running list of what the app just did.
It shows squelch breaks, accepted transcripts, discarded clips and aircraft matches.

## Settings: station

![Station settings](assets/screenshots/13-settings-station.png)

The STATION tab holds the airport and frequency you are logging.
Type an ICAO code and press LOOK UP to fill in the details from FAA airport data.

![Looking up Chicago Midway](assets/screenshots/14-settings-station-lookup.png)

![Station lookup in motion](assets/gifs/station-lookup.gif)

Published frequencies appear as chips.
Click one to use it as the log label.
AirScriber never tunes the radio.
Set the receiver to the same frequency yourself.

## Settings: storage

![Storage settings](assets/screenshots/15-settings-storage.png)

The STORAGE tab shows where the library lives and how much space it uses.
CHANGE LOCATION opens a folder browser.

![Choosing a new storage folder](assets/screenshots/16-settings-storage-browse.png)

You can MOVE the library, COPY it or SWITCH to a new empty library.
Every move is verified file by file before the originals are removed.

## Settings: audio

![Audio settings](assets/screenshots/17-settings-audio.png)

The AUDIO tab picks the sound-card input the radio feeds.
A live meter helps you set the radio volume.
The TRANSCRIPTION MODELS box shows each model's accuracy from your corrections.
The PLAYBACK selector picks the speakers for clip playback in Chrome and Edge.

## Settings: radar places

![Radar places](assets/screenshots/18-settings-radar.png)

The RADAR tab lists the labeled points on the scope.
Paste coordinates straight from a map app.
CENTER marks the middle of the radar and the ADS-B search point.
FIELD marks the airport whose radio you log.

## Settings: CSV export

![CSV export](assets/screenshots/19-settings-export.png)

The CSV EXPORT tab writes the log for a date range to a spreadsheet file.
Each row holds the time, the callsigns, the transcript, the matched aircraft and the audio file path.

## Deleting a conversation

![Delete confirmation](assets/screenshots/20-delete-confirm.png)

Expanded conversations have a delete button.
A confirmation dialog appears before anything is removed.
Deletion removes the database rows and the audio files together.

## Empty state

![Empty log](assets/screenshots/21-empty-state.png)

A fresh install shows this screen until the first transmission arrives.

## Phone and tablet layout

<img src="assets/screenshots/22-mobile.png" alt="AirScriber on a phone-sized screen" width="320">

The layout stacks into one column on narrow screens.
Read-only mode makes this view safe to share on a network. See [tutorial 10](tutorials/10-public-hosting.md).
