@echo off
rem Compares a candidate with the original model on the test pictures.
setlocal
if not "%~1"=="" goto run
echo Example: evaluate_model.bat --model NAME --data v1
echo.
call "%~dp0_run.bat" evaluate --help
goto done
:run
call "%~dp0_run.bat" evaluate %*
:done
set CODE=%ERRORLEVEL%
call "%~dp0_run.bat" end
exit /b %CODE%
