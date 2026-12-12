@echo off
setlocal
cd /d "%~dp0"
if exist "FurDLP-Studio.exe" (
  start "" "FurDLP-Studio.exe" --panel-demo
  exit /b
)
if exist "dist\FurDLP-Studio-3\FurDLP-Studio.exe" (
  start "" "dist\FurDLP-Studio-3\FurDLP-Studio.exe" --panel-demo
  exit /b
)
if not exist ".venv\Scripts\pythonw.exe" (
  echo Please run setup-windows.cmd first.
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m furdlp.studio_entry --panel-demo
