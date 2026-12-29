@echo off
rem Puts back the model that the shot logger used before. /y skips the question.
setlocal
call "%~dp0_run.bat" rollback --show
if errorlevel 1 goto done
if /i "%~1"=="/y" goto go
set ANSWER=
set /p "ANSWER=Go back to the model before this one? Y/N: "
if /i "%ANSWER%"=="Y" goto go
echo.
echo Nothing was changed.
set CODE=0
goto finish
:go
call "%~dp0_run.bat" rollback
:done
set CODE=%ERRORLEVEL%
:finish
call "%~dp0_run.bat" end
exit /b %CODE%
