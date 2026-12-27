@echo off
rem Opens the control panel. The first start sets up Python packages, which takes a minute.
set "ENV=%USERPROFILE%\lamp-audio-venv"
cd /d "%~dp0"
if exist "%ENV%\ready.txt" goto start
echo Setting up, this happens only once...
if not exist "%ENV%\Scripts\python.exe" py -3 -m venv "%ENV%" || goto failed
"%ENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt || goto failed
echo ok> "%ENV%\ready.txt"
:start
start "" "%ENV%\Scripts\pythonw.exe" -m lightshow gui %*
exit /b 0
:failed
echo Setup failed. Python 3.11 or newer from python.org is needed.
pause
exit /b 1
