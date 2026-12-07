@echo off
REM ==========================================================
REM  AirScriber launcher (Windows)
REM  Starts the background watchdog, which runs the recorder and opens the app window.
REM  If it's already running, this just brings up the app window.
REM  Stop everything with stop_airscriber.bat.
REM ==========================================================
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [AirScriber] First run: creating Python environment ^(this takes a few minutes^)...
  py -3.13 -m venv .venv || python -m venv .venv
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 ( echo [AirScriber] Dependency install failed. & pause & exit /b 1 )
)

if not exist "models\whisper-atc-ct2\model.bin" (
  echo [AirScriber] NOTE: ATC-tuned model not installed yet. Run setup_model.bat once.
  echo              Using the general large-v3-turbo model until then.
  timeout /t 5 >nul
)

start "" ".venv\Scripts\pythonw.exe" "%~dp0airscriber_supervisor.pyw"
echo [AirScriber] Started. The app window opens when the recorder is ready (about 15 s).
echo              Logs: data\logs\   Stop: stop_airscriber.bat
timeout /t 3 >nul
