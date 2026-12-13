@echo off
cd /d "%~dp0"
wscript.exe //nologo "%~dp0Start-Coop.vbs"
if errorlevel 1 (
  echo Launcher did not start. See _dev\launcher-start.log
  pause
)
