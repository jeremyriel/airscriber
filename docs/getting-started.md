# Getting started

This guide takes you from download to a working station on Windows, macOS or Linux.
Start with the demo to see everything work before you connect a radio.

## 1. What you need

### Hardware

- A receiver that covers the VHF airband from 118 to 137 MHz in AM mode. Any scanner or airband handheld works.
- A USB sound card with a microphone or line-in jack. Inexpensive USB adapters work fine.
- A 3.5 mm audio cable from the radio's speaker or headphone jack to the sound card input.
- A computer that can stay on. Windows 10 or 11, macOS 12 or newer, or a current Linux distribution all work.

### Software for every platform

- Python 3.11 or newer
- Git, or the ZIP download from GitHub
- Optional: [Ollama](https://ollama.com) for transcript cleanup and smarter callsign extraction. Ollama runs on all three platforms.

### Windows

- Install Python from [python.org](https://www.python.org/downloads/). Tick "Add python.exe to PATH" in the installer.
- An NVIDIA GPU with a current driver makes transcription much faster. The CUDA libraries install with AirScriber.

### macOS

- Install Python from [python.org](https://www.python.org/downloads/) or with Homebrew: `brew install python@3.13`.
- Apple Silicon and Intel Macs both work.
- Transcription runs on the CPU. Whisper's CTranslate2 engine has no Apple GPU support yet.
- AirScriber uses the faster large-v3-turbo model on the CPU by default.

### Linux

- Install Python, venv support and PortAudio from your package manager.

```bash
# Debian, Ubuntu, Raspberry Pi OS
sudo apt install python3 python3-venv python3-pip libportaudio2 git
# Fedora
sudo dnf install python3 portaudio git
# Arch
sudo pacman -S python portaudio git
```

- An NVIDIA GPU needs the CUDA 12 cuBLAS and cuDNN 9 libraries. See [tutorial 8](tutorials/08-gpu-and-models.md).
- A Raspberry Pi 5 can run the small Whisper models. Large models need a desktop-class CPU or a GPU.

## 2. Download

```bash
git clone https://github.com/jeremyriel/airscriber.git
cd airscriber
```

You can also download the ZIP from the green Code button on GitHub and unzip it.

## 3. Run the demo

The demo uses synthetic voices and fictional aircraft around Chicago O'Hare.
It needs no radio and no sound card.

| Platform | Start the demo |
|---|---|
| Windows | Double-click `launch_demo.bat` |
| macOS | Run `chmod +x launch_demo.command` once in Terminal, then double-click the file |
| Linux | Run `chmod +x launch_demo.command` once, then run `./launch_demo.command` |

The first run creates a Python environment and installs the dependencies.
That step takes a few minutes.
The first transcription also downloads the Whisper model, which is up to 3 GB.

Your browser opens <http://127.0.0.1:47823>.
The first synthetic transmission arrives within a minute.

![The demo running](assets/screenshots/01-overview.png)

The demo voices come from the speech engine of your system.
Windows uses its built-in voices.
macOS uses the `say` command.
Linux needs `espeak-ng`, which installs with `sudo apt install espeak-ng`.

The demo keeps its library in `data-demo/`.
Your real station data never mixes with it.
Read [synthetic-data.md](synthetic-data.md) to see how the demo audio and traffic are made.

### Command line

Windows (PowerShell or Command Prompt):

```bat
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m airscriber --demo
```

macOS and Linux:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m airscriber --demo
```

## 4. Connect your radio

1. Plug the USB sound card into the computer.
2. Run the cable from the radio's headphone or speaker jack to the sound card's microphone or line-in jack.
3. Tune the radio to the frequency you want to log.
4. Raise the radio's squelch until it stays quiet between transmissions.
5. Start with the radio volume at about one quarter.

### macOS microphone permission

macOS asks for microphone access the first time AirScriber opens the sound card.
Allow it for Terminal, or for whichever app started AirScriber.
You can change it later in System Settings, Privacy & Security, Microphone.
AirScriber hears nothing until that permission is on.

### Linux audio

AirScriber lists the sound card's ALSA hardware entry, such as `USB Audio Device: - (hw:1,0)`.
Your user needs access to audio devices.
Most desktops grant it already.
On a headless system, add your user to the `audio` group with `sudo usermod -aG audio $USER` and log in again.

Tutorial 2 covers the levels in detail. See [tutorials/02-connect-radio.md](tutorials/02-connect-radio.md).

## 5. Start a real station

| Platform | Start AirScriber | Stop AirScriber |
|---|---|---|
| Windows | Double-click `launch_airscriber.bat` | Double-click `stop_airscriber.bat` |
| macOS | Double-click `launch_airscriber.command` | Close the Terminal window or press Ctrl+C |
| Linux | Run `./launch_airscriber.command` | Press Ctrl+C |

On Windows, a small background watchdog starts the recorder and opens the app window.
It restarts the recorder after a crash.

On macOS and Linux the launcher opens your browser once the server is ready.
It also keeps the computer awake with `caffeinate` on macOS or `systemd-inhibit` on Linux.

You can also start AirScriber by hand on any platform with `python -m airscriber` inside the virtual environment.

## 6. Set your airport and frequency

Open SETTINGS and pick the STATION tab.
Type your airport's ICAO code and press LOOK UP.
Pick the frequency you tuned and press SAVE.

![Station settings](assets/screenshots/13-settings-station.png)

AirScriber never controls the radio.
The frequency is a label for the log, the header and exports.

## 7. Pick the sound-card input

Open SETTINGS and pick the AUDIO tab.
Choose the input your radio feeds and press USE.
Keep the radio quiet for two seconds.
AirScriber measures the noise floor during that time.

![Audio settings](assets/screenshots/17-settings-audio.png)

## 8. Optional upgrades

### Faster transcription on an NVIDIA GPU (Windows and Linux)

Install a current NVIDIA driver.
AirScriber detects CUDA by itself and picks the GPU with the most free memory.
The SYSTEM panel shows `cuda:0` or similar once the GPU is in use.
Linux also needs the CUDA libraries described in [tutorial 8](tutorials/08-gpu-and-models.md).

### The ATC-tuned model

Run `setup_model.bat` on Windows or `python setup_model.py` on macOS and Linux.
It downloads an air traffic control fine-tune of Whisper large-v3 and converts it for faster-whisper.
AirScriber then runs both models on every call and learns which one suits your airport.
On a CPU-only computer the second model is skipped to keep up with traffic.

### The language model

Install [Ollama](https://ollama.com) and run `ollama pull gemma3:4b`.
AirScriber finds it at startup.
The model cleans up transcripts and extracts callsigns, runways and intent.

### Autostart

Windows, macOS and Linux each have their own method.
[Tutorial 9](tutorials/09-autostart.md) covers all three.

## Next steps

- Tour the app in [features.md](features.md).
- Follow the [tutorials](tutorials/README.md).
- Tune settings with [configuration.md](configuration.md).
- Read the [FAQ](faq.md) for common fixes.
