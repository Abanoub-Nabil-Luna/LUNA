@echo off
setlocal
cd /d "%~dp0\.."
py -3 "%~dp0..\control_tower_cli.py" %*
exit /b %ERRORLEVEL%
