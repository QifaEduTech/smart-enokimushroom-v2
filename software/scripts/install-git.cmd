@echo off
echo ============================================
echo  Git for Windows one-click installer
echo  (China mirror first, nodejs.org backup)
echo ============================================

where git >nul 2>nul
if not errorlevel 1 (
  echo Git is already installed:
  git --version
  echo Nothing to do.
  if not defined ENOKI_NO_PAUSE pause
  exit /b 0
)

set "GITVER=2.56.1.windows.1"
set "GITEXE=Git-2.56.1-64-bit.exe"
set "GITPATH=%TEMP%\%GITEXE%"

echo Downloading Git %GITVER% from npmmirror.com (China mirror)...
powershell -NoProfile -Command "[Net.ServicePointManager]::SecurityProtocol='Tls12'; try { Invoke-WebRequest -Uri 'https://registry.npmmirror.com/-/binary/git-for-windows/v%GITVER%/%GITEXE%' -OutFile '%GITPATH%' -UseBasicParsing; exit 0 } catch { exit 1 }"
if not errorlevel 1 goto download_ok
echo Mirror failed, trying huaweicloud.com...
powershell -NoProfile -Command "[Net.ServicePointManager]::SecurityProtocol='Tls12'; try { Invoke-WebRequest -Uri 'https://mirrors.huaweicloud.com/git-for-windows/v%GITVER%/%GITEXE%' -OutFile '%GITPATH%' -UseBasicParsing; exit 0 } catch { exit 1 }"
if not errorlevel 1 goto download_ok
echo [ERROR] Download failed. Check network, or manually download from:
echo   https://registry.npmmirror.com/-/binary/git-for-windows/v%GITVER%/%GITEXE%
echo and run the exe directly.
if not defined ENOKI_NO_PAUSE pause
exit /b 1

:download_ok
echo Download done. Installing silently (no UAC needed)...
"%GITPATH%" /VERYSILENT /NORESTART /NOCANCEL /SP- /COMPONENTS="icons,ext\reg\shellhere,assoc,assoc_sh"
if errorlevel 1 goto install_failed
del "%GITPATH%" >nul 2>nul

set "PATH=%ProgramFiles%\Git\Cmd;%PATH%"
where git >nul 2>nul
if errorlevel 1 (
  echo [ERROR] git still not found after install. Close this window,
  echo reopen CMD, then check: git --version
  if not defined ENOKI_NO_PAUSE pause
  exit /b 1
)
echo ============================================
echo  Git installed OK:
git --version
echo  IMPORTANT: close this window and reopen CMD
echo  so the new PATH takes effect, then continue
echo  with:  git pull  and  scripts\build-frontend.cmd
echo ============================================
if not defined ENOKI_NO_PAUSE pause
exit /b 0

:install_failed
echo [ERROR] Install failed. Run the downloaded exe manually:
echo   %GITPATH%
echo Choose default options during install, then rerun git pull.
if not defined ENOKI_NO_PAUSE pause
exit /b 1
