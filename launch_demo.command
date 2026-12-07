#!/usr/bin/env bash
# AirScriber demo (macOS / Linux): synthetic O'Hare Tower audio and fictional traffic. No radio needed.
cd "$(dirname "$0")" || exit 1
PY=python3
if [ ! -x ".venv/bin/python" ]; then
  echo "[AirScriber] First run: creating Python environment..."
  "$PY" -m venv .venv && .venv/bin/python -m pip install --upgrade pip && .venv/bin/python -m pip install -r requirements.txt || exit 1
fi
.venv/bin/python -m airscriber --demo --open
