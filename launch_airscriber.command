#!/usr/bin/env bash
# AirScriber one-click launcher (macOS / Linux). Opens the web UI on the configured port (47823 by default)
# On macOS make it double-clickable once with:  chmod +x launch_airscriber.command
cd "$(dirname "$0")" || exit 1
PY=python3
command -v python3.13 >/dev/null 2>&1 && PY=python3.13

if [ ! -x ".venv/bin/python" ]; then
  echo "[AirScriber] First run: creating Python environment..."
  "$PY" -m venv .venv || { echo "venv failed"; read -r -p "Press enter"; exit 1; }
  .venv/bin/python -m pip install --upgrade pip
  # CUDA wheels in requirements are Windows-only markers; everything else is cross-platform.
  .venv/bin/python -m pip install -r requirements.txt || { echo "install failed"; read -r -p "Press enter"; exit 1; }
fi

PORT=$(.venv/bin/python -c "from airscriber.config import load; print(load().server.port)" 2>/dev/null || echo 47823)
URL="http://127.0.0.1:${PORT}/"

open_url() { if command -v open >/dev/null; then open "$1"; elif command -v xdg-open >/dev/null; then xdg-open "$1"; fi; }

if curl -fs "${URL}api/health" >/dev/null 2>&1; then
  echo "[AirScriber] Already running - opening browser."; open_url "$URL"; exit 0
fi

# Keep the machine awake while running (macOS: caffeinate, Linux: systemd-inhibit if present)
WRAP=()
if command -v caffeinate >/dev/null; then WRAP=(caffeinate -is)
elif command -v systemd-inhibit >/dev/null; then WRAP=(systemd-inhibit --what=sleep:idle --why=AirScriber); fi

( for _ in $(seq 1 180); do curl -fs "${URL}api/health" >/dev/null 2>&1 && { open_url "$URL"; break; }; sleep 1; done ) &
"${WRAP[@]}" .venv/bin/python -m airscriber
