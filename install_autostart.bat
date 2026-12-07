@echo off
REM ==========================================================
REM  AirScriber autostart (no admin rights needed):
REM   1. Startup-folder shortcut  -> watchdog starts at your Windows login
REM   2. Scheduled task "<product name> keepalive" every 5 min -> restarts the watchdog if it ever dies
REM      (exits immediately when it's already running)
REM   3. Desktop shortcut "AirScriber" -> opens the app window
REM  Undo with uninstall_autostart.bat
REM ==========================================================
setlocal
cd /d "%~dp0"
set "ROOT=%~dp0"
set "ROOT=%ROOT:~0,-1%"
set "PYW=%ROOT%\.venv\Scripts\pythonw.exe"
set "ENTRY=%ROOT%\airscriber_supervisor.pyw"
if not exist "%PYW%" ( echo [AirScriber] Run launch_airscriber.bat once first to create the Python environment. & pause & exit /b 1 )
set "NAME="
for /f "usebackq delims=" %%n in (`"%~dp0.venv\Scripts\python.exe" -c "from airscriber.config import load; print(load().product.name)" 2^>nul`) do set "NAME=%%n"
if not defined NAME set "NAME=AirScriber"

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws = New-Object -ComObject WScript.Shell;" ^
  "foreach ($p in @(([Environment]::GetFolderPath('Startup') + '\%NAME%.lnk'), ([Environment]::GetFolderPath('Desktop') + '\%NAME%.lnk'))) {" ^
  "  $s = $ws.CreateShortcut($p); $s.TargetPath = '%PYW%'; $s.Arguments = '\"%ENTRY%\"';" ^
  "  $s.WorkingDirectory = '%ROOT%'; $s.Description = '%NAME%'; $s.Save(); Write-Host ('[AirScriber] Shortcut: ' + $p) }"
if errorlevel 1 ( echo [AirScriber] Could not create shortcuts. & pause & exit /b 1 )

schtasks /Create /F /TN "%NAME% keepalive" /SC MINUTE /MO 5 /TR "\"%PYW%\" \"%ENTRY%\" --keepalive" >nul 2>&1
if errorlevel 1 (
  echo [AirScriber] Note: the keepalive scheduled task could not be created ^(needs permission^).
  echo              Autostart at login still works via the Startup shortcut.
) else (
  echo [AirScriber] Scheduled task "%NAME% keepalive" ^(every 5 min^) created.
)

start "" "%PYW%" "%ENTRY%"
echo [%NAME%] Autostart installed and %NAME% started.
timeout /t 5 >nul
