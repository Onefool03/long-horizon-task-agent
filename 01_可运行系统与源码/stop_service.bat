@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo 正在停止服务...
echo stop > "%~dp0data\.service_stop"

rem 结束守护进程（若在运行）
set "GPID="
if exist "%~dp0data\.guard.pid" set /p GPID=<"%~dp0data\.guard.pid"
if defined GPID taskkill /f /pid %GPID% >nul 2>&1
del /q "%~dp0data\.guard.pid" >nul 2>&1

rem 结束仍在监听 8000 端口的服务进程
for /f "tokens=5" %%p in ('netstat -ano ^| findstr "127.0.0.1:8000" ^| findstr "LISTENING"') do taskkill /f /pid %%p >nul 2>&1

del /q "%~dp0data\.service_stop" >nul 2>&1
echo 服务已停止，守护进程不会再自动拉起。
ping -n 3 127.0.0.1 >nul 2>&1
