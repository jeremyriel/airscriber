@echo off
REM Stops the AirScriber watchdog and recorder (the app window can then be closed).
REM It stays stopped (the 5-minute keepalive task respects the stop) until you log in again,
REM run launch_airscriber.bat, or use the AirScriber desktop shortcut.
setlocal
cd /d "%~dp0"
type nul > "data\supervisor.stop"
echo [AirScriber] Stop requested; waiting for the watchdog to shut down...
for /l %%i in (1,1,30) do (
  powershell -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:47823/api/health' -TimeoutSec 1 | Out-Null; exit 1 } catch { exit 0 }"
  if not errorlevel 1 if not exist "data\supervisor.stop" ( echo [AirScriber] Stopped. & goto :done )
  timeout /t 1 >nul
)
echo [AirScriber] Still running? Check data\logs\supervisor.log
:done
timeout /t 3 >nul
