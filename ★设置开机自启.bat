@echo off
chcp 65001 >nul
set "DEST=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"

copy /y "%~dp001_可运行系统与源码\autostart_on_login.vbs" "%DEST%\毕业设计定时任务.vbs" >nul
if errorlevel 1 (
  echo [错误] 设置失败，请以当前用户身份重新运行本文件。
) else (
  echo 已设置开机自启：登录 Windows 后自动在后台启动服务，浏览器打开 http://127.0.0.1:8000 即可。
  echo 日志位置：01_可运行系统与源码\data\service.log
)
ping -n 4 127.0.0.1 >nul
