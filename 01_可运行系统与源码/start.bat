@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem 交付包自带便携运行时（完整标准库 + 依赖），换电脑可直接使用，无需联网、无需先装 Python
set "VENV=%~dp0.venv_runtime"
set "PY=%VENV%\python.exe"
if exist "%PY%" goto have_env

rem 兼容早期新建的虚拟环境布局
set "PY=%VENV%\Scripts\python.exe"
if exist "%PY%" goto have_env

echo 首次运行，正在创建运行环境，请稍候...
python -m venv "%VENV%"
if errorlevel 1 (
  echo [错误] 创建环境失败。请先安装 Python 3.10+，安装时勾选 "Add Python to PATH"。
  pause
  exit /b 1
)
set "PY=%VENV%\Scripts\python.exe"
if not exist "%PY%" (
  echo [错误] 运行环境创建失败，请查看上面的报错信息。
  pause
  exit /b 1
)

:have_env

"%PY%" -c "import fastapi, uvicorn, apscheduler" >nul 2>&1
if errorlevel 1 (
  echo 正在安装依赖，请稍候（需要联网，约 1-2 分钟）...
  "%PY%" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo [错误] 依赖安装失败。请确认网络正常后重试。
    pause
    exit /b 1
  )
)

rem pyodbc 用于 Access 归档库自动同步：缺失时自动补装，失败只提示、不影响主功能
"%PY%" -c "import pyodbc" >nul 2>&1
if errorlevel 1 (
  echo 正在安装 Access 同步组件 pyodbc（首次约 20 秒）...
  "%PY%" -m pip install --quiet pyodbc
  "%PY%" -c "import pyodbc" >nul 2>&1
  if errorlevel 1 echo [提示] pyodbc 安装失败，Access 归档同步将自动跳过，其余功能不受影响。
)

echo.
echo ============================================================
echo   服务正在启动，请保持本窗口不要关闭。
echo   浏览器地址：http://127.0.0.1:8000
echo   如果浏览器没有自动弹出，请手动输入上面的地址。
echo   关闭服务：按 Ctrl+C 或直接关闭本窗口。
echo ============================================================
echo.

powershell -NoProfile -Command "Start-Sleep -Seconds 5; Start-Process 'http://127.0.0.1:8000'" >nul 2>&1

"%PY%" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
pause