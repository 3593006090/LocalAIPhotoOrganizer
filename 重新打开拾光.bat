@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
set "PYTHONPATH=%CD%\src"
set "PYTHONUTF8=1"
".venv\Scripts\python.exe" -m organizer.web.reopen
if errorlevel 1 pause
