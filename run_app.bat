@echo off
setlocal
set "PROJECT_DIR=%~dp0"
set "PYTHON=%PROJECT_DIR%.venv\Scripts\python.exe"

if not exist "%PYTHON%" (
    echo Virtual environment Python not found: "%PYTHON%" >&2
    exit /b 1
)

pushd "%PROJECT_DIR%"
"%PYTHON%" "%PROJECT_DIR%run_app.py" %*
set "EXIT_CODE=%ERRORLEVEL%"
popd
exit /b %EXIT_CODE%
