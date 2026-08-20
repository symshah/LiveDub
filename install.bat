@echo off
title LiveDub - Install
cd /d "%~dp0"

echo.
echo   LiveDub setup
echo   ---------------------------------------------
echo.

where python >nul 2>&1
if errorlevel 1 (
  echo   Python was not found.
  echo   Install Python 3.10+ from https://www.python.org/downloads/
  echo   and tick "Add python.exe to PATH" during install.
  echo.
  pause
  exit /b 1
)

echo   Creating a private Python environment...
python -m venv "%~dp0venv"
if errorlevel 1 (
  echo   Failed to create the environment.
  pause
  exit /b 1
)

echo   Installing packages (this takes a few minutes)...
call "%~dp0venv\Scripts\python.exe" -m pip install --upgrade pip
call "%~dp0venv\Scripts\python.exe" -m pip install -r "%~dp0server\requirements.txt"
if errorlevel 1 (
  echo.
  echo   Install failed. Check your internet connection and try again.
  pause
  exit /b 1
)

echo.
echo   Done.
echo.
echo   Next:
echo     1. Start LM Studio, load a model, turn the local server ON.
echo     2. Run run_server.bat  (leave it open)
echo     3. Load the "extension" folder in Brave/Chrome at
echo        brave://extensions  ^(Developer mode -^> Load unpacked^)
echo.
pause
