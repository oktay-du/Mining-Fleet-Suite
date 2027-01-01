@echo off
setlocal
cd /d "%~dp0.." || exit /b 1
powershell.exe -NoProfile -File "%CD%\Windows-Setup.ps1"
set "rc=%errorlevel%"
pause
exit /b %rc%
