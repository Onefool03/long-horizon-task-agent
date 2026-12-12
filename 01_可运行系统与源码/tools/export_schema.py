"""导出数据库建表 SQL 到 02_数据库与配置/schema.sql。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import SCHEMA_SQL  # noqa: E402

NOTE = """
-- ============================================================
-- 可选全文索引见同目录 fts_optional.sql。
-- 运行时由 app/db.py::Database._init_fts 条件创建：优先 trigram 分词，
-- 不支持 FTS5 / trigram 时自动跳过，关键词检索仍由 search_text LIKE 兜底。
-- 本文件不含 FTS 语句，可直接用任意 SQLite 工具执行。
-- ============================================================
"""

FTS_OPTIONAL = """-- 可选：执行记录全文索引（需要 SQLite 编译时启用 FTS5）
-- 由 app/db.py::Database._init_fts 在应用启动时自动尝试创建，一般无需手工执行。
-- 若 trigram 分词不可用，运行时会自动回退到默认 unicode61 分词或完全禁用；
-- 无论是否创建成功，/api/records 的关键词检索都由 search_text LIKE 保证可用。

CREATE VIRTUAL TABLE IF NOT EXISTS execution_record_fts USING fts5(
    record_id UNINDEXED,
    content,
    tokenize='trigram'
);

-- 若 trigram 不可用，改用：
-- CREATE VIRTUAL TABLE IF NOT EXISTS execution_record_fts USING fts5(record_id UNINDEXED, content);
"""

out = ROOT.parent / "02_数据库与配置" / "schema.sql"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(SCHEMA_SQL.strip() + "\n" + NOTE, encoding="utf-8")
fts_out = out.parent / "fts_optional.sql"
fts_out.write_text(FTS_OPTIONAL, encoding="utf-8")
print(out)
print(fts_out)
