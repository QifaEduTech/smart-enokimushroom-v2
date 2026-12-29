@echo off
cd /d "%~dp0.."
set PYTHONUTF8=1
if not exist .venv\Scripts\python.exe (
  echo Please run setup.cmd first.
  if not defined ENOKI_NO_PAUSE pause
  exit /b 1
)
.venv\Scripts\python.exe scripts\manage.py stop-app
if errorlevel 1 goto failed
.venv\Scripts\python.exe scripts\manage.py backup
if errorlevel 1 goto failed
if not defined ENOKI_NO_PAUSE pause
exit /b 0
:failed
echo Operation failed. See the message above and runtime\logs.
if not defined ENOKI_NO_PAUSE pause
exit /b 1
