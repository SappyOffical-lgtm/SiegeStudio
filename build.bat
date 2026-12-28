@echo off
setlocal

cd /d "%~dp0"

python -m pip install -r requirements.txt
if errorlevel 1 (
    echo Failed to install requirements.
    exit /b 1
)

python -m PyInstaller --noconfirm --noconsole --name SiegeStudio ^
    --icon SiegeStudio.ico ^
    --contents-directory . ^
    --add-data "SeigeClipper.py;." ^
    --add-data "SeigeEditor.py;." ^
    --add-data "GUI_background.jpg;." ^
    --collect-all customtkinter ^
    --collect-all tkinterdnd2 ^
    SeigeStudio.py

if errorlevel 1 (
    echo Build failed.
    exit /b 1
)

echo Build complete: dist\SiegeStudio\SiegeStudio.exe
