@echo off
setlocal
chcp 65001 >nul
title LPO - 本地图片整理
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PYTHONPATH=%CD%\src"
set "HF_HUB_OFFLINE=1"
set "HF_HUB_DISABLE_TELEMETRY=1"
if not exist ".venv\Scripts\python.exe" (
 echo 请先双击 install.bat 安装本地环境。
 pause
 exit /b 1
)
".venv\Scripts\python.exe" -m organizer.launcher
if errorlevel 1 pause
endlocal
