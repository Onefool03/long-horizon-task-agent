"""真实墙钟连续运行脚本：启动服务、记录心跳、结束时生成 24 小时实测报告。"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT.parent / "04_测试与验收"
TZ = ZoneInfo("Asia/Shanghai")

parser = argparse.ArgumentParser()
parser.add_argument("--hours", type=float, default=24.0)
parser.add_argument("--port", type=int, default=8012)
parser.add_argument("--heartbeat-seconds", type=int, default=60)
args = parser.parse_args()

db_path = ROOT / "data" / "real_24h.db"
hb_path = ROOT / "data" / "real_24h_heartbeat.jsonl"
svc_log = ROOT / "data" / "real_24h_service.log"
report_path = OUT / "real_24h_report.json"
OUT.mkdir(parents=True, exist_ok=True)

env = os.environ.copy()
env["GRAD_DB_PATH"] = str(db_path)
env["GRAD_HEARTBEAT_INTERVAL"] = str(args.heartbeat_seconds)
env["PYTHONPATH"] = str(ROOT)

cmd = [
    sys.executable, "-m", "uvicorn", "app.main:app",
    "--host", "127.0.0.1", "--port", str(args.port),
]

start_wall = time.time()
start_dt = datetime.now(TZ)
hb_path.write_text("", encoding="utf-8")
log_f = svc_log.open("a", encoding="utf-8")
proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env, stdout=log_f, stderr=subprocess.STDOUT)

ready_url = f"http://127.0.0.1:{args.port}/api/health"
ready = False
while time.time() - start_wall < 30:
    try:
        urllib.request.urlopen(ready_url, timeout=1).read()
        ready = True
        break
    except Exception:
        time.sleep(0.2)
startup_latency_seconds = round(time.time() - start_wall, 2)

print(f"服务已启动：http://127.0.0.1:{args.port}；目标连续运行 {args.hours} 小时", flush=True)
print(f"健康检查就绪耗时：{startup_latency_seconds}s；心跳文件：{hb_path}", flush=True)

try:
    seq = 0
    while time.time() - start_wall < args.hours * 3600:
        time.sleep(args.heartbeat_seconds)
        seq += 1
        elapsed = time.time() - start_wall
        rec = {
            "mode": "REAL_WALL_CLOCK",
            "sequence": seq,
            "timestamp": datetime.now(TZ).isoformat(timespec="seconds"),
            "elapsed_seconds": round(elapsed, 1),
            "service_alive": proc.poll() is None,
        }
        with hb_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        if seq % 60 == 0:
            print(f"已运行 {elapsed / 3600:.2f} 小时，心跳 {seq} 条", flush=True)
finally:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    log_f.close()

end_wall = time.time()
elapsed_seconds = round(end_wall - start_wall, 1)

# 从真实数据库汇总
conn = sqlite3.connect(str(db_path))
conn.row_factory = sqlite3.Row


def scalar(sql: str):
    return conn.execute(sql).fetchone()[0]


total = scalar("SELECT COUNT(*) FROM executions")
success = scalar("SELECT COUNT(*) FROM executions WHERE status='success'")
failed = scalar("SELECT COUNT(*) FROM executions WHERE status='failed'")
archived = scalar(
    """SELECT COUNT(*) FROM executions e WHERE e.status='success'
       AND EXISTS(SELECT 1 FROM results r WHERE r.execution_id=e.id)
       AND EXISTS(SELECT 1 FROM messages m WHERE m.execution_id=e.id)
       AND EXISTS(SELECT 1 FROM sources s WHERE s.execution_id=e.id)"""
)
heartbeats = sum(1 for _ in hb_path.open(encoding="utf-8") if _.strip())
report = {
    "mode": "REAL_WALL_CLOCK",
    "started_at": start_dt.isoformat(timespec="seconds"),
    "finished_at": datetime.now(TZ).isoformat(timespec="seconds"),
    "target_hours": args.hours,
    "actual_elapsed_seconds": elapsed_seconds,
    "actual_elapsed_hours": round(elapsed_seconds / 3600, 3),
    "completed_24h": elapsed_seconds >= 24 * 3600 - 60,
    "service_exit_code": proc.returncode,
    "service_exit_code_note": "Windows 下 terminate() 通常返回 1，不代表服务异常",
    "startup_latency_seconds": startup_latency_seconds,
    "health_ready": ready,
    "heartbeat_file": str(hb_path.relative_to(ROOT)).replace("\\", "/"),
    "heartbeat_count": heartbeats,
    "service_log": str(svc_log.relative_to(ROOT)).replace("\\", "/"),
    "total_executions": total,
    "success_executions": success,
    "failed_executions": failed,
    "success_rate": round(success / total, 4) if total else 0,
    "archive_completeness": round(archived / success, 4) if success else 0,
    "note": "本文件仅在真实连续运行脚本执行结束后生成；验收脚本真实墙钟心跳见 04_测试与验收/real_run_heartbeat.jsonl。",
}
report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
conn.close()
print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
