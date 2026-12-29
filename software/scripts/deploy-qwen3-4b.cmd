@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0deploy-qwen3-4b.ps1"
set "result=%errorlevel%"
if not defined ENOKI_NO_PAUSE pause
exit /b %result%
