@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo.
echo   Pyladon Guard
echo   ----------------------------------------
echo.

rem Keep this file ASCII-only: cmd parses it with the ANSI code page before
rem chcp takes effect, so non-ASCII comments can be split into stray commands.
rem All Chinese messages are printed by launch_client.py instead.

set ELECTRON_RUN_AS_NODE=
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

where python >nul 2>nul
if errorlevel 1 (
  echo   [ERROR] Python not found. Install Python 3.10+ and tick "Add to PATH".
  echo.
  pause
  exit /b 1
)

python -c "import psutil" >nul 2>nul
if errorlevel 1 (
  echo   [*] Installing psutil ...
  python -m pip install psutil --quiet
)

rem Launch the packaged exe: taskbar / tray / window icons come from the app itself
rem instead of electron.exe's default icon. Rebuilds automatically when sources change.
python scripts\launch_client.py
if errorlevel 1 (
  echo.
  pause
  exit /b 1
)

echo.
echo   Running in the background. This window closes in 3 seconds.
ping -n 4 127.0.0.1 >nul
