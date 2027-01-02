@echo off
rem Opens the control panel.
cd /d "%~dp0"
start "" lamp-control.exe gui %*
