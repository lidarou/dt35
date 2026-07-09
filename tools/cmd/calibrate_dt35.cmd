@echo off
setlocal

set "PROJECT_ROOT=%~dp0..\.."
set "SCRIPT_DIR=%~dp0..\scripts"
cd /d "%PROJECT_ROOT%"
conda run --no-capture-output -n AIagentenv python "%SCRIPT_DIR%\calibrate_dt35_uart.py" %*
exit /b %ERRORLEVEL%
