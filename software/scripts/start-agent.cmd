@echo off
cd /d "%~dp0.."
set PYTHONUTF8=1
if not exist .venv\Scripts\python.exe exit /b 1
.venv\Scripts\python.exe scripts\student_agent.py start
if errorlevel 1 goto failed
if not defined ENOKI_NO_PAUSE pause
exit /b 0
:failed
echo Local model start failed. Check the error above.
if not defined ENOKI_NO_PAUSE pause
exit /b 1
