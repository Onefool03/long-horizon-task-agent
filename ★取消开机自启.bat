@echo off
chcp 65001 >nul
set "DEST=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"

del /q "%DEST%\毕业设计定时任务.vbs" >nul 2>&1
echo 已取消开机自启。当前正在运行的服务不受影响。
echo 如需立即停止服务：运行 01_可运行系统与源码\stop_service.bat
ping -n 4 127.0.0.1 >nul
