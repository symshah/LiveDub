@echo off
title LiveDub - Install Built-in Translator
cd /d "%~dp0"

if not exist "%~dp0venv\Scripts\python.exe" (
  echo   Not installed yet. Run install.bat first.
  pause
  exit /b 1
)

echo.
echo   Installing the built-in translation engine...
echo   (removes the need for LM Studio)
echo.

REM ctranslate2 and huggingface_hub already come with faster-whisper.
REM transformers is needed only for the tokenizer - no PyTorch required.
call "%~dp0venv\Scripts\python.exe" -m pip install "transformers>=4.40" sentencepiece protobuf
if errorlevel 1 (
  echo.
  echo   Could not install the tokenizer packages.
  pause
  exit /b 1
)

"%~dp0venv\Scripts\python.exe" "%~dp0server\get_translator.py"
