"""向主数据库 data/app.db 写入 11 个演示任务，用于界面演示。重复执行不会重复建任务。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("GRAD_DB_PATH", str(ROOT / "data" / "app.db"))
sys.path.insert(0, str(ROOT))

from app.db import get_db  # noqa: E402
from app.service import list_tasks  # noqa: E402
from tools.demo_tasks import create_demo_tasks  # noqa: E402

db = get_db()
existing = {t["name"] for t in list_tasks(db)}
created = create_demo_tasks(db)
added = [t["name"] for t in created.values() if t["name"] not in existing]
print(f"演示任务已就绪，共 {len(list_tasks(db))} 个；本次新增 {len(added)} 个。")
for name in added:
    print(" -", name)
