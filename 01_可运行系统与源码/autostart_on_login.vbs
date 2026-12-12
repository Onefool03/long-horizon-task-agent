Option Explicit
' 开机自启入口：登录 Windows 后无窗口拉起毕业设计定时任务系统（127.0.0.1:8000）
' 取消自启：运行交付目录的「★取消开机自启.bat」，或直接删除本文件
Dim sh
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = "F:\毕业设计\交付\01_可运行系统与源码"
sh.Run """F:\毕业设计\交付\01_可运行系统与源码\start_silent.bat""", 0, False
