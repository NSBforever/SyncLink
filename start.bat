@echo off
rem SyncLink: one clipboard, two worlds. Double-click to start (runs in the system tray).
setlocal
cd /d "%~dp0"

set FIRST_RUN=
if not exist ".venv\Scripts\python.exe" (
  set FIRST_RUN=1
  echo [SyncLink] First run: creating a private Python environment...
  py -3 -m venv .venv 2>nul || python -m venv .venv || goto :nopython
)

".venv\Scripts\python.exe" -c "import fastapi, uvicorn, websockets, qrcode, PIL, pystray" 2>nul
if errorlevel 1 (
  echo [SyncLink] Installing dependencies ^(first run only^)...
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt || goto :failed
)

if defined FIRST_RUN (
  ".venv\Scripts\python.exe" -m windows.autostart on >nul && echo [SyncLink] SyncLink will start by itself when you sign in to Windows. To turn this off: tray icon, Start with Windows.
)

if /i "%~1"=="--console" (
  ".venv\Scripts\python.exe" windows\launcher.py --no-tray %2 %3
  exit /b %errorlevel%
)

start "" ".venv\Scripts\pythonw.exe" windows\launcher.py %*
if not defined SYNCLINK_PORT set SYNCLINK_PORT=8765
echo [SyncLink] Running in the system tray. Dashboard: http://localhost:%SYNCLINK_PORT%/desktop
ping -n 4 127.0.0.1 >nul
exit /b 0

:nopython
echo [SyncLink] Python 3.10 or newer is required: https://www.python.org/downloads/
pause
exit /b 1

:failed
echo [SyncLink] Installing dependencies failed. Check your internet connection and run start.bat again.
pause
exit /b 1
