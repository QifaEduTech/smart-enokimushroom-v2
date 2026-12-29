@echo off
cd /d "%~dp0.."
set "ENOKI_ROOT=%cd%"

echo ============================================
echo  Enoki frontend one-click setup + rebuild
echo  (auto-install Node.js and npm deps)
echo ============================================

rem ============ Step 1: locate or install Node.js ============
set "NPMDIR=found"
where npm >nul 2>nul
if errorlevel 1 set "NPMDIR="
if not defined NPMDIR if exist "%ProgramFiles%\nodejs\npm.cmd" set "NPMDIR=%ProgramFiles%\nodejs"
if not defined NPMDIR if exist "%LOCALAPPDATA%\Programs\nodejs\npm.cmd" set "NPMDIR=%LOCALAPPDATA%\Programs\nodejs"
if not defined NPMDIR if exist "D:\nodejs\npm.cmd" set "NPMDIR=D:\nodejs"
if not defined NPMDIR if exist "C:\nodejs\npm.cmd" set "NPMDIR=C:\nodejs"
if defined NPMDIR goto node_ok

echo Node.js not found. Auto-installing Node.js 22 LTS...
set "MSI=%ENOKI_ROOT%\runtime\node-v22.23.5-x64.msi"
if not exist "%MSI%" goto download_node
echo Installer already downloaded, skip download.
goto install_node

:download_node
if not exist "%ENOKI_ROOT%\runtime" mkdir "%ENOKI_ROOT%\runtime"
echo Downloading from npmmirror.com (China mirror)...
powershell -NoProfile -Command "[Net.ServicePointManager]::SecurityProtocol='Tls12'; try { Invoke-WebRequest -Uri 'https://npmmirror.com/mirrors/node/v22.23.5/node-v22.23.5-x64.msi' -OutFile '%MSI%' -UseBasicParsing; exit 0 } catch { exit 1 }"
if not errorlevel 1 goto download_ok
echo Mirror download failed, trying nodejs.org...
powershell -NoProfile -Command "[Net.ServicePointManager]::SecurityProtocol='Tls12'; try { Invoke-WebRequest -Uri 'https://nodejs.org/dist/v22.23.5/node-v22.23.5-x64.msi' -OutFile '%MSI%' -UseBasicParsing; exit 0 } catch { exit 1 }"
if not errorlevel 1 goto download_ok
echo [ERROR] Download failed. Check network, or manually download
echo https://npmmirror.com/mirrors/node/v22.23.5/node-v22.23.5-x64.msi
echo and save it as runtime\node-v22.23.5-x64.msi, then rerun.
if not defined ENOKI_NO_PAUSE pause
exit /b 1
:download_ok
echo Download done.

:install_node
echo Installing Node.js (this opens a UAC prompt, click Yes)...
msiexec /i "%MSI%" /qn
if errorlevel 1 (
  echo Silent install failed, trying per-user install without UAC...
  msiexec /i "%MSI%" /qn ALLUSERS=2 MSIINSTALLPERUSER=1
  if errorlevel 1 (
    echo [ERROR] Node.js install failed. Double-click the MSI manually:
    echo   %MSI%
    echo Then rerun this script.
    if not defined ENOKI_NO_PAUSE pause
    exit /b 1
  )
)
if exist "%ProgramFiles%\nodejs\npm.cmd" set "NPMDIR=%ProgramFiles%\nodejs"
if not defined NPMDIR set "NPMDIR=%LOCALAPPDATA%\Programs\nodejs"
set "PATH=%NPMDIR%;%PATH%"
where npm >nul 2>nul
if errorlevel 1 (
  echo [ERROR] npm still not found after install. Close this window,
  echo run the MSI manually, then rerun this script.
  if not defined ENOKI_NO_PAUSE pause
  exit /b 1
)
echo Node.js installed OK.
goto node_ready
:node_ok
if not "%NPMDIR%"=="found" set "PATH=%NPMDIR%;%PATH%"
:node_ready
for /f "delims=" %%v in ('npm --version 2^>nul') do set "NPMVER=%%v"
echo npm version: %NPMVER%

rem ============ Step 2: desktop deps + build ============
echo.
echo [1/2] Building desktop (Vue 3 + Element Plus)...
echo desktop: checking npm deps (fast when already installed)...
pushd "%ENOKI_ROOT%\desktop"
call npm install
if errorlevel 1 goto desktop_install_failed
goto desktop_build
:desktop_install_failed
echo [ERROR] desktop npm install failed.
popd
if not defined ENOKI_NO_PAUSE pause
exit /b 1
:desktop_build
pushd "%ENOKI_ROOT%\desktop"
call npm run build
if errorlevel 1 goto desktop_build_failed
popd
echo desktop build done. Output: desktop\dist\
goto mobile_step
:desktop_build_failed
echo [ERROR] desktop build failed.
popd
if not defined ENOKI_NO_PAUSE pause
exit /b 1

rem ============ Step 3: mobile deps + build ============
:mobile_step
echo.
echo [2/2] Building mobile (uni-app: H5 + App)...
echo mobile: checking npm deps (fast when already installed)...
pushd "%ENOKI_ROOT%\mobile"
call npm install
if errorlevel 1 goto mobile_install_failed
goto mobile_h5
:mobile_install_failed
echo [ERROR] mobile npm install failed.
popd
if not defined ENOKI_NO_PAUSE pause
exit /b 1
:mobile_h5
pushd "%ENOKI_ROOT%\mobile"
call npm run build:h5
if errorlevel 1 goto mobile_h5_failed
goto mobile_app
:mobile_h5_failed
echo [ERROR] mobile H5 build failed.
popd
if not defined ENOKI_NO_PAUSE pause
exit /b 1

:mobile_app
call npm run build:app
if errorlevel 1 goto mobile_app_failed
popd
echo mobile build done. Output: mobile\dist\build\
goto done
:mobile_app_failed
echo [ERROR] mobile App build failed.
popd
if not defined ENOKI_NO_PAUSE pause
exit /b 1

:done
echo.
echo ============================================
echo  Frontend rebuild finished
echo  Remember to restart the server: scripts\start.cmd
echo  Then press Ctrl+F5 in the browser.
echo ============================================
if not defined ENOKI_NO_PAUSE pause
exit /b 0
