@echo off
setlocal
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\Programs\Python\Python311"
if not exist "%PY%\pythonw.exe" (
    echo Install Python 3.11 for your Windows account with Tk and pip to use this prototype.
    pause
    exit /b 1
)
set "PYTHONPATH=%LOCALAPPDATA%\SkydiveRemote\packages"
"%PY%\python.exe" -B -c "import aiohttp, qrcode, PIL, tkinter, webauthn" >nul 2>&1
if errorlevel 1 (
    echo Preparing the private desktop host libraries from PyPI...
    "%PY%\python.exe" -B -m pip install --disable-pip-version-check --no-input --only-binary=:all: --index-url https://pypi.org/simple --target "%PYTHONPATH%" --upgrade -r requirements.txt
    if errorlevel 1 (
        echo Setup failed. Check internet access or contact your administrator.
        pause
        exit /b 1
    )
)
"%PY%\python.exe" -B -c "import crash_log; crash_log.install('preflight'); import server, panel, supervisor"
if errorlevel 1 (
    pause
    exit /b 1
)
start "" "%PY%\pythonw.exe" -B "%~dp0supervisor.py"
