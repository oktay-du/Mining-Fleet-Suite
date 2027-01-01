@echo off
setlocal
cd /d "%~dp0.." || exit /b 1
set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHON_JIT=1"
set "PYTHON_GIL=1"
set "NoDefaultCurrentDirectoryInExePath=1"
py -3.14 -P -s -S -B "%CD%\start314.py" node-status
set "rc=%errorlevel%"
pause
exit /b %rc%
