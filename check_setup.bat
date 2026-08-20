@echo off
title LiveDub - Setup Check
cd /d "%~dp0"

if not exist "%~dp0venv\Scripts\python.exe" (
  echo   Not installed yet. Run install.bat first.
  pause
  exit /b 1
)

REM Change this if your LM Studio uses a different port.
set LMS_URL=http://127.0.0.1:8443/v1

"%~dp0venv\Scripts\python.exe" "%~dp0server\check_setup.py" %LMS_URL%
