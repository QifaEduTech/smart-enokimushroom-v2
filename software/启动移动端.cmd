@echo off
rem 移动端（H5）一键启动：平台未运行时自动拉起，再校验移动端入口并打开浏览器。
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "ENOKI_PY=%~dp0.venv\Scripts\python.exe"
if not exist "%ENOKI_PY%" set "ENOKI_PY=python"
"%ENOKI_PY%" "%~dp0start-mobile.py"
if errorlevel 1 pause
