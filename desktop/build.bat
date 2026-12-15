@echo off
rem Builds dist\Pluck.exe on your own laptop.
cd /d "%~dp0"
python -m pip install --user -r requirements.txt pyinstaller
python make_icon.py
python -m PyInstaller --noconfirm --onefile --noconsole --name Pluck --icon pluck.ico ^
  --add-data "targets.json;." --add-data "..\public\index.html;public" pluck.py
echo.
echo Done: %~dp0dist\Pluck.exe
pause
