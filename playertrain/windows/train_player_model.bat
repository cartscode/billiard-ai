@echo off
rem Shows the training plan. Trains only with --approve.
setlocal
if not "%~1"=="" goto run
echo Example: train_player_model.bat --data v1             shows the plan
echo          train_player_model.bat --data v1 --approve   trains
echo.
call "%~dp0_run.bat" train --help
goto done
:run
call "%~dp0_run.bat" train %*
:done
set CODE=%ERRORLEVEL%
call "%~dp0_run.bat" end
exit /b %CODE%
