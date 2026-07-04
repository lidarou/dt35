@echo off
setlocal

set "PROJECT_ROOT=%~dp0.."
cd /d "%PROJECT_ROOT%"
conda run -n AIagentenv python "%~dp0flash_openocd.py" %*
exit /b %ERRORLEVEL%
