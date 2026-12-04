@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo.
echo   Pyladon Guard
echo   ----------------------------------------
echo.

rem 控制台代码页与 Python 的 stdio 编码统一成 UTF-8，否则中文全是方块
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

rem Electron 应用在某些宿主的终端里启动时会继承 ELECTRON_RUN_AS_NODE=1，
rem 导致 electron.exe 以纯 Node 模式运行（没有窗口，直接报 app is undefined）
set ELECTRON_RUN_AS_NODE=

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

set "ELECTRON=desktop\node_modules\electron\dist\electron.exe"
if not exist "%ELECTRON%" (
  echo   [!] 缺少桌面运行时 desktop\node_modules。
  echo       请在该目录执行一次： cd desktop ^&^& npm install
  echo.
  pause
  exit /b 1
)

echo   [=] 客户端模式：界面走本地文件 + stdio，不占端口、不打开浏览器
echo   [=] 直接运行源码，改动立即生效，不需要每次重新打包 exe
echo.
echo   [*] 启动中…
echo.

"%ELECTRON%" desktop

echo.
echo   已退出。
pause
