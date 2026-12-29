@echo off
setlocal EnableExtensions
set "PS1=%~dp0disable-armoury-autostart.ps1"
net session >nul 2>&1
if not errorlevel 1 goto run
echo Requesting administrator rights. Please confirm the UAC prompt.
powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath 'powershell' -Verb RunAs -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File','%PS1%')"
echo If no prompt appeared, right-click this file and choose Run as administrator.
pause
exit /b 0
:run
powershell -NoProfile -ExecutionPolicy Bypass -File "%PS1%"
exit /b %errorlevel%
