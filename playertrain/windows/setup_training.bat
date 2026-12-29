@echo off
rem Checks this computer. Shows what is missing and installs it only after a Y.
setlocal
call "%~dp0_run.bat" find
if errorlevel 1 goto done
call "%~dp0_run.bat" doctor
if not errorlevel 1 goto done

set "INDEX= --index-url https://download.pytorch.org/whl/cu128"
where nvidia-smi >nul 2>&1 || set "INDEX= --index-url https://download.pytorch.org/whl/cpu"
set VENV="%ROOT%\.venv\Scripts\python.exe"
echo.
echo If programs are missing, these commands install them in the .venv folder of this project.
echo They download about 3 GB with an NVIDIA GPU, and less without one:
echo.
if not exist %VENV% echo   %PY% -m venv "%ROOT%\.venv"
echo   %VENV% -m pip install%INDEX% torch==2.9.1 torchvision==0.24.1
echo   %VENV% -m pip install -r "%ROOT%\requirements.txt" pytest psutil
echo.
set ANSWER=
set /p "ANSWER=Run these commands now? Y/N: "
if /i not "%ANSWER%"=="Y" (
    echo.
    echo Nothing was installed.
    set CODE=1
    goto finish
)
if not exist %VENV% %PY% -m venv "%ROOT%\.venv" || goto failed
%VENV% -m pip install%INDEX% torch==2.9.1 torchvision==0.24.1 || goto failed
%VENV% -m pip install -r "%ROOT%\requirements.txt" pytest psutil || goto failed
set PLAYERTRAIN_PYTHON=
call "%~dp0_run.bat" doctor
goto done

:failed
echo The installation stopped. The message above says why. Nothing else was changed.
set CODE=1
goto finish
:done
set CODE=%ERRORLEVEL%
:finish
call "%~dp0_run.bat" end
exit /b %CODE%
