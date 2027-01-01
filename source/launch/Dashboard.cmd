@echo off
setlocal
cd /d "%~dp0.." || exit /b 1
set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHON_JIT=1"
set "PYTHON_GIL=1"
set "NoDefaultCurrentDirectoryInExePath=1"
py -3.14 -P -s -S -B "%CD%\start314.py" gui
set "rc=%errorlevel%"
if not "%rc%"=="0" pause
exit /b %rc%
