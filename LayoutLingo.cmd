@echo off
setlocal
cd /d "%~dp0"
title LayoutLingo - Local Translation
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" goto install
".venv\Scripts\python.exe" -c "from install_models import complete; raise SystemExit(0 if complete() else 1)"
if not errorlevel 1 goto run
:install
call Install.cmd auto
if errorlevel 1 exit /b 1
:run
".venv\Scripts\python.exe" app.py %*
if errorlevel 1 (
  echo Could not start LayoutLingo. Check port 17862 and run Install.cmd to repair the installation.
  pause
)
