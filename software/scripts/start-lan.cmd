@echo off
chcp 65001 >nul
cd /d "%~dp0.."
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-rack.ps1" -Lan
echo.
if not defined ENOKI_NO_PAUSE pause
