@echo off
setlocal

set "PROJECT_ROOT=%~dp0..\.."
set "SCRIPT_DIR=%~dp0..\scripts"
cd /d "%PROJECT_ROOT%"
conda run -n AIagentenv python "%SCRIPT_DIR%\flash_openocd.py" %*
exit /b %ERRORLEVEL%
