# -*- coding: utf-8 -*-
"""清空运行库并重建演示任务。

用途：把 data/app.db 里的任务、执行实例、对话、消息、结果、学习记录、执行记录等
全部旧数据清掉，恢复成只有 4 个演示任务的全新状态。

注意：该操作不可撤销；如需保留旧数据请先备份 data/app.db。

用法：python tools/reset_data.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "app.db"
os.environ.setdefault("GRAD_DB_PATH", str(DB_PATH))
sys.path.insert(0, str(ROOT))

from app.db import get_db  # noqa: E402
from app.service import list_tasks  # noqa: E402
from tools.demo_tasks import create_demo_tasks  # noqa: E402


def main() -> None:
    removed = []
    for suffix in ("", "-wal", "-shm"):
        path = Path(str(DB_PATH) + suffix)
        if path.exists():
            path.unlink()
            removed.append(path.name)
    print("已删除旧库文件：" + ("、".join(removed) if removed else "无"))

    db = get_db()  # 重新建表
    created = create_demo_tasks(db)

    tasks = list_tasks(db)
    print(f"重建完成：当前任务 {len(tasks)} 个，本次新建 {len(created)} 个。")
    for task in tasks:
        print(f" - {task['name']}（{task['type']}，每天 {task['time_of_day']}）")


if __name__ == "__main__":
    main()
