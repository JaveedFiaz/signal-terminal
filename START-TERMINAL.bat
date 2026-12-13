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

if not exist venv\Scripts\python.exe python -m venv venv
if not exist venv\Lib\site-packages\flask (
  echo  First-time setup, please wait 2-3 minutes...
  set AIOHTTP_NO_EXTENSIONS=1
  set MULTIDICT_NO_EXTENSIONS=1
  set YARL_NO_EXTENSIONS=1
  set FROZENLIST_NO_EXTENSIONS=1
  set PROPCACHE_NO_EXTENSIONS=1
  venv\Scripts\python -m pip install --prefer-binary -r requirements.txt > install-log.txt 2>&1
)
if not exist venv\Lib\site-packages\flask (
  echo  Setup failed. Details are in install-log.txt
  pause
  exit /b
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
