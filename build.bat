@echo off
REM Builds dist\HarkBrowserManager.exe (one file, no console)
REM v1.0.28: first installs every missing package from requirements.txt (same Python that builds), so the EXE
REM never ships without one (v1.0.27's QR failed when qrcode was not installed); boot splash while the EXE unpacks.
REM HBM_NOPAUSE=1: no pause on failure (tests).
setlocal
cd /d %~dp0
set "PAUSE=pause"
if defined HBM_NOPAUSE set "PAUSE=type nul"
set "PY="
for /f "delims=" %%p in ('where python 2^>nul') do if not defined PY set "PY=%%p"
if not defined PY (
  echo BUILD FAILED: Python not found. Install Python 3.12 from python.org ^(tick "Add to PATH"^).
  %PAUSE%
  exit /b 1
)
echo Python: %PY%
echo Checking packages from requirements.txt...
"%PY%" -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo.
  echo BUILD FAILED: pip could not install the packages in requirements.txt.
  echo Check the internet connection, then run build.bat again. Nothing was built.
  %PAUSE%
  exit /b 2
)
"%PY%" -m PyInstaller --version >nul 2>nul
if errorlevel 1 (
  echo Installing PyInstaller...
  "%PY%" -m pip install -q --disable-pip-version-check pyinstaller
  if errorlevel 1 (
    echo.
    echo BUILD FAILED: pip could not install PyInstaller. Check the internet connection, then run build.bat again.
    %PAUSE%
    exit /b 3
  )
)
REM boot splash (same card as the app's splash), shown while the one-file EXE unpacks; needs tkinter
set "SPLASH="
if not exist build mkdir build
"%PY%" -c "import tkinter" >nul 2>nul && "%PY%" -m hark_manager.ui.splash --render build\boot_splash.png >nul 2>nul && if exist build\boot_splash.png set "SPLASH=--splash build\boot_splash.png"
if not defined SPLASH echo Note: no boot splash ^(tkinter missing^); the app's own splash still shows.
"%PY%" -m PyInstaller --noconfirm --clean --onefile --windowed --name HarkBrowserManager --icon "hark_manager\ui\assets\app.ico" %SPLASH% ^
  --add-data "extension;extension" ^
  --add-data "hark_manager\ui\assets;hark_manager\ui\assets" ^
  --add-data "hark_manager\phone_web;hark_manager\phone_web" ^
  --add-data "hark_manager\vendor\LICENSE-qrcodegen.txt;hark_manager\vendor" ^
  --hidden-import keyring.backends.Windows --hidden-import win32timezone ^
  --hidden-import hark_manager.vendor.qrcodegen ^
  --hidden-import qrcode --hidden-import qrcode.constants --hidden-import win32job --hidden-import win32crypt ^
  run.py
if errorlevel 1 (
  echo.
  echo BUILD FAILED: PyInstaller stopped with an error ^(see above^).
  %PAUSE%
  exit /b 4
)
echo.
echo BUILD OK: %cd%\dist\HarkBrowserManager.exe
endlocal
exit /b 0
