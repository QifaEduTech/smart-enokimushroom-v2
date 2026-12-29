@echo off
cd /d "%~dp0.."
set PYTHONUTF8=1
if not exist .venv\Scripts\python.exe (
  echo Please prepare the project .venv first.
  pause
  exit /b 1
)
.venv\Scripts\python.exe scripts\show_ai_live.py --remote %*
set RESULT=%ERRORLEVEL%
pause
exit /b %RESULT%
