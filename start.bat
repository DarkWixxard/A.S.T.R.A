@echo off
REM ==========================================================
REM  A.S.T.R.A Starter fuer Windows
REM  Doppelklick = Web-HUD.  Alternativ: start.bat voice / start.bat text / start.bat tray
REM ==========================================================
cd /d "%~dp0"

if not exist .venv (
    echo [ASTRA] Erstelle virtuelle Umgebung ...
    python -m venv .venv || (echo Python 3.10+ wird benoetigt: https://www.python.org/downloads/ & pause & exit /b 1)
    call .venv\Scripts\activate.bat
    python -m pip install --upgrade pip
    pip install -r requirements.txt
) else (
    call .venv\Scripts\activate.bat
)

if "%1"=="voice" (
    pip install -q -r requirements-voice.txt
    python -m astra --voice
) else if "%1"=="tray" (
    start "" .venv\Scripts\pythonw.exe ASTRA.pyw
    exit /b 0
) else if "%1"=="text" (
    python -m astra
) else (
    start "" http://127.0.0.1:8765
    python -m astra --web
)
pause
