@echo off
chcp 65001 >nul
cd /d "%~dp0"
python -c "import sys" >nul 2>nul
if errorlevel 1 (
  echo python が見つかりません。Python を入れ直し、入れる画面で「Add python.exe to PATH」にチェックを入れてください。
  echo.
  pause
  exit /b 2
)
python -X utf8 engines\uninstall.py --ask
echo.
pause
