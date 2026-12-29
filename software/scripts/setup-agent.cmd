@echo off
cd /d "%~dp0.."
set PYTHONUTF8=1
echo Deploy the project local model service into this project directory.
echo Run setup.cmd first. This step needs network access and at least 10 GB free disk space.
if not exist .venv\Scripts\python.exe exit /b 1
.venv\Scripts\python.exe scripts\student_agent.py setup
if errorlevel 1 goto failed
if not defined ENOKI_NO_PAUSE pause
exit /b 0
:failed
echo Local model setup failed. Check the error above and runtime\logs.
if not defined ENOKI_NO_PAUSE pause
exit /b 1
