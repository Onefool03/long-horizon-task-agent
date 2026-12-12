@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem ================= 静默启动（无窗口，供开机自启使用） =================
rem 由 tools\service_guard.py 负责守护：已在运行则跳过、异常退出自动重启
rem 日志：data\service.log      手动停止：同目录 stop_service.bat

set "PY=%~dp0.venv_runtime\pythonw.exe"
if not exist "%PY%" set "PY=%~dp0.venv_runtime\Scripts\pythonw.exe"
if not exist "%PY%" set "PY=%~dp0.venv_runtime\python.exe"
if not exist "%PY%" set "PY=%~dp0.venv_runtime\Scripts\python.exe"
if not exist "%PY%" exit /b 1

start "" "%PY%" "%~dp0tools\service_guard.py"
exit /b 0