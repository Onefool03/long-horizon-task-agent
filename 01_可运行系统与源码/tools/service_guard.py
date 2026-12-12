"""静默启动器：无窗口常驻运行定时任务服务，专供「开机自启 / 免手动启动」使用。

设计要点
- 单进程内直接跑 uvicorn，不派生任何子进程，避免 Windows 下嵌套启动的权限问题
- 大模型/调度逻辑仍在 app.main:app 内，本文件只负责启动、日志与重试
- 已在运行（端口已被监听）则直接退出，不重复启动
- 启动失败（如端口占用、数据库被锁）按 10/20/30 秒退避重试，最多 5 次
- 日志统一写 data/service.log，超过 5MB 自动清空

用法：pythonw tools/service_guard.py
"""
from __future__ import annotations

import datetime
import os
import socket
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

LOG_PATH = os.path.join(BASE, "data", "service.log")
PID_PATH = os.path.join(BASE, "data", ".guard.pid")
HOST = "127.0.0.1"
PORT = 8000
MAX_LOG_BYTES = 5 * 1024 * 1024


def log(message: str) -> None:
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (stamp, message))
    except Exception:
        pass


def rotate_log() -> None:
    try:
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > MAX_LOG_BYTES:
            os.replace(LOG_PATH, LOG_PATH + ".old")
    except Exception:
        pass


def port_in_use() -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.8)
        return s.connect_ex((HOST, PORT)) == 0


def redirect_std_streams() -> None:
    """pythonw 下没有控制台，把 stdout/stderr 接到日志文件，保留 uvicorn 运行日志。"""
    try:
        stream = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
    except Exception:
        return
    sys.stdout = stream
    sys.stderr = stream


def main() -> int:
    rotate_log()
    if port_in_use():
        log("服务已在运行（%s:%d），无需重复启动" % (HOST, PORT))
        return 0

    redirect_std_streams()
    try:
        with open(PID_PATH, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass

    os.chdir(BASE)
    import uvicorn

    from app.main import app

    log("静默启动服务 %s:%d（pid=%d）" % (HOST, PORT, os.getpid()))
    attempts = 0
    while True:
        try:
            uvicorn.run(app, host=HOST, port=PORT, log_level="info")
            log("服务正常退出")
            return 0
        except BaseException as exc:  # 含 SystemExit（端口占用等）
            attempts += 1
            log("启动异常（第 %d 次）：%s: %s" % (attempts, type(exc).__name__, exc))
            if attempts >= 5:
                log("连续失败 5 次，停止重试；请检查端口占用或数据库锁定")
                return 1
            import time

            delay = min(30, 10 * attempts)
            log("%d 秒后重试" % delay)
            time.sleep(delay)


if __name__ == "__main__":
    sys.exit(main())
