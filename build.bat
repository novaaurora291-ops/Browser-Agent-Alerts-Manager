@echo off
REM Builds dist\HarkBrowserManager.exe (one file, no console)
cd /d %~dp0
python -m PyInstaller --noconfirm --clean --onefile --windowed --name HarkBrowserManager --icon "hark_manager\ui\assets\app.ico" ^
  --add-data "extension;extension" ^
  --add-data "hark_manager\ui\assets;hark_manager\ui\assets" ^
  --add-data "hark_manager\phone_web;hark_manager\phone_web" ^
  --hidden-import keyring.backends.Windows --hidden-import win32timezone ^
  --hidden-import qrcode --hidden-import qrcode.constants --hidden-import win32job --hidden-import win32crypt ^
  run.py
