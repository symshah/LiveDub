@echo off
title LiveDub - Stop Server
setlocal enabledelayedexpansion

REM Closing the console window doesn't always kill the Python process behind
REM it. When that happens the port stays held by an invisible process and the
REM server refuses to start. This finds whatever owns the port and stops it.

set PORT=8765
if not "%~1"=="" set PORT=%~1

echo.
echo   Looking for anything holding port %PORT% ...
echo.

set FOUND=0
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /r /c:"TCP.*:%PORT% .*LISTENING"') do (
  if not "%%p"=="0" (
    for /f "tokens=1" %%n in ('tasklist /fi "PID eq %%p" /nh 2^>nul') do (
      echo   Stopping %%n  ^(PID %%p^)
    )
    taskkill /F /PID %%p >nul 2>&1
    set FOUND=1
  )
)

echo.
if "!FOUND!"=="0" (
  echo   Nothing was listening on port %PORT%.
  echo   If run_server.bat still complains, restart your PC.
) else (
  echo   Done. You can start run_server.bat again now.
)
echo.
pause
