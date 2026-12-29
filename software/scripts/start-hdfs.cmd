@echo off
setlocal
cd /d "%~dp0.."
set PYTHONUTF8=1
if not exist .venv\Scripts\python.exe (
  echo Please prepare the project .venv with scripts\setup.cmd first.
  exit /b 1
)
.venv\Scripts\python.exe scripts\hdfs_local.py %*
set RESULT=%ERRORLEVEL%
if not "%RESULT%"=="0" if not defined ENOKI_NO_PAUSE pause
exit /b %RESULT%
