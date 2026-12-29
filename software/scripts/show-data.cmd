@echo off
cd /d "%~dp0.."
set PYTHONUTF8=1
setlocal
if not exist .venv\Scripts\python.exe (
  echo Please prepare the project .venv with scripts\setup.cmd first.
  exit /b 1
)
.venv\Scripts\python.exe scripts\show_data.py %*
exit /b %errorlevel%
