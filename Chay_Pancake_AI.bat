@echo off
setlocal
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"

echo ==========================================
echo   PANCAKE AI CHATBOT - DANG KHOI CHAY...
echo ==========================================

set "PY_CMD="
py -3 -c "import sys" >nul 2>nul
if not errorlevel 1 (
    set "PY_CMD=py -3"
)

if not defined PY_CMD (
    python -c "import sys" >nul 2>nul
    if not errorlevel 1 (
        set "PY_CMD=python"
    )
)

if not defined PY_CMD (
    for %%V in (Python313 Python312 Python311 Python310 Python39) do (
        if not defined PY_CMD if exist "%LOCALAPPDATA%\Programs\Python\%%V\python.exe" (
            set "PY_CMD="%LOCALAPPDATA%\Programs\Python\%%V\python.exe""
        )
    )
)

if not defined PY_CMD (
    echo Khong tim thay Python 3.9+ tren may. Vui long cai dat Python 3.12.
    pause
    exit /b 1
)

start "" cmd /c "timeout /t 2 /nobreak >nul & start "" http://127.0.0.1:8787"
%PY_CMD% run.py
if errorlevel 1 (
    echo.
    echo Server da dung voi ma loi %errorlevel%.
    pause
)
