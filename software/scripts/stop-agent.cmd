@echo off
cd /d "%~dp0.."
set PYTHONUTF8=1
if not exist .venv\Scripts\python.exe exit /b 1
.venv\Scripts\python.exe scripts\student_agent.py stop
if errorlevel 1 goto failed
if not defined ENOKI_NO_PAUSE pause
exit /b 0
:failed
echo Local model stop failed. No unrelated service was stopped.
if not defined ENOKI_NO_PAUSE pause
exit /b 1
