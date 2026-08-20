@echo off
title LiveDub - Setup
cd /d "%~dp0"
setlocal enabledelayedexpansion

echo.
echo   ===============================================================
echo      LiveDub - one-time setup
echo   ===============================================================
echo.
echo   This will:
echo     1. install everything LiveDub needs
echo     2. download the speech, translation and voice models
echo     3. put a LiveDub shortcut on your Desktop
echo     4. open the extensions page so you can add the extension
echo.
echo   Takes 10-20 minutes depending on your internet speed.
echo   About 2 GB is downloaded, once.
echo.
pause

REM =====================================================================
REM  1. Python
REM =====================================================================
echo.
echo   [1/6] Checking Python ...
where python >nul 2>&1
if errorlevel 1 (
  echo.
  echo   Python is not installed.
  echo.
  echo   Get it from https://www.python.org/downloads/
  echo   IMPORTANT: tick "Add python.exe to PATH" during install,
  echo   then run this setup again.
  echo.
  start https://www.python.org/downloads/
  pause
  exit /b 1
)
python --version
echo   OK.

REM =====================================================================
REM  2. Private environment
REM =====================================================================
echo.
echo   [2/6] Creating a private Python environment ...
if exist "%~dp0venv\Scripts\python.exe" (
  echo   Already exists, reusing it.
) else (
  python -m venv "%~dp0venv"
  if errorlevel 1 (
    echo   Failed to create the environment.
    pause
    exit /b 1
  )
)
set PY=%~dp0venv\Scripts\python.exe

REM =====================================================================
REM  3. Core packages
REM =====================================================================
echo.
echo   [3/6] Installing core packages ...
"%PY%" -m pip install --upgrade pip --quiet
"%PY%" -m pip install -r "%~dp0server\requirements.txt"
if errorlevel 1 (
  echo.
  echo   Package install failed. Check your internet connection.
  pause
  exit /b 1
)
echo   OK.

REM =====================================================================
REM  4. Translation model
REM =====================================================================
echo.
echo   [4/6] Installing the translator ^(about 1.2 GB^) ...
"%PY%" -m pip install "transformers>=4.40" sentencepiece protobuf --quiet
"%PY%" "%~dp0server\get_translator.py" --quiet
if errorlevel 1 (
  echo.
  echo   The built-in translator could not be installed.
  echo   LiveDub will still work if you use LM Studio instead.
  echo.
)

REM =====================================================================
REM  5. Natural voices
REM =====================================================================
echo.
echo   [5/6] Installing natural voices ^(about 340 MB^) ...
"%PY%" -m pip install kokoro-onnx onnxruntime espeakng-loader misaki --quiet
"%PY%" "%~dp0server\get_voices.py" --quiet
if errorlevel 1 (
  echo.
  echo   Natural voices could not be installed.
  echo   LiveDub will fall back to the basic Windows voices.
  echo.
)

REM =====================================================================
REM  6. Desktop shortcut
REM =====================================================================
echo.
echo   [6/6] Creating the Desktop shortcut ...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws = New-Object -ComObject WScript.Shell;" ^
  "$lnk = $ws.CreateShortcut([Environment]::GetFolderPath('Desktop') + '\LiveDub.lnk');" ^
  "$lnk.TargetPath = '%~dp0start_livedub.bat';" ^
  "$lnk.WorkingDirectory = '%~dp0';" ^
  "$lnk.IconLocation = '%~dp0LiveDub.ico';" ^
  "$lnk.Description = 'LiveDub - local AI movie dubbing';" ^
  "$lnk.Save()"
if errorlevel 1 (
  echo   Could not create the shortcut ^(not fatal^).
) else (
  echo   Done - look for LiveDub on your Desktop.
)

REM =====================================================================
REM  Extension
REM =====================================================================
echo %~dp0extension| clip

echo.
echo   ===============================================================
echo      Almost done - 3 clicks left
echo   ===============================================================
echo.
echo   Browsers block extensions from being installed automatically,
echo   so this last bit has to be done by hand. The folder path is
echo   already copied to your clipboard.
echo.
echo     1. Turn ON "Developer mode"  (top right of the page)
echo     2. Click "Load unpacked"     (top left)
echo     3. Paste with Ctrl+V in the folder box, then Enter
echo.
echo   Opening the extensions page now ...
echo.

set BROWSER=
if exist "%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe" set BROWSER=%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe
if not defined BROWSER if exist "%ProgramFiles(x86)%\BraveSoftware\Brave-Browser\Application\brave.exe" set BROWSER=%ProgramFiles(x86)%\BraveSoftware\Brave-Browser\Application\brave.exe
if not defined BROWSER if exist "%LocalAppData%\BraveSoftware\Brave-Browser\Application\brave.exe" set BROWSER=%LocalAppData%\BraveSoftware\Brave-Browser\Application\brave.exe
if not defined BROWSER if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" set BROWSER=%ProgramFiles%\Google\Chrome\Application\chrome.exe
if not defined BROWSER if exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" set BROWSER=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe
if not defined BROWSER if exist "%LocalAppData%\Google\Chrome\Application\chrome.exe" set BROWSER=%LocalAppData%\Google\Chrome\Application\chrome.exe
if not defined BROWSER if exist "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" set BROWSER=%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe

if defined BROWSER (
  start "" "!BROWSER!" "chrome://extensions"
) else (
  echo   Couldn't find your browser. Open it yourself and go to:
  echo     brave://extensions      ^(or chrome://extensions^)
)

timeout /t 3 >nul
echo.
echo   ===============================================================
echo      Setup complete
echo   ===============================================================
echo.
echo   To watch something:
echo     1. Double-click LiveDub on your Desktop  (leave it open)
echo     2. Play your video
echo     3. Click the LiveDub icon in the browser, pick the spoken
echo        language, then "Start dubbing this tab"
echo.
echo   Use F11 for fullscreen.
echo.
pause
