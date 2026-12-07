# Tutorial 8: Speed up with a GPU and better models

You will move transcription to an NVIDIA GPU and add the air traffic control model.
GPU acceleration works on Windows and Linux with NVIDIA cards.
Macs transcribe on the CPU. Mac users can skip to step 3.

## Step 1: Update the GPU driver

Install the current NVIDIA driver for your card.
AirScriber's Whisper build needs CUDA 12 support.
The CUDA runtime libraries install with AirScriber on Windows.

On Linux, install the CUDA 12 cuBLAS and cuDNN 9 libraries into the virtual environment.

```bash
.venv/bin/pip install nvidia-cublas-cu12 "nvidia-cudnn-cu12>=9,<10"
export LD_LIBRARY_PATH=$(.venv/bin/python -c 'import os, nvidia.cublas.lib, nvidia.cudnn.lib; print(os.path.dirname(nvidia.cublas.lib.__file__) + ":" + os.path.dirname(nvidia.cudnn.lib.__file__))')
```

Add the `export` line to the script or service that starts AirScriber.
A system-wide CUDA 12 toolkit with cuDNN 9 works too.

## Step 2: Check the SYSTEM panel

Restart AirScriber.
The COMPUTE line in the SYSTEM panel shows `cuda:0` or another GPU number.

![The system panel](../assets/screenshots/05-system.png)

`device_index = "auto"` picks the GPU with the most free memory.
It prefers a card that is not driving a display.
Set a number in `config.toml` to force a card.

## Step 3: Install the ATC model

On Windows, run `setup_model.bat`.
On macOS and Linux, run `.venv/bin/python setup_model.py`.

The script downloads a Whisper large-v3 fine-tune trained on air traffic control speech.
It converts the model for faster-whisper into `models/whisper-atc-ct2`.
The conversion needs about 10 GB of free disk space.

## Step 4: Restart

AirScriber now runs both models on every accepted call.
The alternative transcript appears under each primary transcript.

## Step 5: Add the language model

Install [Ollama](https://ollama.com).
Run `ollama pull gemma3:4b`.
Restart AirScriber.
The LLM line in the SYSTEM panel shows `gemma3:4b`.

## Precision settings

| GPU family | `compute_type` |
|---|---|
| GTX 10 series and older | `int8_float32` |
| RTX 20 series and newer | `float16` or `int8_float16` |
| No GPU, including all Macs | handled by `cpu_compute_type` |

Next: [run around the clock](09-autostart.md).
