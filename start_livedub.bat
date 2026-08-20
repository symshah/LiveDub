@echo off
title LiveDub Server - keep this window open
cd /d "%~dp0"

REM What the desktop shortcut runs. Clears any orphaned server first, so you
REM never see the "already running" message after closing a window uncleanly.

set PORT=8765

for /f "tokens=5" %%p in ('netstat -ano ^| findstr /r /c:"TCP.*:%PORT% .*LISTENING" 2^>nul') do (
  if not "%%p"=="0" taskkill /F /PID %%p >nul 2>&1
)

if not exist "%~dp0venv\Scripts\python.exe" (
  echo.
  echo   LiveDub isn't installed yet. Run setup.bat first.
  echo.
  pause
  exit /b 1
)

REM ---- Whisper model ------------------------------------------------------
REM tiny / base / small / medium / large-v3
set LIVEDUB_WHISPER_MODEL=small
set LIVEDUB_WHISPER_DEVICE=auto

"%~dp0venv\Scripts\python.exe" "%~dp0server\dub_server.py"

echo.
echo   Server stopped.
pause
