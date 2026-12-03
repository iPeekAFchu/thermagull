@echo off
REM ============================================================================
REM build_exe.bat - build Thermagull-win.exe on Windows with PyInstaller.
REM
REM One-time setup (needs internet):
REM     pip install pyinstaller pillow customtkinter
REM
REM Then, from this windows\ folder:
REM     build_exe.bat
REM
REM The finished app is dist\Thermagull-win.exe (one file, no install).
REM ============================================================================

where pyinstaller >nul 2>nul
if errorlevel 1 (
    echo PyInstaller is missing. Run:  pip install pyinstaller pillow customtkinter
    exit /b 1
)

pyinstaller --clean --onefile --windowed --name Thermagull-win ^
    --add-data "..\gui;gui" ^
    --add-data "..\tools;tools" ^
    --add-data "..\packaging;packaging" ^
    --collect-all customtkinter ^
    thermagull_win.py

echo.
echo Done: dist\Thermagull-win.exe
