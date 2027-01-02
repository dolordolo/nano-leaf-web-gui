@echo off
rem Opens the control panel. The first start sets up Python packages, which takes a minute.
set "ENV=%USERPROFILE%\lamp-audio-venv"
cd /d "%~dp0"
rem The Rust version needs no setup. It is used if it was built, see rust\README.md.
if exist lamp-control.exe (
  start "" lamp-control.exe gui %*
  exit /b 0
)
if exist "%ENV%\ready.txt" goto start
echo Setting up, this happens only once...
powershell -NoProfile -ExecutionPolicy Bypass -File install.ps1 || goto failed
:start
start "" "%ENV%\Scripts\pythonw.exe" -m lightshow gui %*
exit /b 0
:failed
echo.
echo Get Python 3.13 from https://www.python.org/downloads/ if it is missing, then try again.
pause
exit /b 1
