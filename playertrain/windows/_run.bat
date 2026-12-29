@echo off
rem Used by the other files here. Finds Python, then runs what it is given:
rem   call _run.bat find               only sets PY and ROOT
rem   call _run.bat COMMAND ...        python -m playertrain COMMAND ...
rem   call _run.bat end                waits for a key, but only after a double-click
if "%~1"=="end" goto end
for %%I in ("%~dp0..\..") do set "ROOT=%%~fI"
set PY=
if defined PLAYERTRAIN_PYTHON set PY="%PLAYERTRAIN_PYTHON%"
if not defined PY if exist "%ROOT%\.venv\Scripts\python.exe" set PY="%ROOT%\.venv\Scripts\python.exe"
if not defined PY py -3.12 -c "" >nul 2>&1 && set PY=py -3.12
if not defined PY set PY=python
%PY% -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if errorlevel 1 (
    echo Python 3.12 was not found. Install it from python.org, then run setup_training.bat.
    exit /b 1
)
set "PYTHONPATH=%ROOT%;%PYTHONPATH%"
if "%~1"=="find" exit /b 0
%PY% -P -m playertrain %*
exit /b

:end
setlocal enabledelayedexpansion
set "LINE=!cmdcmdline:"=~!"
if "!LINE:~-3!"=="~ ~" pause
exit /b 0
