@echo off
setlocal EnableExtensions
title formatnt
cd /d "%~dp0"

if not defined FORMATNT_PORT set "FORMATNT_PORT=8765"
set "PORT=%FORMATNT_PORT%"
set "URL=http://localhost:%PORT%"
set "VENV_PY=%~dp0venv\Scripts\python.exe"
set "STAMP=%~dp0venv\.requirements.installed"

echo.
echo  ==========================================
echo    formatnt - local media toolkit
echo  ==========================================
echo.

rem ---------------------------------------------------------------------------
rem  Already running? Just open the browser.
rem ---------------------------------------------------------------------------
netstat -ano | findstr /r /c:":%PORT% .*LISTENING" >nul 2>&1
if not errorlevel 1 (
    echo  [i] formatnt is already running - opening %URL%
    start "" "%URL%"
    exit /b 0
)

rem ---------------------------------------------------------------------------
rem  1. Virtual environment
rem ---------------------------------------------------------------------------
if exist "%VENV_PY%" goto deps

echo  [1/4] Creating virtual environment...
set "PYEXE="
py -3 --version >nul 2>&1 && set "PYEXE=py -3"
if not defined PYEXE python --version >nul 2>&1 && set "PYEXE=python"
if not defined PYEXE goto no_python
%PYEXE% -m venv venv
if errorlevel 1 goto venv_failed
if exist "%STAMP%" del "%STAMP%"

rem ---------------------------------------------------------------------------
rem  2. Python dependencies - (re)installed when requirements.txt changes or imports break
rem ---------------------------------------------------------------------------
:deps
"%VENV_PY%" -c "import fastapi, uvicorn, multipart, yt_dlp, PIL, vtracer" >nul 2>&1 || if exist "%STAMP%" del "%STAMP%"
if exist "%STAMP%" fc /b "requirements.txt" "%STAMP%" >nul 2>&1 && goto deps_ok

echo  [2/4] Installing dependencies - this can take a minute...
"%VENV_PY%" -m pip install --upgrade pip --disable-pip-version-check -q
"%VENV_PY%" -m pip install -r requirements.txt --disable-pip-version-check
if errorlevel 1 goto pip_failed
copy /y "requirements.txt" "%STAMP%" >nul
goto ffmpeg

:deps_ok
echo  [1/4] Virtual environment OK
echo  [2/4] Dependencies OK

rem ---------------------------------------------------------------------------
rem  3. FFmpeg
rem ---------------------------------------------------------------------------
:ffmpeg
where ffmpeg >nul 2>&1 && goto ffmpeg_ok
call :find_winget_ffmpeg
if defined FFMPEG_DIR goto ffmpeg_ok

echo  [3/4] FFmpeg was not found. It is needed for downloads and audio/video work.
where winget >nul 2>&1 || goto ffmpeg_skip
choice /c YN /m "        Install FFmpeg now with winget"
if errorlevel 2 goto ffmpeg_skip
winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements
call :find_winget_ffmpeg
if defined FFMPEG_DIR goto ffmpeg_ok

:ffmpeg_skip
echo  [!] Continuing without FFmpeg - image conversion will still work.
echo      Install later with:  winget install --id Gyan.FFmpeg -e
goto ui

:ffmpeg_ok
echo  [3/4] FFmpeg OK

rem ---------------------------------------------------------------------------
rem  4. Web UI - built once (needs Node.js); rebuild with: cd web ^&^& npm run build
rem ---------------------------------------------------------------------------
:ui
if exist "formatnt\web\index.html" (
    echo  [4/4] Web UI OK
    goto launch
)
where npm >nul 2>&1 || goto no_node
echo  [4/4] Building the web UI - first run only...
pushd web
call npm ci --no-audit --no-fund
if errorlevel 1 (
    popd
    goto ui_failed
)
call npm run build
if errorlevel 1 (
    popd
    goto ui_failed
)
popd

rem ---------------------------------------------------------------------------
rem  Launch - formatnt opens the browser itself once the server answers.
rem ---------------------------------------------------------------------------
:launch
echo.
echo  Starting at %URL%
echo  Keep this window open while using formatnt. Close it or press Ctrl+C to stop.
echo.
"%VENV_PY%" -m formatnt --port %PORT%
if errorlevel 1 (
    echo.
    echo  [x] formatnt stopped with an error - see the messages above.
    pause
)
exit /b

rem ---------------------------------------------------------------------------
:find_winget_ffmpeg
set "FFMPEG_DIR="
if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\ffmpeg.exe" set "FFMPEG_DIR=%LOCALAPPDATA%\Microsoft\WinGet\Links"
if not defined FFMPEG_DIR for /f "delims=" %%F in ('dir /b /s "%LOCALAPPDATA%\Microsoft\WinGet\Packages\ffmpeg.exe" 2^>nul') do if not defined FFMPEG_DIR set "FFMPEG_DIR=%%~dpF"
if defined FFMPEG_DIR set "PATH=%FFMPEG_DIR%;%PATH%"
exit /b 0

:no_python
echo  [x] Python 3 was not found.
echo      Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH",
echo      or run:  winget install --id Python.Python.3.12 -e
pause
exit /b 1

:no_node
echo  [x] The web UI isn't built and Node.js was not found.
echo      Install it with:  winget install --id OpenJS.NodeJS.LTS -e   then run start.bat again.
pause
exit /b 1

:venv_failed
echo  [x] Could not create the virtual environment.
pause
exit /b 1

:pip_failed
echo  [x] Installing dependencies failed - check your internet connection and try again.
pause
exit /b 1

:ui_failed
echo  [x] Building the web UI failed - see the messages above.
pause
exit /b 1
