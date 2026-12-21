@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PYTHONPATH="
set "PY=.venv\Scripts\python.exe"
if exist ".shiguang-1.0.0" set "PY=runtime\python.exe"
if not exist "%PY%" (
 echo 请先运行 install.bat
 pause
 exit /b 1
)
echo LPO - 安装可选 Qwen3-VL 4B 模型和量化依赖。约需额外 9 GB 磁盘空间。
choice /C YN /M "联网下载并校验？ Y 继续，N 退出"
if errorlevel 2 exit /b 0
if not errorlevel 1 exit /b 1
"%PY%" -I -X utf8 setup_local.py --qwen4
set "result=%errorlevel%"
pause
exit /b %result%
