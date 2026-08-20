@echo off
title LiveDub - Install Natural Voices
cd /d "%~dp0"

if not exist "%~dp0venv\Scripts\python.exe" (
  echo   Not installed yet. Run install.bat first.
  pause
  exit /b 1
)

echo.
echo   Installing the Kokoro neural voice engine...
echo.

REM espeakng-loader and misaki provide the pronunciation engine. Without
REM them kokoro-onnx installs fine but fails at synthesis time on Windows.
call "%~dp0venv\Scripts\python.exe" -m pip install kokoro-onnx onnxruntime espeakng-loader misaki
if errorlevel 1 (
  echo.
  echo   Could not install kokoro-onnx.
  echo   LiveDub will keep working with the basic Windows voices.
  pause
  exit /b 1
)

"%~dp0venv\Scripts\python.exe" "%~dp0server\get_voices.py"
