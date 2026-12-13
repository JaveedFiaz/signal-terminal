@echo off
title Signal Terminal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo.
  echo  Python is not installed. Opening the download page...
  echo  Install it and TICK "Add python.exe to PATH" on the first screen.
  echo  Then double-click START-TERMINAL again.
  start https://www.python.org/downloads/
  pause
  exit /b
)

if not exist venv\Scripts\python.exe (
  echo  First-time setup, please wait 1-2 minutes...
  python -m venv venv
  venv\Scripts\python -m pip install -q --upgrade pip
  venv\Scripts\python -m pip install -q -r requirements.txt
)

if not exist settings.env (
  echo.
  echo  ===== One-time settings - saved only on this PC =====
  echo  Use letters and numbers only in your password.
  set /p P=  Choose a terminal password:
  set /p K=  Binance API key:
  set /p S=  Binance secret key:
  set /p G=  Gemini API key ^(press Enter to skip^):
  call :save
)

for /f "usebackq tokens=1,* delims==" %%a in ("settings.env") do set "%%a=%%b"

for /f %%i in ('powershell -NoProfile -Command "(Invoke-RestMethod https://api.ipify.org)"') do set MYIP=%%i
echo.
echo  ==================================================
echo   Terminal:  http://localhost:8080   (opening now)
echo   Your IP for the Binance API lock:  %MYIP%
echo   KEEP THIS WINDOW OPEN - closing it stops the bot.
echo  ==================================================
echo.
start "" http://localhost:8080
venv\Scripts\python app.py
pause
exit /b

:save
(
  echo APP_PASSWORD=%P%
  echo BINANCE_API_KEY=%K%
  echo BINANCE_API_SECRET=%S%
  echo GEMINI_API_KEY=%G%
  echo DRY_RUN=true
  echo PORT=8080
) > settings.env
exit /b
