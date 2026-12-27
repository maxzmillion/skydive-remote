@echo off
setlocal
cd /d "%~dp0"
title Skydive Remote Community Setup
echo Skydive Remote Community - Windows x64 setup
echo Keep this installer unelevated. No drivers or remote-access services are installed automatically.
set "PY=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if exist "%PY%" goto setup
echo Python 3.11 is required. Setup can use Windows Package Manager to install it for your user.
where winget.exe >nul 2>&1
if errorlevel 1 goto missing
choice /C YN /M "Install Python 3.11 from the official Python package with winget"
if errorlevel 2 goto finish
winget install --id Python.Python.3.11 --exact --scope user
if errorlevel 1 goto missing
if not exist "%PY%" goto missing
:setup
"%PY%" -B "%~dp0install_community.py"
if errorlevel 1 (
    echo Setup did not complete. Review the message above.
    pause
    exit /b 1
)
goto finish
:missing
echo Python 3.11 could not be located. Install the x64 per-user version from https://www.python.org/downloads/windows/ with Tk and pip, then retry.
pause
exit /b 1
:finish
pause
