@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Install Python 3.11 or newer from python.org first.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" py -3 -m venv .venv
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -m pip install -e ".[slicer]"
if errorlevel 1 (
  pause
  exit /b 1
)
echo Ready. Open launch-classic.cmd or launch-panel-demo.cmd.
pause
