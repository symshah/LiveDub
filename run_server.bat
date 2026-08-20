@echo off
title LiveDub Server - keep this window open
cd /d "%~dp0"

if not exist "%~dp0venv\Scripts\python.exe" (
  echo   Not installed yet. Run install.bat first.
  pause
  exit /b 1
)

REM ---- Whisper model size -------------------------------------------------
REM tiny    fastest, roughest
REM base    fast
REM small   good balance  (default)
REM medium  better, needs a GPU to stay real-time
REM large-v3 best, GPU only
set LIVEDUB_WHISPER_MODEL=small

REM Set to cuda if you have an NVIDIA GPU with CUDA installed.
set LIVEDUB_WHISPER_DEVICE=auto

"%~dp0venv\Scripts\python.exe" "%~dp0server\dub_server.py"

echo.
echo   Server stopped.
pause
