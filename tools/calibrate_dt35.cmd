@echo off
setlocal

set "PROJECT_ROOT=%~dp0.."
cd /d "%PROJECT_ROOT%"
conda run --no-capture-output -n AIagentenv python "%~dp0calibrate_dt35_uart.py" %*
exit /b %ERRORLEVEL%
