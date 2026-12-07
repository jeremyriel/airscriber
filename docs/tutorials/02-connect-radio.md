# Tutorial 2: Connect a radio and sound card

You will wire a receiver to your computer and set a clean audio level.

## What you need

- An airband receiver
- A USB sound card with a microphone or line-in jack
- A 3.5 mm stereo or mono audio cable

## Step 1: Plug in the sound card

Plug the USB sound card into the computer.
Windows, macOS and Linux all detect it without extra drivers.

## Step 2: Run the cable

Connect the radio's headphone or speaker jack to the sound card's input.
Prefer a line-in jack on cards that have one.
The microphone jack works too.

## Step 3: Tune and set squelch

Tune the radio to your airport frequency.
Raise the squelch until the radio stays silent between transmissions.
Set the radio volume to about one quarter.

## Step 4: Start AirScriber

| Platform | Start |
|---|---|
| Windows | Double-click `launch_airscriber.bat` |
| macOS | Double-click `launch_airscriber.command` |
| Linux | Run `./launch_airscriber.command` |

On macOS, allow microphone access at the prompt.
AirScriber hears nothing until macOS grants it.
You can turn it on later in System Settings, Privacy & Security, Microphone.

## Step 5: Pick the input

Open SETTINGS and choose the AUDIO tab.
Select your sound card under RADIO INPUT and press USE.

| Platform | Typical name |
|---|---|
| Windows | `Microphone (USB Audio Device)` |
| macOS | `USB Audio Device` or `USB PnP Sound Device` |
| Linux | `USB Audio Device: - (hw:1,0)` |

Keep the radio quiet for two seconds.
AirScriber measures the noise floor during that time.

![Audio settings](../assets/screenshots/17-settings-audio.png)

## Step 6: Set the level

Watch the meter under the input selector during a few transmissions.
Loud calls should peak near −6 dB.
Turn the radio down at any CLIP warning.
Turn it up for calls that barely cross the threshold.

![The signal meter in motion](../assets/gifs/signal-meter.gif)

## Step 7: Pick playback speakers

Under PLAYBACK, choose your speakers or headphones.
Press TEST TONE to confirm.
Your system may default to the sound card's unused headphone jack.
Device selection works in Chrome and Edge. Firefox and Safari use the system default output.

## Troubleshooting

| Symptom | Fix |
|---|---|
| The meter never moves | Check the cable and the selected input |
| The meter sits high with no traffic | Raise the radio squelch |
| CLIP lights on every call | Lower the radio volume |
| Hum in recordings | Try another USB port or a ground-loop isolator |
| macOS meter stays at the bottom | Allow microphone access for Terminal in Privacy & Security |
| Linux shows no USB input | Install `libportaudio2` and check `arecord -l` lists the card |

Next: [set your airport and frequency](03-airport-and-frequency.md).
