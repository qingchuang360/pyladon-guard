@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo.
echo   Pyladon
echo   ----------------------------------------
echo.

where python >nul 2>nul
if errorlevel 1 (
  echo   [!] 没找到 Python。请先安装 Python 3.10+ 并勾选 Add to PATH。
  echo.
  pause
  exit /b 1
)

python -c "import psutil" >nul 2>nul
if errorlevel 1 (
  echo   [*] 首次运行，正在安装依赖 psutil ...
  python -m pip install psutil --quiet
)

if not "%PYLADON_SKIP_BUILD%"=="1" (
  echo   [*] 打包 exe（每次启动都重打，确保跑的就是当前代码）
  python scripts\ensure_built.py --force
) else (
  echo   [=] 已跳过打包（PYLADON_SKIP_BUILD=1）
)

echo.
set "EXE=dist\pyladon-guard\pyladon-guard.exe"
if exist "%EXE%" (
  echo   [*] 启动打包版：%EXE%
  echo       关掉本窗口即停止监测。
  echo.
  "%EXE%"
) else (
  echo   [!] 没有可用的 exe，直接跑源码（改动即时生效）。
  echo.
  python -m pyladon_guard --serve
)

echo.
echo   已停止。
pause
