@echo off
setlocal
cd /d "%~dp0"
if exist "FurDLP-Studio.exe" (
  start "" "FurDLP-Studio.exe" --classic
  exit /b
)
if not exist ".venv\Scripts\pythonw.exe" (
  echo Please run setup-windows.cmd first.
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m furdlp gui
