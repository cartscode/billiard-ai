@echo off
setlocal
cd /d "%~dp0"
set BILLIARD_ENABLE_GEMINI=1
set YOLO_OFFLINE=true
set YOLO_AUTOINSTALL=false
set YOLO_CONFIG_DIR=%CD%\.local
if not exist videos mkdir videos
echo Open http://127.0.0.1:5000 after the server starts. Press Ctrl+C to stop.
.venv\Scripts\python.exe -c "import flask, pydantic" >nul 2>&1
if errorlevel 1 (
    python App.py
) else (
    .venv\Scripts\python.exe App.py
)
if errorlevel 1 (
    echo Check the setup output and run setup.cmd if dependencies are missing.
    pause
)
