@echo off
rem Recordings to a frozen dataset, one step at a time: import, extract, candidates, review, version.
setlocal
if not "%~1"=="" goto run
echo Steps, in this order. Add --help after a step to see its options.
echo   prepare_dataset.bat import "D:\Recordings\final.mp4" --match final --split train --approved-by "Name"
echo   prepare_dataset.bat extract --match final --every 5
echo   prepare_dataset.bat candidates --match final
echo   prepare_dataset.bat review
echo   prepare_dataset.bat version v1
echo.
call "%~dp0_run.bat" --help
call "%~dp0_run.bat" status
goto done
:run
call "%~dp0_run.bat" %*
:done
set CODE=%ERRORLEVEL%
call "%~dp0_run.bat" end
exit /b %CODE%
