@echo off
setlocal EnableExtensions
title MediaConvDown
cd /d "%~dp0"

if not defined MCD_PORT set "MCD_PORT=8501"
set "PORT=%MCD_PORT%"
set "URL=http://localhost:%PORT%"
set "VENV_PY=%~dp0venv\Scripts\python.exe"
set "STAMP=%~dp0venv\.requirements.installed"

echo.
echo  ==========================================
echo    MediaConvDown - media downloader ^& converter
echo  ==========================================
echo.

rem ---------------------------------------------------------------------------
rem  Already running? Just open the browser.
rem ---------------------------------------------------------------------------
netstat -ano | findstr /r /c:":%PORT% .*LISTENING" >nul 2>&1
if not errorlevel 1 (
    echo  [i] App is already running - opening %URL%
    start "" "%URL%"
    exit /b 0
)

rem ---------------------------------------------------------------------------
rem  1. Virtual environment
rem ---------------------------------------------------------------------------
if exist "%VENV_PY%" goto deps

echo  [1/3] Creating virtual environment...
set "PYEXE="
py -3 --version >nul 2>&1 && set "PYEXE=py -3"
if not defined PYEXE python --version >nul 2>&1 && set "PYEXE=python"
if not defined PYEXE goto no_python
%PYEXE% -m venv venv
if errorlevel 1 goto venv_failed
if exist "%STAMP%" del "%STAMP%"

rem ---------------------------------------------------------------------------
rem  2. Dependencies - (re)installed when requirements.txt changes or imports break
rem ---------------------------------------------------------------------------
:deps
"%VENV_PY%" -c "import streamlit, yt_dlp, PIL, ffmpeg" >nul 2>&1 || if exist "%STAMP%" del "%STAMP%"
if exist "%STAMP%" fc /b "requirements.txt" "%STAMP%" >nul 2>&1 && goto deps_ok

echo  [2/3] Installing dependencies - this can take a minute...
"%VENV_PY%" -m pip install --upgrade pip --disable-pip-version-check -q
"%VENV_PY%" -m pip install -r requirements.txt --disable-pip-version-check
if errorlevel 1 goto pip_failed
copy /y "requirements.txt" "%STAMP%" >nul
goto ffmpeg

:deps_ok
echo  [1/3] Virtual environment OK
echo  [2/3] Dependencies OK

rem ---------------------------------------------------------------------------
rem  3. FFmpeg
rem ---------------------------------------------------------------------------
:ffmpeg
where ffmpeg >nul 2>&1 && goto ffmpeg_ok
call :find_winget_ffmpeg
if defined FFMPEG_DIR goto ffmpeg_ok

echo  [3/3] FFmpeg was not found. It is needed for downloads and audio/video conversion.
where winget >nul 2>&1 || goto ffmpeg_skip
choice /c YN /m "        Install FFmpeg now with winget"
if errorlevel 2 goto ffmpeg_skip
winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements
call :find_winget_ffmpeg
if defined FFMPEG_DIR goto ffmpeg_ok

:ffmpeg_skip
echo  [!] Continuing without FFmpeg - image conversion will still work.
echo      Install later with:  winget install --id Gyan.FFmpeg -e
goto launch

:ffmpeg_ok
echo  [3/3] FFmpeg OK

rem ---------------------------------------------------------------------------
rem  Launch - a hidden helper opens the browser once the server answers.
rem ---------------------------------------------------------------------------
:launch
echo.
echo  Starting at %URL%
echo  Keep this window open while using the app. Close it or press Ctrl+C to stop.
echo.
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "for($i=0;$i -lt 120;$i++){try{Invoke-WebRequest 'http://127.0.0.1:%PORT%/_stcore/health' -UseBasicParsing -TimeoutSec 1 | Out-Null; Start-Process '%URL%'; break}catch{Start-Sleep -Milliseconds 500}}"
"%VENV_PY%" -m streamlit run app.py --server.port %PORT% --server.headless true
if errorlevel 1 (
    echo.
    echo  [x] The app stopped with an error - see the messages above.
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

:venv_failed
echo  [x] Could not create the virtual environment.
pause
exit /b 1

:pip_failed
echo  [x] Installing dependencies failed - check your internet connection and try again.
pause
exit /b 1
