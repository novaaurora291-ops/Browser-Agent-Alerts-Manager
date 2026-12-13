@echo off
rem Hark Browser Manager - double-click to run from source (no EXE needed)
cd /d "%~dp0"

set "PY="
for /f "delims=" %%p in ('where python 2^>nul') do if not defined PY set "PY=%%p"
if not defined PY (
  echo Python nahi mila. python.org se Python 3.12 install karein ^(Add to PATH tick karein^).
  pause
  exit /b 1
)

rem v1.0.28: any package from requirements.txt missing for THIS Python is installed first (the same Python runs the app)
"%PY%" -m hark_manager.req_check requirements.txt >nul 2>nul
if errorlevel 1 (
  echo Installing missing Python packages from requirements.txt...
  "%PY%" -m pip install --disable-pip-version-check -r requirements.txt
  if errorlevel 1 (
    echo pip could not install the packages - check the internet, then run this again.
    pause
    exit /b 1
  )
)

rem start without a console window: pythonw.exe next to that same python.exe
set "PYW=%PY:python.exe=pythonw.exe%"
if exist "%PYW%" (
  start "" "%PYW%" "%~dp0run.py"
  exit /b 0
)
start "" "%PY%" "%~dp0run.py"
