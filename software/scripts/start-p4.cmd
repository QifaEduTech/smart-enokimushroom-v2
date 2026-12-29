@echo off
setlocal
cd /d "%~dp0.."
echo 平台已内置摄像头接收端（app/camera_ingress.py，2026-12-08 起）：
echo   运行 scripts\start.cmd 后平台自动监听 500/snapshot，摄像头推图即自动建档并可预览，
echo   不需要 runtime\p4-token.txt，也不需要本脚本。
echo 本脚本只在“接收端要单独跑在另一台电脑”时才需要。
echo.
if not exist .venv\Scripts\python.exe (
  echo Run scripts\setup.cmd first.
  exit /b 1
)
if not exist runtime\p4-token.txt (
  echo Register camera ESP32-P4 and save its token to runtime\p4-token.txt first.
  pause
  exit /b 1
)
set "P4_TOKEN_FILE=%CD%\runtime\p4-token.txt"
for /f %%p in ('.venv\Scripts\python.exe -c "from app.config import settings; print(settings()['web_port'])"') do set "P4_FRAME_URL=http://127.0.0.1:%%p/api/cameras/ESP32-P4/frame"
if not defined P4_FRAME_URL exit /b 1
.venv\Scripts\python.exe scripts\p4_receiver.py
exit /b %errorlevel%
