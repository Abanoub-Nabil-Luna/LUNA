@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [LUNA] Creating local virtual environment...
    py -3 -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Python 3 launcher was not found. Install Python 3.10+ first.
        pause
        exit /b 1
    )
)

echo [LUNA] Installing core dependencies only...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Core dependency installation failed.
    pause
    exit /b 1
)

echo [LUNA] Starting desktop app...
".venv\Scripts\python.exe" luna_app.py
if errorlevel 1 pause
