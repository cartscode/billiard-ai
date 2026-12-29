@echo off
rem Starts the shot logger, where the shirts of the players are taught. Extra options go to run_shotlog.py.
setlocal
call "%~dp0_run.bat" find
if errorlevel 1 goto done
echo Teach the shirts before a match. This is quick and needs no training:
echo   1. Open http://127.0.0.1:5030 when the shot logger has started.
echo   2. Press Setup, fill in the players and choose the camera or recording.
echo   3. Go to Shirts, press Show the picture, choose a person and say who it is.
echo   4. Do the same for the referee and staff with "Not a player".
echo Press Ctrl+C here to stop the shot logger.
echo.
%PY% "%ROOT%\run_shotlog.py" %*
:done
set CODE=%ERRORLEVEL%
call "%~dp0_run.bat" end
exit /b %CODE%
