@echo off
REM Removes AirScriber autostart (Startup shortcut + keepalive task). Keeps the desktop shortcut and your data.
setlocal
cd /d "%~dp0"
set "NAME="
for /f "usebackq delims=" %%n in (`"%~dp0.venv\Scripts\python.exe" -c "from airscriber.config import load; print(load().product.name)" 2^>nul`) do set "NAME=%%n"
if not defined NAME set "NAME=AirScriber"
powershell -NoProfile -Command "Remove-Item -ErrorAction SilentlyContinue ([Environment]::GetFolderPath('Startup') + '\%NAME%.lnk'); Write-Host '[AirScriber] Startup shortcut removed.'"
schtasks /Delete /F /TN "%NAME% keepalive" >nul 2>&1 && echo [AirScriber] Keepalive task removed.
echo [AirScriber] Autostart removed. Use stop_airscriber.bat to stop the running copy.
timeout /t 5 >nul
