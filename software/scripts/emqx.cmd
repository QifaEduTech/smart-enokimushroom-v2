@echo off
setlocal
cd /d "%~dp0.."
where docker >nul 2>nul
if errorlevel 1 (
  echo Docker with Compose is required for the bundled EMQX service.
  exit /b 1
)
if /i "%~1"=="start" goto start
if /i "%~1"=="stop" goto stop
if /i "%~1"=="status" goto status
echo Usage: emqx.cmd start^|stop^|status
echo See docs\deployment.md for image, access and port configuration.
exit /b 1
:start
docker compose -p enoki-hardware -f scripts\emqx.compose.yml up -d
exit /b %errorlevel%
:stop
docker compose -p enoki-hardware -f scripts\emqx.compose.yml stop emqx
exit /b %errorlevel%
:status
docker compose -p enoki-hardware -f scripts\emqx.compose.yml ps emqx
exit /b %errorlevel%
