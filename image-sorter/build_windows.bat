@echo off
REM Builds ImageSorter.exe. Run this on a Windows PC that has Python installed
REM (python.org installer, with "Add python.exe to PATH" ticked).
REM If sheet_url.txt (the Acrelec sheet link, never committed) is in this folder,
REM it's built into the .exe so the program needs no files beside it.
cd /d "%~dp0"
set EXTRA=
if exist sheet_url.txt set EXTRA=--add-data "sheet_url.txt;."
python -m pip install --upgrade pyinstaller -r requirements.txt || goto :error
python -m PyInstaller --noconfirm --onefile --windowed --collect-submodules winrt %EXTRA% --icon icon.ico --name ImageSorter image_sorter_app.py || goto :error
set LCEXTRA=%EXTRA%
if exist sharepoint_url.txt set LCEXTRA=%LCEXTRA% --add-data "sharepoint_url.txt;."
python -m PyInstaller --noconfirm --onefile --windowed %LCEXTRA% --add-data "license_icon.ico;." --icon license_icon.ico --name "License Checker" license_checker_app.py || goto :error
python -m PyInstaller --noconfirm --onefile --windowed --collect-submodules winrt %LCEXTRA% --add-data "mcd_project.ico;." --add-data "license_icon.ico;." --icon mcd_project.ico --name "MCD Project" mcd_project_app.py || goto :error
echo.
echo Done! Your programs are in %~dp0dist  (MCD Project.exe has all three tabs)
pause
exit /b 0

:error
echo.
echo Build failed. Make sure Python is installed and on your PATH.
pause
exit /b 1
