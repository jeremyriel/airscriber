@echo off
setlocal
cd /d "%~dp0"
title AirScriber - model setup
if not exist ".venv\Scripts\python.exe" (
  echo [AirScriber] Creating Python environment...
  py -3.13 -m venv .venv || python -m venv .venv
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)
".venv\Scripts\python.exe" setup_model.py %*
echo.
pause
