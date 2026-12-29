@echo off
rem Brings approved corrections of the shot logger in as pictures. A person must still check every one.
setlocal
if not "%~1"=="" goto run
echo Example: import_corrections.bat --log "D:\Sharks\shotlog" --match final
echo The folder is the one that holds shotlog.db. Import the recordings of the match first.
echo.
call "%~dp0_run.bat" corrections --help
goto done
:run
call "%~dp0_run.bat" corrections %*
:done
set CODE=%ERRORLEVEL%
call "%~dp0_run.bat" end
exit /b %CODE%
