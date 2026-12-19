@echo off
REM Builds the Windows .exe files and puts them right here, next to fandom_to_text.py.
REM Needs Python installed. Run this by double-clicking it.
cd /d "%~dp0"

echo Installing build tools...
python -m pip install -r requirements-build.txt
if errorlevel 1 goto :fail

REM Make sure an OLD setuptools is active (newer ones break PyInstaller: "No module named pkg_resources")
python -m pip install "setuptools<81"
if errorlevel 1 goto :fail

python -m PyInstaller --noconsole --onefile --name WikiToText     --distpath . --workpath build --specpath build --hidden-import wiki_to_text.gui --hidden-import wiki_to_text.cli fandom_to_text.py
if errorlevel 1 goto :fail
python -m PyInstaller --console   --onefile --name WikiToText-cli --distpath . --workpath build --specpath build --hidden-import wiki_to_text.gui --hidden-import wiki_to_text.cli fandom_to_text.py
if errorlevel 1 goto :fail

if not exist WikiToText.exe goto :fail
if not exist WikiToText-cli.exe goto :fail

rmdir /s /q build
echo.
echo SUCCESS. The programs are now in this folder:
echo   WikiToText.exe      (the window)
echo   WikiToText-cli.exe  (command line)
pause
exit /b 0

:fail
echo.
echo BUILD FAILED. Scroll up to read the first error message.
pause
exit /b 1
