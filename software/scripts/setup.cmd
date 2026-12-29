@echo off
cd /d "%~dp0.."
set PYTHONUTF8=1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\bootstrap.ps1 %*
if errorlevel 1 goto failed
if not defined ENOKI_NO_PAUSE pause
exit /b 0
:failed
echo Operation failed. See the message above and runtime\logs.
if not defined ENOKI_NO_PAUSE pause
exit /b 1
