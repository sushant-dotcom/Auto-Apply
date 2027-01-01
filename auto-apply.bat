@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Please run setup.bat first.
    pause
    exit /b 1
)
if not "%~1"=="" (
    ".venv\Scripts\python.exe" -m autoapply %*
    exit /b
)

:menu
echo.
echo   1  Run now
echo   2  Log in to Naukri
echo   3  Send a sample email to myself
echo   4  Go LIVE - really apply and send emails
echo   5  Back to practice mode
echo   6  Change Gmail app password
echo   0  Close
echo.
set "choice="
set /p "choice=Type a number and press Enter: "
set "cmd="
if "%choice%"=="0" exit /b 0
if "%choice%"=="1" set "cmd=run"
if "%choice%"=="2" set "cmd=login"
if "%choice%"=="3" set "cmd=test-email"
if "%choice%"=="4" set "cmd=live"
if "%choice%"=="5" set "cmd=practice"
if "%choice%"=="6" set "cmd=password"
if defined cmd ".venv\Scripts\python.exe" -m autoapply %cmd%
goto :menu
