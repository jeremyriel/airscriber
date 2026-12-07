# Tutorial 1: Your first run with the demo

You will start AirScriber in demo mode and watch the full pipeline work.
No radio or sound card is needed.

## Step 1: Start the demo

On Windows, double-click `launch_demo.bat`.
On macOS or Linux, run `chmod +x launch_demo.command` once and then double-click it.

The first start installs dependencies and downloads the Whisper model.
Expect a wait of several minutes.

## Step 2: Open the app

Your browser opens <http://127.0.0.1:47823>.
The header shows KORD, 120.750 MHz and a DEMO DATA badge.

![The demo header](../assets/screenshots/02-header.png)

## Step 3: Watch a transmission arrive

Within a minute the RX lamp lights red and the SIGNAL meter jumps.
A few seconds later the lamp turns amber for transcription.
Then a new card appears at the top of the log.

![A new conversation card arriving](../assets/gifs/new-card.gif)

## Step 4: Open a conversation

Click the card to expand it.
You will see each transmission with its transcript, tags and player.

![An expanded conversation](../assets/screenshots/09-conversation.png)

## Step 5: Listen

Press the play button on a transmission.
The player bar appears at the bottom of the window.

![The audio player](../assets/screenshots/10-playback.png)

## Step 6: Find the aircraft

Look for an ADS-B MATCH tag on a card.
Find the same callsign on the radar to the right.
Click it to open its details card.

![Aircraft details](../assets/screenshots/08-aircraft-card.png)

## Step 7: Check the system panel

The SYSTEM panel shows the demo receiver, the Whisper models and the synthetic traffic source.

![System panel](../assets/screenshots/05-system.png)

## What you learned

- How a transmission flows from squelch break to log card
- Where transcripts, tags and audio live
- How callsigns link to aircraft on the radar

Next: [connect a real radio](02-connect-radio.md).
