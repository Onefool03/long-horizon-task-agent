"""手动同步运行库到 Access 归档库。

用法：
    python tools/sync_access.py            # 增量同步一次
    python tools/sync_access.py --dry-run  # 只报告将同步多少条（仍以实际表为准）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.access_sync import sync  # noqa: E402
from app.config import CONFIG, resolve_path  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="同步运行库到 Access 归档库")
    parser.add_argument("--db", default="", help="SQLite 运行库路径，默认取配置 db_path")
    parser.add_argument("--accdb", default="", help="Access 文件路径，默认取配置 access_sync_path")
    args = parser.parse_args()

    sqlite_path = args.db or str(resolve_path(CONFIG.get("db_path", "data/app.db")))
    accdb = args.accdb or (CONFIG.get("access_sync_path") or "")

    print("运行库:", sqlite_path)
    print("Access:", accdb)
    if not accdb:
        print("未配置 access_sync_path，请在 config.json 中设置或使用 --accdb")
        return 2

    info = sync(sqlite_path, accdb)
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0 if info.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
