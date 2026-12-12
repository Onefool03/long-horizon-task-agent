@echo off
chcp 65001 >nul
setlocal

rem 交付包根目录启动入口，直接转发到 01_可运行系统与源码\start.bat
set "TARGET=%~dp001_可运行系统与源码\start.bat"

if not exist "%TARGET%" (
  echo [错误] 未找到启动脚本：
  echo         %TARGET%
  echo 请确认「交付」文件夹被整体复制，目录结构完整。
  pause
  exit /b 1
)

call "%TARGET%"
exit /b %errorlevel%
