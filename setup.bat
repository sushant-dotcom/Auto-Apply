@echo off
setlocal
cd /d "%~dp0"
title Auto-Apply setup

set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=python"
if not defined PY (
    echo Python 3.10 or newer is needed. Installing it now - it is free...
    winget install --exact --id Python.Python.3.13 --scope user
    echo.
    echo When the installation has finished, close this window and open setup.bat again.
    echo If it failed, install Python from https://www.python.org/downloads/
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv || goto :failed
echo Installing the parts Auto-Apply needs...
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r requirements.txt || goto :failed

".venv\Scripts\python.exe" -m autoapply setup || goto :failed
".venv\Scripts\python.exe" -m autoapply login
if errorlevel 1 echo You can log in later: double-click auto-apply.bat and choose 2.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-task.ps1" || goto :failed

echo.
echo Setup is complete. Auto-Apply is in PRACTICE mode: it shows what it would do
echo and sends nothing. Double-click auto-apply.bat to try it now or to go live.
pause
exit /b 0

:failed
echo.
echo Setup did not finish. The message above says why. You can run setup.bat again safely.
pause
exit /b 1
