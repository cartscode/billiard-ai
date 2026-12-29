@echo off
rem Runs the tests of the shot logger and of this training utility. Extra options go to pytest.
setlocal enabledelayedexpansion
call "%~dp0_run.bat" find
if errorlevel 1 goto done
pushd "%ROOT%"
set FILES=test_playertrain.py
for %%F in (test_shotlog_*.py) do set "FILES=!FILES! %%F"
%PY% -m pytest -q %FILES% %*
set CODE=%ERRORLEVEL%
popd
if not "%CODE%"=="0" echo Not everything passed. If pytest is missing, run setup_training.bat.
call "%~dp0_run.bat" end
exit /b %CODE%
:done
call "%~dp0_run.bat" end
exit /b 1
