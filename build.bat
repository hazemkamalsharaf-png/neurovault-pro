@echo off
setlocal
cd /d "%~dp0"

echo === Installing PyInstaller ===
python -m pip install --upgrade pyinstaller
if errorlevel 1 goto :fail

echo.
echo === Building dist\NeuroVault.exe ===
python -m PyInstaller --noconfirm --clean --windowed --onefile ^
  --name "NeuroVault" ^
  --icon "assets\icon.ico" ^
  --add-data "assets;assets" ^
  "main.py"
if errorlevel 1 goto :fail

echo.
echo Build finished: dist\NeuroVault.exe
echo User data will live in %%LOCALAPPDATA%%\NeuroVault
pause
exit /b 0

:fail
echo.
echo Build failed. See the messages above.
pause
exit /b 1
