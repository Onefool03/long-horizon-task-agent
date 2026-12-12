"""历史执行记录回填工具：从既有 executions / results / messages / error_logs
重建 execution_records，不覆盖已有的人工总结、备注与标签。

用法：
    python tools/backfill_records.py                 # 使用配置中的数据库
    python tools/backfill_records.py --db data/acceptance.db
    python tools/backfill_records.py --db data/acceptance.db --json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    parser = argparse.ArgumentParser(description="回填执行记录数据库")
    parser.add_argument("--db", default="", help="数据库路径，默认使用 config.json / GRAD_DB_PATH")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    args = parser.parse_args()
    if args.db:
        os.environ["GRAD_DB_PATH"] = str(Path(args.db).resolve())

    from app.db import get_db  # noqa: E402
    from app.records import get_recorder  # noqa: E402

    db = get_db()
    rec = get_recorder(db)
    synced = rec.sync_all()
    result = {"synced": synced, "db_path": str(db.path), "stats": rec.stats()}
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        s = result["stats"]
        print(f"数据库：{result['db_path']}")
        print(f"回填记录：{synced} 条；覆盖率 {s['coverage'] * 100:.1f}%")
        print(f"输入快照 {s['input_captured']} 条 / 输出 {s['output_captured']} 条 / "
              f"失败记录错误采集率 {(s['error_capture_rate'] or 0) * 100:.1f}%")
        print(f"全文索引：{'启用' if s['fts_enabled'] else '不可用（LIKE 兜底）'}")
    db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
