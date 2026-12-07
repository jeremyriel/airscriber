# Tutorial 4: Tune squelch detection

You will adjust how AirScriber decides a transmission has started and ended.
The defaults suit most setups.
Tune them only after you see a problem.

## How detection works

AirScriber tracks the noise floor of the quiet radio.
A transmission starts after the level rises 12 dB above that floor for 100 ms.
It ends after 1.2 seconds of quiet.
The full math is in [methods.md](../methods.md#squelch-break-detection).

## Step 1: Read the meter

![Header meter with threshold and floor ticks](../assets/screenshots/02-header.png)

The grey tick is the noise floor.
The red tick is the threshold.
The numbers above the meter give the level, floor and threshold in dBFS.

## Step 2: Find your problem

| Problem | Setting in `[audio]` | Change |
|---|---|---|
| Static opens the squelch | `open_db` | Raise to 15 or 18 |
| Quiet calls are missed | `open_db` | Lower to 9 |
| First word is clipped | `preroll_s` | Raise to 0.8 |
| Calls split in two | `hang_s` | Raise to 1.8 |
| Back-to-back calls merge | `hang_s` | Lower to 0.8 |
| Short clicks are logged | `min_segment_s` | Raise to 0.6 |

## Step 3: Edit and restart

Open `config.toml` in a text editor.
Change one value at a time.
Restart AirScriber and watch a few transmissions.

## Step 4: Check the static rejects

The LOG STATISTICS panel counts static rejects.

![Log statistics](../assets/screenshots/06-statistics.png)

A few rejects an hour is normal.
A fast-rising count means static opens the squelch too often.
Raise the radio squelch or `open_db`.

## Step 5: Watch the event stream

![Event stream](../assets/screenshots/07-events.png)

The event stream shows each squelch break and each discarded clip with its reason.

Next: [review and correct transcripts](05-review-and-correct.md).
