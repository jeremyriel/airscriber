@echo off
REM Removes AirScriber autostart (Startup shortcut + keepalive task). Keeps the desktop shortcut and your data.
setlocal
cd /d "%~dp0"
powershell -NoProfile -Command "Remove-Item -ErrorAction SilentlyContinue ([Environment]::GetFolderPath('Startup') + '\AirScriber.lnk'); Write-Host '[AirScriber] Startup shortcut removed.'"
schtasks /Delete /F /TN "AirScriber keepalive" >nul 2>&1 && echo [AirScriber] Keepalive task removed.
echo [AirScriber] Autostart removed. Use stop_airscriber.bat to stop the running copy.
timeout /t 5 >nul
