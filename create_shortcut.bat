@echo off
rem Creates a "MediaConvDown" shortcut on your desktop that launches start.bat.
setlocal
set "APPDIR=%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$app = $env:APPDIR.TrimEnd('\');" ^
  "$desktop = [Environment]::GetFolderPath('Desktop');" ^
  "$lnk = Join-Path $desktop 'MediaConvDown.lnk';" ^
  "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk);" ^
  "$s.TargetPath = Join-Path $app 'start.bat';" ^
  "$s.WorkingDirectory = $app;" ^
  "$s.Description = 'MediaConvDown - media downloader and file converter';" ^
  "$s.WindowStyle = 7;" ^
  "$ico = Join-Path $app 'assets\icon.ico';" ^
  "if (Test-Path $ico) { $s.IconLocation = \"$ico,0\" };" ^
  "$s.Save();" ^
  "Write-Host ('Shortcut created: ' + $lnk)"
if errorlevel 1 (
    echo Failed to create the shortcut.
) else (
    echo Double-click "MediaConvDown" on your desktop to start the app.
)
pause
