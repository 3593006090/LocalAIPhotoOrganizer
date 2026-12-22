@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PYTHONPATH="
echo LPO - 安装或检查本地环境
echo 将在本目录创建或更新 .venv，检查 weights 并联网补齐缺少的依赖和模型。
echo 不扫描照片，不建立图库。首次安装需 Python 3.14 64 位，建议预留 15 GB，含可选 4B 时建议预留 25 GB。
choice /C YN /M "继续安装？ Y 继续，N 退出"
if errorlevel 2 exit /b 0
if errorlevel 1 goto install
exit /b 1
:install
if exist ".venv\Scripts\python.exe" goto existing
py -3.14 setup_local.py --install
goto done
:existing
".venv\Scripts\python.exe" setup_local.py --install
:done
set "result=%errorlevel%"
if not "%result%"=="0" echo 安装未完成。请检查上方提示和 docs 中的中文使用手册。
pause
exit /b %result%

