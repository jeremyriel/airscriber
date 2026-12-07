# Tutorial 3: Set your airport and frequency

You will tell AirScriber which airport and frequency you log.
AirScriber never tunes the radio.
The frequency is a label for the log, the header and exports.

## Step 1: Open the STATION tab

Open SETTINGS.
STATION is the first tab.

![Station settings](../assets/screenshots/13-settings-station.png)

## Step 2: Look up the airport

Type the ICAO code, such as KMDW for Chicago Midway.
Press LOOK UP.
AirScriber fills in the name, city, position and runways from FAA airport data.

![Looking up an airport](../assets/gifs/station-lookup.gif)

## Step 3: Pick a frequency

Published frequencies appear as chips.
Click the one your radio is tuned to.
The frequency, facility and header text fill in.

![Frequency chips after a lookup](../assets/screenshots/14-settings-station-lookup.png)

You can also type a frequency by hand.
Use that for frequencies missing from the FAA list.

## Step 4: Check the details

| Field | Purpose |
|---|---|
| Facility | Tower, Ground, CTAF and similar. It sets the language model's expectations |
| Time zone | Used for the clock, day filters and exports |
| Runways | Helps the language model read runway numbers |
| Local names | Place names kept capitalized in transcripts |

## Step 5: Save

Press SAVE.
The header updates at once.
The radar's FIELD marker moves to the new airport.

## Reset

RESET TO CONFIG FILE restores the values in `config.toml`.

Next: [tune squelch detection](04-tune-squelch.md).
