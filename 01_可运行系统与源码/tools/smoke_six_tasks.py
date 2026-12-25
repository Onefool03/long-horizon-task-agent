"""手动触发 6 个新任务并同步执行，验证适配器能否正常跑通。

不依赖运行中的服务，直接在当前进程内完成 manual_run → process_queue → 等待线程池。
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("GRAD_DB_PATH", str(ROOT / "data" / "app.db"))
sys.path.insert(0, str(ROOT))

from app.db import get_db  # noqa: E402
from app.service import list_tasks, manual_run  # noqa: E402
from app.executor import Executor  # noqa: E402

db = get_db()
names = ["课程群作业检查", "每周新闻简报", "月度天气回顾", "历史上的今天·周末版", "英语单词周测", "答辩日单次天气提醒"]
tasks = {t["name"]: t for t in list_tasks(db)}

ex = Executor(db)
triggered = {}
for n in names:
    t = tasks[n]
    rec = manual_run(db, t["id"])
    triggered[n] = rec["id"]
    print(f"[触发] {n} -> exec {rec['id']}")

ex.process_queue(limit=50)
# 等待线程池完成（最多 30 秒）
deadline = time.time() + 30
while time.time() < deadline:
    pending = db.one("SELECT COUNT(*) c FROM executions WHERE status IN ('queued','running')")["c"]
    if pending == 0:
        break
    time.sleep(0.2)
ex.shutdown(wait=True)

print("\n=== 执行结果 ===")
for n in names:
    exid = triggered[n]
    row = db.one("SELECT status,error,duration_ms FROM executions WHERE id=?", (exid,))
    err = (row["error"] or "") if row else ""
    print(f"{n:20s} -> {row['status'] if row else 'MISSING'}  {err[:80] if err else ''}")
