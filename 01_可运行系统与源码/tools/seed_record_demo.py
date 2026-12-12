"""生成「执行记录」页的演示数据：触发四类任务各一次，并写入人工标注。

写入当前配置指向的数据库（默认 data/app.db）。可重复运行；不会覆盖已有标注。
用法：python tools/seed_record_demo.py
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    parser = argparse.ArgumentParser(description="生成执行记录演示数据")
    parser.add_argument("--db", default="", help="数据库路径，默认使用 config.json / GRAD_DB_PATH")
    args = parser.parse_args()
    if args.db:
        os.environ["GRAD_DB_PATH"] = str(Path(args.db).resolve())

    from app.db import get_db  # noqa: E402
    from app.executor import Executor  # noqa: E402
    from app.records import get_recorder  # noqa: E402
    from app.service import manual_run  # noqa: E402

    db = get_db()
    rec = get_recorder(db)
    rec.sync_all()

    notes = {
        "news": ("新闻简报已核对来源链接与发布时间", ["重要", "待复核"]),
        "weather": ("温度与降水数据已与 fixture 核对", ["天气查询"]),
        "english": ("今日单词与测验已生成，等待反馈", ["英语复习"]),
        "homework": ("作业字段存在缺失，需补充教师原消息", ["数据不足", "待复核"]),
    }
    executor = Executor(db)
    created = []
    for task_type, (note, tags) in notes.items():
        task = db.one(
            "SELECT * FROM tasks WHERE type=? AND status='enabled' ORDER BY created_at LIMIT 1",
            (task_type,),
        )
        if not task:
            continue
        ex = manual_run(db, task["id"])
        created.append((ex["id"], task_type, note, tags))

    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        executor.process_queue(limit=20)
        pending = db.one("SELECT COUNT(*) c FROM executions WHERE status IN ('queued','running')")["c"]
        if pending == 0:
            break
        time.sleep(0.02)
    executor.shutdown(wait=True)

    annotated = 0
    for execution_id, task_type, note, tags in created:
        row = rec.get_record(execution_id, by_execution=True)
        if not row:
            continue
        rec.set_annotation(
            row["id"],
            summary=f"【演示标注】{row['auto_summary'][:90]}",
            notes=note,
            tags=tags,
            operator="演示脚本",
        )
        annotated += 1

    stats = rec.stats()
    print(json.dumps({
        "db_path": str(db.path),
        "triggered": len(created),
        "annotated": annotated,
        "stats": stats,
    }, ensure_ascii=False, indent=2))
    db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
