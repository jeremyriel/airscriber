# FAQ

## General

### What does AirScriber do?

AirScriber records aviation radio traffic from a receiver you own.
It transcribes each transmission, finds the callsigns and matches them to nearby aircraft.
The result is a searchable log with audio you can replay.

### Does AirScriber need the internet?

Transcription and the language model run offline.
The radar needs internet access for live ADS-B data.
The clock uses internet time servers.
The first start downloads the Whisper model.
After that, logging works through a network outage, and the radar recovers by itself.

### Does it tune my radio?

No.
AirScriber has no radio control.
Set your receiver to the frequency yourself.
The frequency in Settings is a label for the log.

### Does it transmit?

No.
AirScriber only listens to the audio your receiver already plays.

### Which airports does it support?

Any airport works.
The airport lookup covers airports in the FAA database, which includes US airports and many others.
Outside that database you can type the details by hand.

### Is it legal to record airband radio?

The answer depends on where you live.
Many countries allow listening.
Some restrict recording, sharing or publishing what you hear.
Check your local law before you log or share anything.
Read the [disclaimer](disclaimer.md).

## Platforms

### Which operating systems does AirScriber support?

AirScriber runs on Windows 10 and 11, macOS 12 or newer and current Linux distributions.
The web interface works in any modern browser on any device.

### Does it run on a Mac?

Yes.
Intel and Apple Silicon Macs both work.
Start it with `launch_airscriber.command` or `launch_demo.command`.
Transcription runs on the CPU.
Whisper's CTranslate2 engine has no Apple GPU support.
An M-series Mac keeps up with a typical airport frequency using large-v3-turbo.

### Why does my Mac log nothing?

macOS blocks microphone input until you allow it.
Open System Settings, Privacy & Security, Microphone.
Turn on access for Terminal, or for the app that started AirScriber.
Then restart AirScriber.

### Does it run on Linux?

Yes.
Install PortAudio first with `sudo apt install libportaudio2` or your distribution's equivalent.
NVIDIA GPUs work with the CUDA 12 libraries from [tutorial 8](tutorials/08-gpu-and-models.md).
A systemd service keeps it running. See [tutorial 9](tutorials/09-autostart.md).

### Does it run on a Raspberry Pi?

A Raspberry Pi 5 can run AirScriber with a small Whisper model.
Set `cpu_model = "small.en"` in `config.toml`.
Accuracy drops compared with the large models.
A Pi works well as a receiver box that serves the web UI to other devices.

### Which browsers work?

Current Chrome, Edge, Firefox and Safari all work.
Playback device selection depends on the browser.
Chrome and Edge support it fully.
Firefox and Safari play through the system default output.

## Hardware

### Which receiver should I use?

Any receiver that covers 118 to 137 MHz in AM mode works.
Handheld scanners, airband transceivers in receive mode and SDR receivers with audio output all work.
A good antenna matters more than an expensive radio.

### Which sound card should I use?

A basic USB audio adapter with a microphone or line-in jack is enough.
Line-in handles hotter signals.
A microphone jack works with the radio volume turned down.

### Do I need a GPU?

A GPU is optional.
An NVIDIA card with CUDA support transcribes a clip in a few seconds on Windows or Linux.
On a CPU, AirScriber uses the faster large-v3-turbo model alone.
A modern CPU or an Apple Silicon Mac keeps up with a quiet frequency.

## Audio

### The log fills with static. What should I change?

Raise the radio's squelch until it stays silent between transmissions.
Check the noise floor in the SIGNAL meter. It should sit well below the red threshold tick.
AirScriber discards most static by itself, and each discarded clip counts as a static reject.

### Transmissions are cut off at the start or end.

Raise `preroll_s` for clipped starts.
Raise `hang_s` for clipped endings.
Both live in the `[audio]` section of `config.toml`.

### The meter shows CLIP during traffic.

The input is overloaded.
Turn the radio volume down until loud calls peak around −6 dB.

### AirScriber records the wrong device.

Open SETTINGS, pick AUDIO and choose the right input.
AirScriber rescans devices each time it reopens the input.
A newly plugged card appears after you reselect it or restart.

### Playback is silent.

Your system may play through the radio sound card's empty headphone jack.
Pick your speakers under PLAYBACK in the AUDIO tab.
In Firefox and Safari, change the default output in your system's sound settings.

## Transcription

### Transcripts contain wrong words.

Airband audio is noisy and fast.
Some errors are normal.
Correct a few transcripts with CORRECT TRANSCRIPT.
After five corrections AirScriber compares both models and switches to the better one.
Installing the ATC model with `setup_model.py` often helps.

### What is the second transcript under each call?

It comes from the alternative model.
Comparing both helps you spot errors.
Your corrections score both models.

### Why is the language model optional?

The callsign parser works alone.
The language model adds cleanup, intent, runway and aircraft type.
It needs Ollama and about 4 GB of memory.

## Radar and matching

### The radar says OFFLINE.

AirScriber could not reach any ADS-B source for five minutes.
Check your internet connection.
The public services sometimes rate-limit busy addresses, and AirScriber backs off and retries.

### A callsign was heard but no aircraft matched.

The aircraft may sit outside the search radius.
Some aircraft do not broadcast ADS-B.
A misheard callsign can also miss.
Raise `radius_nm` or correct the transcript.

### Can I hide my home location?

Yes.
Set the radar center to a nearby landmark in the RADAR tab.
The center is the only location AirScriber sends to ADS-B services.

## Running

### How do I run it all the time?

On Windows, run `install_autostart.bat`.
It starts AirScriber at login and restarts it after a crash.
On macOS, add `launch_airscriber.command` to your Login Items.
On Linux, run AirScriber as a systemd service.
[Tutorial 9](tutorials/09-autostart.md) has the steps for each.

### How much disk space does it use?

Audio uses about 7 MB per hour of continuous speech.
A typical airport frequency needs far less than that per day.

### Can I share the log with others?

Yes.
Turn on read-only mode and put AirScriber behind a reverse proxy with HTTPS.
Follow [tutorial 10](tutorials/10-public-hosting.md).

### Can I run two copies on one computer?

Yes.
Give each copy its own port in its `config.local.toml`, as in `[server] port = 47824`.
Each copy keeps its own data folder and watchdog.
AirScriber shows a message on startup when the port is already taken.

### How do I update without losing my data?

Keep your station settings in `config.local.toml` and leave `config.toml` as shipped.
Stop AirScriber, run `git pull` and start it again.
The `data` folder, `settings.json`, `config.local.toml` and the `models` folder stay untouched.

### Where are my files?

The library lives in the `data` folder by default.
The STORAGE tab shows the exact path and can move it.
