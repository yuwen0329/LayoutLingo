@echo off
setlocal
cd /d "%~dp0"
title LayoutLingo - Install
set PYTHONUTF8=1
echo LayoutLingo - First setup requires internet and Python 3.13 x64.
echo Downloading local translation packs and dependencies. No API key required.
if exist ".venv\Scripts\python.exe" goto packages
py -3.13 -m venv .venv
if errorlevel 1 python -m venv .venv
if not exist ".venv\Scripts\python.exe" goto failed
:packages
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto failed
".venv\Scripts\python.exe" install_models.py
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -c "import app, win32com.client, install_models; assert install_models.complete()"
if errorlevel 1 goto failed
echo Setup complete. Run LayoutLingo.cmd to translate.
if /i not "%~1"=="auto" pause
exit /b 0
:failed
echo Setup failed. Check Python 3.13 x64, the internet connection and free space, then retry.
pause
exit /b 1
