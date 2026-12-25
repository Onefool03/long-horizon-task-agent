# -*- coding: utf-8 -*-
"""按任务拆分 Access 归档库：每个任务一个独立的 .accdb 文件。

设计：
- 复用运行库（SQLite）作为唯一数据源，按 task_id 过滤出该任务相关的全部数据。
- 用「复制 Office 的 UTILITY.ACCDA 空白模板 → pyodbc 建表」的方式新建 Access 库，
  全程不依赖 win32com / DAO，仅用 pyodbc（已确认本机可用）。
- 每个任务库只包含：该任务自身的执行实例、对话消息、处理结果、信息来源、
  学习记录、错误日志、执行归档，以及对应的业务投影表（天气/新闻/历史/复习计划）。
- 任务表仅写入该任务自己一行；对话表仅写入该任务绑定（或执行用到）的对话。
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

import pyodbc

from .config import resolve_path

DRIVER = "{Microsoft Access Driver (*.mdb, *.accdb)}"
TEMPLATE = r"C:/Program Files/Microsoft Office/root/Office16/ACCWIZ/UTILITY.ACCDA"

# 表 -> 字段定义 [(字段名, 类型)]，类型 I=整数 T:n=短文本 M=备注(长文本)
SCHEMA: Dict[str, List[tuple]] = {
    "任务": [
        ("id", "T:64"), ("name", "T:120"), ("type", "T:20"), ("instruction", "M"),
        ("source_config", "M"), ("time_of_day", "T:10"), ("repeat_type", "T:20"),
        ("weekdays", "T:30"), ("month_day", "I"), ("start_date", "T:20"), ("end_date", "T:20"),
        ("timezone", "T:40"), ("conversation_mode", "T:20"), ("conversation_id", "T:64"),
        ("delivery", "T:30"), ("timeout_seconds", "I"), ("max_retries", "I"),
        ("misfire_policy", "T:20"), ("status", "T:20"), ("next_run_at", "T:40"),
        ("last_status", "T:20"), ("last_run_at", "T:40"), ("created_at", "T:40"), ("updated_at", "T:40"),
    ],
    "对话": [
        ("id", "T:64"), ("title", "T:200"), ("mode", "T:20"), ("summary", "M"), ("created_at", "T:40"),
    ],
    "执行实例": [
        ("id", "T:64"), ("task_id", "T:64"), ("scheduled_at", "T:40"), ("status", "T:20"),
        ("attempt", "I"), ("conversation_id", "T:64"), ("started_at", "T:40"), ("finished_at", "T:40"),
        ("duration_ms", "I"), ("error", "M"), ("result_json", "M"), ("message_json", "M"),
        ("sources_json", "M"), ("metadata_json", "M"), ("created_at", "T:40"), ("updated_at", "T:40"),
    ],
    "对话消息": [
        ("id", "T:64"), ("conversation_id", "T:64"), ("execution_id", "T:64"), ("task_id", "T:64"),
        ("role", "T:20"), ("content", "M"), ("metadata_json", "M"), ("created_at", "T:40"),
    ],
    "处理结果": [
        ("id", "T:64"), ("execution_id", "T:64"), ("task_id", "T:64"), ("result_type", "T:30"),
        ("记录条数", "I"), ("payload_json", "M"), ("created_at", "T:40"),
    ],
    "信息来源": [
        ("id", "T:64"), ("execution_id", "T:64"), ("kind", "T:30"), ("title", "T:255"),
        ("url", "T:255"), ("published_at", "T:40"), ("raw_json", "M"),
    ],
    "学习记录": [
        ("id", "T:64"), ("execution_id", "T:64"), ("task_id", "T:64"), ("word", "T:80"),
        ("meaning", "T:255"), ("example", "M"), ("quiz_json", "M"), ("status", "T:20"),
        ("feedback", "M"), ("created_at", "T:40"), ("updated_at", "T:40"),
    ],
    "错误日志": [
        ("id", "T:64"), ("execution_id", "T:64"), ("task_id", "T:64"), ("level", "T:20"),
        ("message", "M"), ("traceback", "M"), ("created_at", "T:40"),
    ],
    "执行归档": [
        ("id", "T:64"), ("execution_id", "T:64"), ("task_id", "T:64"), ("task_name", "T:120"),
        ("task_type", "T:20"), ("scheduled_at", "T:40"), ("started_at", "T:40"), ("finished_at", "T:40"),
        ("duration_ms", "I"), ("status", "T:20"), ("attempt", "I"), ("trigger_source", "T:30"),
        ("conversation_id", "T:64"), ("engine", "T:30"), ("source_count", "I"),
        ("result_count", "I"), ("learning_count", "I"), ("summary", "M"), ("notes", "M"),
        ("error_type", "T:60"), ("error_message", "M"), ("annotated_by", "T:60"),
        ("created_at", "T:40"), ("updated_at", "T:40"),
    ],
    "天气日数据": [
        ("id", "T:64"), ("execution_id", "T:64"), ("task_id", "T:64"), ("city", "T:60"),
        ("target_date", "T:20"), ("condition", "T:40"), ("temp_min", "I"), ("temp_max", "I"),
        ("precipitation_mm", "I"), ("humidity", "I"), ("wind", "T:60"), ("update_time", "T:40"),
        ("source_mode", "T:20"), ("created_at", "T:40"),
    ],
    "新闻条目": [
        ("id", "T:64"), ("execution_id", "T:64"), ("task_id", "T:64"), ("topic", "T:60"),
        ("item_index", "I"), ("title", "T:255"), ("publisher", "T:80"), ("published_at", "T:40"),
        ("url", "T:255"), ("created_at", "T:40"),
    ],
    "历史事件": [
        ("id", "T:64"), ("execution_id", "T:64"), ("task_id", "T:64"), ("month_day", "T:10"),
        ("event_year", "I"), ("title", "T:255"), ("detail", "M"), ("category", "T:40"),
        ("coverage", "T:20"), ("url", "T:255"), ("created_at", "T:40"),
    ],
    "复习计划": [
        ("id", "T:64"), ("task_id", "T:64"), ("word", "T:80"), ("first_learned_on", "T:20"),
        ("stage", "I"), ("last_reviewed_on", "T:20"), ("next_review_on", "T:20"),
        ("status", "T:20"), ("created_at", "T:40"), ("updated_at", "T:40"),
    ],
}

# 每张表对应的 SQLite 源表名 + 是否按 task_id 过滤
# "task_field": 用于过滤的字段（None 表示该表没有 task_id 字段，需特殊处理）
TASK_FIELD: Dict[str, Optional[str]] = {
    "任务": None,            # 特殊：只写该任务一行
    "对话": None,            # 特殊：只写该任务用到的对话
    "执行实例": "task_id",
    "对话消息": "task_id",
    "处理结果": "task_id",
    "信息来源": None,        # 特殊：经 execution_id 关联
    "学习记录": "task_id",
    "错误日志": "task_id",
    "执行归档": "task_id",
    "天气日数据": "task_id",
    "新闻条目": "task_id",
    "历史事件": "task_id",
    "复习计划": "task_id",
}

INT_FIELDS = {
    "month_day", "timeout_seconds", "max_retries", "attempt", "duration_ms",
    "记录条数", "source_count", "result_count", "learning_count", "item_index",
    "event_year", "stage", "temp_min", "temp_max", "precipitation_mm", "humidity",
}

# 所有任务类型共用的表（业务无关的通用数据）
COMMON_TABLES = [
    "任务", "对话", "执行实例", "对话消息", "处理结果",
    "信息来源", "错误日志", "执行归档",
]

# 各任务类型专属的投影表：只给对应类型的任务库建这些表，避免出现无关空表
TYPE_SPECIFIC_TABLES: Dict[str, List[str]] = {
    "english": ["学习记录", "复习计划"],
    "weather": ["天气日数据"],
    "news": ["新闻条目"],
    "history": ["历史事件"],
}


def tables_for_type(task_type: str) -> List[str]:
    """返回某任务类型需要建的表名列表（通用表 + 该类型专属表）。"""
    return COMMON_TABLES + TYPE_SPECIFIC_TABLES.get(task_type, [])


def all_tables() -> List[str]:
    """返回全部表名（总汇总库使用，联立所有任务类型）。"""
    return list(SCHEMA.keys())


def _ddl_type(t: str) -> str:
    if t == "I":
        return "INTEGER"
    if t.startswith("T:"):
        return "TEXT(%s)" % t.split(":")[1]
    return "MEMO"


def _cell(value: Any, typ: str) -> Any:
    if value is None:
        return None
    if typ == "I":
        try:
            return int(value)
        except Exception:
            return None
    if typ.startswith("T:"):
        return str(value)[: int(typ.split(":")[1])]
    return str(value)


def _safe_name(name: str) -> str:
    """把任务名清理成安全的文件名片段（去掉非法字符、合并连续下划线、控制长度）。"""
    # 全角括号等易引发文件系统编码问题的字符统一替换为下划线
    name = name.replace("（", "_").replace("）", "_")
    for ch in '\\/:*?"<>|':
        name = name.replace(ch, "_")
    # 合并连续下划线，避免「__」触发 Windows 文件名编码 bug
    import re
    name = re.sub(r"_+", "_", name)
    name = name.strip("_").strip() or "未命名任务"
    # 控制长度：中文文件名过长会触发 Windows CopyFile 的 [Errno 22] 编码 bug
    return name[:20]


def access_dir() -> Path:
    """Access 归档库目录：交付根/02_数据库与配置/Access版。"""
    # resolve_path("data/app.db") = 交付/01_可运行系统与源码/data/app.db
    # .parent=data  .parent=01_可运行系统与源码  .parent=交付根
    base = Path(resolve_path("data/app.db")).resolve().parent.parent.parent
    d = base / "02_数据库与配置" / "Access版"
    d.mkdir(parents=True, exist_ok=True)
    return d


def build_task_accessdb(task_id: str, task_name: str, sqlite_path: str = "data/app.db") -> Dict[str, Any]:
    """为单个任务生成（或全量重建）独立 Access 库，返回统计信息。"""
    sqlite_path = str(resolve_path(sqlite_path))
    src = sqlite3.connect(sqlite_path)
    src.row_factory = sqlite3.Row

    out = access_dir() / ("%s_归档数据库.accdb" % _safe_name(task_name))

    # 1) 从 SQLite 收集该任务的数据
    data: Dict[str, List[sqlite3.Row]] = {}
    # 任务自己一行
    data["任务"] = [r for r in src.execute("SELECT * FROM tasks WHERE id=?", (task_id,))]

    # 该任务的执行实例
    executions = [r for r in src.execute("SELECT * FROM executions WHERE task_id=?", (task_id,))]
    data["执行实例"] = executions
    ex_ids = [e["id"] for e in executions]

    # 该任务用到的对话（任务绑定 + 执行用到）
    conv_ids: List[str] = []
    task_conv = data["任务"][0]["conversation_id"] if data["任务"] else None
    if task_conv:
        conv_ids.append(task_conv)
    for e in executions:
        if e["conversation_id"] and e["conversation_id"] not in conv_ids:
            conv_ids.append(e["conversation_id"])
    data["对话"] = []
    if conv_ids:
        q = "SELECT * FROM conversations WHERE id IN (%s)" % ",".join("?" * len(conv_ids))
        data["对话"] = [r for r in src.execute(q, conv_ids)]

    def by_task(table, task_field):
        return [r for r in src.execute("SELECT * FROM %s WHERE %s=?" % (table, task_field), (task_id,))]

    def by_exec(table):
        if not ex_ids:
            return []
        q = "SELECT * FROM %s WHERE execution_id IN (%s)" % (table, ",".join("?" * len(ex_ids)))
        return [r for r in src.execute(q, ex_ids)]

    data["对话消息"] = by_task("messages", "task_id")
    data["处理结果"] = by_task("results", "task_id")
    data["信息来源"] = by_exec("sources")
    data["学习记录"] = by_task("learning_records", "task_id")
    data["错误日志"] = by_task("error_logs", "task_id")
    data["执行归档"] = by_task("execution_records", "task_id")
    data["天气日数据"] = by_task("weather_daily", "task_id")
    data["新闻条目"] = by_task("news_items", "task_id")
    data["历史事件"] = by_task("history_events", "task_id")
    data["复习计划"] = by_task("word_review_schedule", "task_id")

    # 按任务类型决定建哪些表，避免出现无关空表（如新闻任务不需要天气/复习计划表）
    task_type = data["任务"][0]["type"] if data["任务"] else ""
    tables = tables_for_type(task_type)
    src.close()

    counts, size = _write_accessdb(out, data, task_name, tables)

    total = sum(counts.values())
    return {
        "ok": True,
        "file": str(out),
        "filename": out.name,
        "task_id": task_id,
        "task_name": task_name,
        "tables": counts,
        "total_rows": total,
        "size_bytes": size,
    }


def _write_accessdb(out: Path, data: Dict[str, List[Any]], title: str, tables: Optional[List[str]] = None) -> tuple:
    """把收集好的数据（{表名: [行]}）写入一个 Access 库，返回 (counts, size)。

    tables 指定要建哪些表；默认建全部表（总汇总库）。单任务库传入其类型对应的表子集。
    """
    if tables is None:
        tables = list(SCHEMA.keys())
    if out.exists():
        out.unlink()
    shutil.copy(TEMPLATE, str(out))

    cn = pyodbc.connect("DRIVER=%s;DBQ=%s;" % (DRIVER, str(out)), autocommit=False)
    cur = cn.cursor()
    # 清理模板自带表
    for t in ["USysRegInfo", "ExpParams", "ExpOperators", "ExpFunctions"]:
        try:
            cur.execute("DROP TABLE [%s]" % t)
        except Exception:
            pass

    # 建表 + 主键索引（只建需要的表）
    for table in tables:
        cols = SCHEMA[table]
        body = ", ".join("[%s] %s" % (c, _ddl_type(t)) for c, t in cols)
        cur.execute("CREATE TABLE [%s] (%s)" % (table, body))
        cur.execute("CREATE UNIQUE INDEX [pk_%s] ON [%s] ([%s]) WITH PRIMARY" % (table, table, cols[0][0]))
        cn.commit()
    # 常规索引（仅对存在的表建）
    for name, table, col in [
        ("idx_执行_task", "执行实例", "task_id"),
        ("idx_执行_time", "执行实例", "scheduled_at"),
        ("idx_执行_status", "执行实例", "status"),
        ("idx_消息_exec", "对话消息", "execution_id"),
        ("idx_结果_exec", "处理结果", "execution_id"),
        ("idx_来源_exec", "信息来源", "execution_id"),
        ("idx_归档_exec", "执行归档", "execution_id"),
    ]:
        if table not in tables:
            continue
        try:
            cur.execute("CREATE INDEX [%s] ON [%s] ([%s])" % (name, table, col))
        except Exception:
            pass
    cn.commit()

    # 导数据（只导需要建的表）
    counts: Dict[str, int] = {}
    for table in tables:
        cols = SCHEMA[table]
        rows = data.get(table, [])
        if not rows:
            counts[table] = 0
            continue
        types = dict(cols)
        sql = "INSERT INTO [%s] (%s) VALUES (%s)" % (
            table, ",".join("[%s]" % c for c, _ in cols), ",".join("?" * len(cols)))
        if table == "处理结果":
            def map_row(r, c):
                if c != "记录条数":
                    return r[c] if c in r.keys() else None
                try:
                    return len(json.loads(r["payload_json"] or "{}").get("data", {}).get("words", []))
                except Exception:
                    return 0
        else:
            def map_row(r, c):
                return r[c] if c in r.keys() else None
        prepared = [tuple(_cell(map_row(r, c), types[c]) for c, _ in cols) for r in rows]
        for i in range(0, len(prepared), 100):
            cur.executemany(sql, prepared[i:i + 100])
            cn.commit()
        counts[table] = len(prepared)

    # 数据库标题
    for prop in ("AppTitle", "Title"):
        try:
            cn.cursor().execute("UPDATE [MSysObjects] SET [Name]='%s' WHERE [Name]='%s'" % (title, title))
        except Exception:
            pass

    cur.close()
    cn.close()
    return counts, out.stat().st_size


def read_table(task_name: str, table: str, limit: int = 50, offset: int = 0) -> Dict[str, Any]:
    """读取某个任务 Access 库里一张表的具体数据（字段 + 行），供网页可视化展示。"""
    if table not in SCHEMA:
        raise ValueError("未知表：%s" % table)
    fname = "%s_归档数据库.accdb" % _safe_name(task_name)
    fpath = access_dir() / fname
    if not fpath.exists():
        raise FileNotFoundError("该任务的 Access 库尚未生成，请先生成")
    cols = SCHEMA[table]
    col_names = [c for c, _ in cols]
    cn = pyodbc.connect("DRIVER=%s;DBQ=%s;" % (DRIVER, str(fpath)), timeout=10)
    cur = cn.cursor()
    try:
        cur.execute("SELECT COUNT(*) FROM [%s]" % table)
        total = cur.fetchone()[0]
        sql = "SELECT %s FROM [%s]" % (",".join("[%s]" % c for c in col_names), table)
        # Access 不支持 LIMIT/OFFSET，用 TOP 配合只取前 limit 行（简化：取前 limit+offset 再切片）
        take = min(total, limit + offset) if limit >= 0 else total
        if take > 0:
            cur.execute("SELECT TOP %d %s FROM [%s]" % (take, ",".join("[%s]" % c for c in col_names), table))
            rows = [list(r) for r in cur.fetchall()]
            rows = rows[offset:offset + limit] if limit >= 0 else rows
        else:
            rows = []
        # 值统一转 str，长文本截断
        out_rows = []
        for r in rows:
            out_rows.append([_trunc_cell(v) for v in r])
        return {"table": table, "columns": col_names, "rows": out_rows, "total": total}
    finally:
        cn.close()


def _trunc_cell(v: Any, max_len: int = 500) -> Any:
    """单元格值转展示字符串，长文本截断避免撑爆前端。"""
    if v is None:
        return ""
    s = str(v)
    if len(s) > max_len:
        s = s[:max_len] + "…"
    return s


def list_task_accessdbs(sqlite_path: str = "data/app.db") -> List[Dict[str, Any]]:
    """列出每个任务及其 Access 库状态（是否已生成、大小、行数估算）。"""
    sqlite_path = str(resolve_path(sqlite_path))
    src = sqlite3.connect(sqlite_path)
    src.row_factory = sqlite3.Row
    tasks = [dict(r) for r in src.execute(
        "SELECT id, name, type, status FROM tasks WHERE status != 'deleted' ORDER BY time_of_day")]
    src.close()

    d = access_dir()
    result = []
    for t in tasks:
        fname = "%s_归档数据库.accdb" % _safe_name(t["name"])
        fpath = d / fname
        item = {
            "task_id": t["id"],
            "task_name": t["name"],
            "task_type": t["type"],
            "status": t["status"],
            "filename": fname,
            "exists": fpath.exists(),
            "size_bytes": fpath.stat().st_size if fpath.exists() else 0,
        }
        result.append(item)
    return result


def build_all(sqlite_path: str = "data/app.db") -> Dict[str, Any]:
    """为所有任务生成独立 Access 库。"""
    sqlite_path = str(resolve_path(sqlite_path))
    src = sqlite3.connect(sqlite_path)
    src.row_factory = sqlite3.Row
    tasks = [dict(r) for r in src.execute(
        "SELECT id, name FROM tasks WHERE status != 'deleted' ORDER BY time_of_day")]
    src.close()

    results = []
    errors = []
    for t in tasks:
        try:
            r = build_task_accessdb(t["id"], t["name"], sqlite_path)
            results.append(r)
        except Exception as exc:
            errors.append({"task_name": t["name"], "error": "%s: %s" % (type(exc).__name__, exc)})
    return {"ok": len(errors) == 0, "built": results, "errors": errors}


MASTER_NAME = "总汇总库_归档数据库.accdb"


def master_accessdb_path() -> Path:
    """总汇总库文件路径。"""
    return access_dir() / MASTER_NAME


def build_master_accessdb(sqlite_path: str = "data/app.db") -> Dict[str, Any]:
    """生成总汇总库：把全部任务的数据合并到一个 Access 库中。

    与单任务库使用同一套 SCHEMA（13 张表），区别在于：
    - 「任务」表写入全部任务（而非单个）；
    - 其余表写入全部任务的数据（不再按 task_id 过滤）。
    每张表仍保留 task_id / conversation_id / execution_id 等字段，便于与单任务库关联。
    """
    sqlite_path = str(resolve_path(sqlite_path))
    src = sqlite3.connect(sqlite_path)
    src.row_factory = sqlite3.Row

    data: Dict[str, List[sqlite3.Row]] = {}
    # 全部任务
    data["任务"] = [r for r in src.execute(
        "SELECT * FROM tasks WHERE status != 'deleted' ORDER BY time_of_day")]
    # 全部对话
    data["对话"] = [r for r in src.execute("SELECT * FROM conversations")]
    # 其余表全量（不按 task_id 过滤）
    for table, src_table in [
        ("执行实例", "executions"),
        ("对话消息", "messages"),
        ("处理结果", "results"),
        ("信息来源", "sources"),
        ("学习记录", "learning_records"),
        ("错误日志", "error_logs"),
        ("执行归档", "execution_records"),
        ("天气日数据", "weather_daily"),
        ("新闻条目", "news_items"),
        ("历史事件", "history_events"),
        ("复习计划", "word_review_schedule"),
    ]:
        data[table] = [r for r in src.execute("SELECT * FROM %s" % src_table)]
    src.close()

    out = master_accessdb_path()
    counts, size = _write_accessdb(out, data, "总汇总库")

    total = sum(counts.values())
    return {
        "ok": True,
        "file": str(out),
        "filename": out.name,
        "task_id": None,
        "task_name": "总汇总库",
        "tables": counts,
        "total_rows": total,
        "size_bytes": size,
    }


def master_accessdb_status() -> Dict[str, Any]:
    """总汇总库的状态（是否存在、大小）。"""
    p = master_accessdb_path()
    return {
        "exists": p.exists(),
        "filename": MASTER_NAME,
        "size_bytes": p.stat().st_size if p.exists() else 0,
    }


def read_master_table(table: str, limit: int = 50, offset: int = 0) -> Dict[str, Any]:
    """读取总汇总库里一张表的具体数据。"""
    if table not in SCHEMA:
        raise ValueError("未知表：%s" % table)
    p = master_accessdb_path()
    if not p.exists():
        raise FileNotFoundError("总汇总库尚未生成，请先生成")
    cols = SCHEMA[table]
    col_names = [c for c, _ in cols]
    cn = pyodbc.connect("DRIVER=%s;DBQ=%s;" % (DRIVER, str(p)), timeout=10)
    cur = cn.cursor()
    try:
        cur.execute("SELECT COUNT(*) FROM [%s]" % table)
        total = cur.fetchone()[0]
        take = min(total, limit + offset) if limit >= 0 else total
        if take > 0:
            cur.execute("SELECT TOP %d %s FROM [%s]" % (take, ",".join("[%s]" % c for c in col_names), table))
            rows = [list(r) for r in cur.fetchall()]
            rows = rows[offset:offset + limit] if limit >= 0 else rows
        else:
            rows = []
        out_rows = [[_trunc_cell(v) for v in r] for r in rows]
        return {"table": table, "columns": col_names, "rows": out_rows, "total": total}
    finally:
        cn.close()


def business_view(task_id: str, sqlite_path: str = "data/app.db") -> Dict[str, Any]:
    """按任务类型生成「阅读式」业务视图，供网页以友好的方式展示（而非原始数据库字段）。

    返回 {"task_type", "title", "view_type", "groups": [...]}，其中 groups 是按
    「日期/分组键 → 内容列表」组织的结构，前端可直接渲染成时间线式排版。
    """
    sqlite_path = str(resolve_path(sqlite_path))
    src = sqlite3.connect(sqlite_path)
    src.row_factory = sqlite3.Row

    task = src.execute("SELECT id, name, type FROM tasks WHERE id=?", (task_id,)).fetchone()
    if not task:
        src.close()
        raise ValueError("任务不存在")
    task_type = task["type"]
    task_name = task["name"]

    result: Dict[str, Any] = {"task_type": task_type, "task_name": task_name, "view_type": task_type, "groups": []}

    if task_type == "history":
        rows = src.execute(
            "SELECT month_day, event_year, title, detail, category, created_at FROM history_events "
            "WHERE task_id=? ORDER BY month_day DESC, created_at DESC, event_year ASC", (task_id,)).fetchall()
        # 按月日分组
        groups: Dict[str, List[Dict[str, Any]]] = {}
        for r in rows:
            md = r["month_day"]
            groups.setdefault(md, []).append({
                "year": r["event_year"], "title": r["title"],
                "detail": r["detail"], "category": r["category"],
            })
        result["groups"] = [{"date": md, "label": _month_day_label(md), "items": items}
                            for md, items in groups.items()]
        result["title"] = "历史上的今天"

    elif task_type == "news":
        rows = src.execute(
            "SELECT title, publisher, published_at, created_at FROM news_items "
            "WHERE task_id=? ORDER BY published_at DESC, created_at DESC", (task_id,)).fetchall()
        groups = {}
        for r in rows:
            d = _date_of(r["published_at"])
            groups.setdefault(d, []).append({
                "title": r["title"], "publisher": r["publisher"], "published_at": r["published_at"],
            })
        result["groups"] = [{"date": d, "label": d, "items": items} for d, items in groups.items()]
        result["title"] = "新闻简报"

    elif task_type == "weather":
        rows = src.execute(
            "SELECT w.target_date, w.city, w.condition, w.temp_min, w.temp_max, "
            "w.precipitation_mm, w.humidity, w.wind, w.update_time, w.created_at, "
            "er.scheduled_at, r.payload_json "
            "FROM weather_daily w "
            "LEFT JOIN execution_records er ON er.execution_id = w.execution_id "
            "LEFT JOIN results r ON r.execution_id = w.execution_id AND r.result_type='weather' "
            "WHERE w.task_id=? ORDER BY w.update_time DESC, w.created_at DESC", (task_id,)).fetchall()
        groups: Dict[str, List[Dict[str, Any]]] = {}
        for r in rows:
            payload: Dict[str, Any] = {}
            try:
                payload = json.loads(r["payload_json"] or "{}")
            except Exception:
                pass
            d = payload.get("data", {}) if isinstance(payload, dict) else {}
            # weather_daily 只存日最低/最高温，实时气温在 results.payload_json 里；
            # 旧版按天预报没有 temperature 字段，仍保留 min~max 的展示。
            temperature = d.get("temperature")
            observed = str(r["update_time"] or d.get("update_time") or r["created_at"] or "")
            day = observed[:10] if len(observed) >= 10 else str(r["target_date"] or "")
            scheduled = str(r["scheduled_at"] or r["created_at"] or "")
            items = groups.setdefault(day, [])
            items.append({
                "city": r["city"],
                "condition": d.get("condition") or r["condition"],
                "temperature": temperature,
                "apparent_temperature": d.get("apparent_temperature"),
                "temp_min": d.get("temp_min") if d.get("temp_min") is not None else r["temp_min"],
                "temp_max": d.get("temp_max") if d.get("temp_max") is not None else r["temp_max"],
                "rain_text": d.get("rain_text"),
                "has_rain": d.get("has_rain"),
                "precipitation_mm": d.get("precipitation_mm", r["precipitation_mm"]),
                "humidity": d.get("humidity", r["humidity"]),
                "wind": d.get("wind") or r["wind"],
                "update_time": observed,
                "time": observed[11:16] if len(observed) >= 16 else "",
                "scheduled_at": scheduled,
                "scheduled_time": scheduled[11:16] if len(scheduled) >= 16 else "",
                "realtime": temperature is not None,
            })
        result["groups"] = [
            {"date": day, "label": day, "items": groups[day]}
            for day in sorted(groups, reverse=True)
        ]
        result["title"] = "天气记录"

    elif task_type == "english":
        rows = src.execute(
            "SELECT word, meaning, example, status, created_at FROM learning_records "
            "WHERE task_id=? ORDER BY created_at DESC", (task_id,)).fetchall()
        # 按学习日期分组：先标日期，随后是该天学习的单词
        groups = {}
        for r in rows:
            d = _date_of(r["created_at"])
            groups.setdefault(d, []).append({
                "word": r["word"], "meaning": r["meaning"],
                "example": r["example"], "status": r["status"],
            })
        result["groups"] = [{"date": d, "label": _date_label(d), "items": items}
                            for d, items in groups.items()]
        result["title"] = "单词学习记录"

    elif task_type == "exchange":
        rows = src.execute(
            "SELECT payload_json, created_at FROM results WHERE task_id=? ORDER BY created_at DESC",
            (task_id,)).fetchall()
        groups: Dict[str, List[Dict[str, Any]]] = {}
        for r in rows:
            payload = {}
            try:
                payload = json.loads(r["payload_json"] or "{}")
            except Exception:
                pass
            data = payload.get("data", {}) or {}
            d = str(data.get("date") or _date_of(r["created_at"]))
            for it in data.get("items", []) or []:
                groups.setdefault(d, []).append({
                    "title": f"1 CNY = {it.get('rate', '')} {it.get('code', '')}",
                    "detail": f"{it.get('name', '')}（{it.get('code', '')}）· 基准货币人民币 CNY 固定",
                    "category": "人民币基准",
                })
        result["groups"] = [{"date": d, "label": d, "items": items} for d, items in groups.items()]
        result["title"] = "人民币汇率速览"

    elif task_type == "sports":
        rows = src.execute(
            "SELECT payload_json, created_at FROM results WHERE task_id=? ORDER BY created_at DESC",
            (task_id,)).fetchall()
        groups: Dict[str, List[Dict[str, Any]]] = {}
        for r in rows:
            payload = {}
            try:
                payload = json.loads(r["payload_json"] or "{}")
            except Exception:
                pass
            data = payload.get("data", {}) or {}
            d = str(data.get("date") or _date_of(r["created_at"]))
            for g in data.get("groups", []) or []:
                league_name = g.get("name", "赛事")
                for m in g.get("matches", []) or []:
                    groups.setdefault(d, []).append({
                        "title": f"{league_name} · {m.get('display', '')}",
                        "detail": f"{m.get('status', '')} · {m.get('start_time', '')}"
                                  + (f" · {m.get('venue')}" if m.get("venue") else ""),
                        "category": league_name,
                    })
        result["groups"] = [{"date": d, "label": d, "items": items} for d, items in groups.items()]
        result["title"] = "五大联赛赛事速览"

    elif task_type == "todo":
        rows = src.execute(
            "SELECT payload_json, created_at FROM results WHERE task_id=? ORDER BY created_at DESC",
            (task_id,)).fetchall()
        seen = set()
        groups: Dict[str, List[Dict[str, Any]]] = {}
        kind_labels = {"todo": "待办", "deadline": "截止提醒", "homework": "作业",
                       "notice": "通知", "other": "消息"}
        for r in rows:
            payload = {}
            try:
                payload = json.loads(r["payload_json"] or "{}")
            except Exception:
                pass
            data = payload.get("data", {}) or {}
            for it in data.get("items", []) or []:
                mid = str(it.get("message_id") or f"{it.get('app', '')}|{it.get('content', '')}")
                if mid in seen:
                    continue
                seen.add(mid)
                d = _date_of(it.get("timestamp") or "") or _date_of(r["created_at"])
                kind = str(it.get("kind") or "")
                groups.setdefault(d, []).append({
                    "title": it.get("course") or (it.get("content") or "")[:60] or "待办事项",
                    "detail": it.get("content") or it.get("original_message") or "",
                    "category": f"{it.get('app_label') or it.get('app') or '消息'} · {kind_labels.get(kind, kind or '待办')}",
                    "sender": it.get("sender", ""),
                    "course": it.get("course", ""),
                    "deadline": it.get("deadline", ""),
                    "date": d,
                })
        result["groups"] = [{"date": d, "label": d, "items": groups[d]}
                            for d in sorted(groups, reverse=True)]
        result["title"] = "每日待办提醒"

    elif task_type in ("science", "trivia", "homework"):
        # 从处理结果的 payload 提取内容
        rows = src.execute(
            "SELECT payload_json FROM results WHERE task_id=? ORDER BY created_at DESC", (task_id,)).fetchall()
        items: List[Dict[str, Any]] = []
        for r in rows:
            payload = {}
            try:
                payload = json.loads(r["payload_json"] or "{}")
            except Exception:
                pass
            data = payload.get("data", {}) or {}
            inner = data.get("items", []) or []
            for it in inner:
                items.append({
                    "title": it.get("title", ""),
                    "detail": it.get("detail", "") or it.get("content", ""),
                    "category": it.get("category", ""),
                    "date": it.get("date", ""),
                    "sender": it.get("sender", ""),
                    "course": it.get("course", ""),
                    "deadline": it.get("deadline", ""),
                    "year": it.get("year", ""),
                })
        if task_type == "homework":
            groups = {}
            for it in items:
                d = it.get("deadline", "") or "未标注"
                groups.setdefault(d, []).append(it)
            result["groups"] = [{"date": d, "label": "截止 " + d, "items": g} for d, g in groups.items()]
            result["title"] = "作业清单"
        else:
            groups = {}
            for it in items:
                d = it.get("date", "") or ""
                groups.setdefault(d, []).append(it)
            result["groups"] = [{"date": d, "label": d or "内容", "items": g} for d, g in groups.items()]
            result["title"] = "每日科普" if task_type == "science" else "每日冷知识"
    else:
        # 其他类型：回退到空
        result["title"] = task_name

    # 一天内多次执行时，同一分组中重复内容只保留最新一条为正常状态，较早的标记为 stale（前端置灰）
    _mark_stale_duplicates(result["groups"])

    src.close()
    return result


def _mark_stale_duplicates(groups: List[Dict[str, Any]]) -> None:
    """在按时间倒序排列的分组中，把与最新条目内容重复的较早条目标为 stale。"""
    for g in groups:
        seen = set()
        for it in g.get("items", []):
            sig = json.dumps(
                {k: v for k, v in it.items()
                 if k not in ("stale", "created_at", "execution_id", "id")},
                ensure_ascii=False, sort_keys=True, default=str,
            )
            if sig in seen:
                it["stale"] = True
            else:
                seen.add(sig)


def _month_day_label(md: str) -> str:
    """把 '12-20' 转成 '12月20日'。"""
    if not md:
        return md
    parts = md.split("-")
    if len(parts) == 2:
        return "%s月%s日" % (parts[0], parts[1])
    return md


def _date_of(v: Any) -> str:
    """从 ISO 时间串提取日期部分。"""
    s = str(v or "")
    return s[:10] if s else ""


def _date_label(d: str) -> str:
    """把 '2026-12-20' 转成 '12月20日'；空则返回 '未标注日期'。"""
    if not d:
        return "未标注日期"
    parts = d.split("-")
    if len(parts) >= 3:
        return "%s月%s日" % (parts[1], parts[2])
    return d
