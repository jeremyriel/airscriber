@echo off
REM AirScriber demo: synthetic O'Hare Tower audio and fictional traffic. No radio needed.
REM It keeps its own data in data-demo\ and opens the app in your browser when ready.
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo [AirScriber] First run: creating Python environment ^(this takes a few minutes^)...
  py -3.13 -m venv .venv || python -m venv .venv
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 ( echo [AirScriber] Dependency install failed. & pause & exit /b 1 )
)
echo [AirScriber] Starting the demo. The first start downloads the Whisper model ^(up to 3 GB^).
echo              Close this window to stop the demo.
".venv\Scripts\python.exe" -m airscriber --demo --open
if errorlevel 1 pause
