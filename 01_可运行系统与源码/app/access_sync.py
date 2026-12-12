"""运行库(SQLite) → Microsoft Access 归档库 的增量同步。

规则：以主键 id 比对
- 库中不存在 → 新增
- 已存在且版本字段（updated_at）变新 → 更新
- 只增不删（归档数据不做物理删除）

同步失败绝不影响任务执行，只写一条运行日志。
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from typing import Any, Dict, List, Tuple

from .config import CONFIG, resolve_path

_LOCK = threading.Lock()
DRIVER = "{Microsoft Access Driver (*.mdb, *.accdb)}"

# pyodbc 是按需依赖：缺失时首次使用自动安装，之后缓存结果
_PYODBC = None
_PYODBC_FAILED = False


def _import_pyodbc():
    """导入 pyodbc；首次缺失时自动 pip 安装（免手动），彻底失败则缓存失败状态。"""
    global _PYODBC, _PYODBC_FAILED
    if _PYODBC is not None:
        return _PYODBC
    if _PYODBC_FAILED:
        return None
    try:
        import pyodbc  # noqa: F401

        _PYODBC = pyodbc
        return pyodbc
    except ImportError:
        pass
    try:
        import subprocess
        import sys

        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--quiet", "pyodbc"],
            timeout=240, check=False,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        import pyodbc  # noqa: F811

        _PYODBC = pyodbc
        return pyodbc
    except Exception:
        _PYODBC_FAILED = True
        return None

INT_FIELDS = {
    "month_day", "timeout_seconds", "max_retries", "attempt", "duration_ms",
    "source_count", "result_count", "learning_count", "记录条数",
    "temp_min", "temp_max", "precipitation_mm", "humidity", "item_index", "event_year",
}

# 表 -> (SQLite 表, 字段列表, 版本字段)
TABLES: Dict[str, Tuple[str, List[str], str]] = {
    "任务": ("tasks", [
        "id", "name", "type", "instruction", "source_config", "time_of_day", "repeat_type",
        "weekdays", "month_day", "start_date", "end_date", "timezone", "conversation_mode",
        "conversation_id", "delivery", "timeout_seconds", "max_retries", "misfire_policy",
        "status", "next_run_at", "last_status", "last_run_at", "created_at", "updated_at",
    ], "updated_at"),
    "对话": ("conversations", ["id", "title", "mode", "summary", "created_at"], ""),
    "执行实例": ("executions", [
        "id", "task_id", "scheduled_at", "status", "attempt", "conversation_id", "started_at",
        "finished_at", "duration_ms", "error", "result_json", "message_json", "sources_json",
        "metadata_json", "created_at", "updated_at",
    ], "updated_at"),
    "对话消息": ("messages", [
        "id", "conversation_id", "execution_id", "task_id", "role", "content",
        "metadata_json", "created_at",
    ], ""),
    "处理结果": ("results", [
        "id", "execution_id", "task_id", "result_type", "记录条数", "payload_json", "created_at",
    ], ""),
    "信息来源": ("sources", [
        "id", "execution_id", "kind", "title", "url", "published_at", "raw_json",
    ], ""),
    "学习记录": ("learning_records", [
        "id", "execution_id", "task_id", "word", "meaning", "example", "quiz_json",
        "status", "feedback", "created_at", "updated_at",
    ], "updated_at"),
    "错误日志": ("error_logs", [
        "id", "execution_id", "task_id", "level", "message", "traceback", "created_at",
    ], ""),
    "执行归档": ("execution_records", [
        "id", "execution_id", "task_id", "task_name", "task_type", "scheduled_at", "started_at",
        "finished_at", "duration_ms", "status", "attempt", "trigger_source", "conversation_id",
        "engine", "source_count", "result_count", "learning_count", "summary", "notes",
        "error_type", "error_message", "annotated_by", "created_at", "updated_at",
    ], "updated_at"),
    "天气日数据": ("weather_daily", [
        "id", "execution_id", "task_id", "city", "target_date", "condition", "temp_min",
        "temp_max", "precipitation_mm", "humidity", "wind", "update_time", "source_mode", "created_at",
    ], ""),
    "新闻条目": ("news_items", [
        "id", "execution_id", "task_id", "topic", "item_index", "title", "publisher",
        "published_at", "url", "created_at",
    ], ""),
    "历史事件": ("history_events", [
        "id", "execution_id", "task_id", "month_day", "event_year", "title", "detail",
        "category", "coverage", "url", "created_at",
    ], ""),
    "复习计划": ("word_review_schedule", [
        "id", "task_id", "word", "first_learned_on", "stage", "last_reviewed_on",
        "next_review_on", "status", "created_at", "updated_at",
    ], "updated_at"),
}


def _value(table: str, field: str, row: sqlite3.Row) -> Any:
    """取字段值：处理派生字段与类型转换。"""
    if table == "处理结果" and field == "记录条数":
        try:
            return len(json.loads(row["payload_json"] or "{}").get("data", {}).get("words", []))
        except Exception:
            return 0
    v = row[field] if field in row.keys() else None
    if v is None:
        return None
    if field in INT_FIELDS:
        try:
            return int(v)
        except Exception:
            return None
    return str(v)


def _sync_table(src: sqlite3.Connection, ac, table: str) -> Tuple[int, int, str]:
    stable, fields, ver = TABLES[table]
    cur = ac.cursor()

    existing: Dict[str, str] = {}
    sel = "SELECT [id]" + (", [%s]" % ver if ver else "") + " FROM [%s]" % table
    for row in cur.execute(sel):
        existing[str(row[0])] = str(row[1]) if ver else ""

    inserts: List[sqlite3.Row] = []
    updates: List[sqlite3.Row] = []
    for r in src.execute("SELECT * FROM %s" % stable):
        rid = str(r["id"])
        if rid not in existing:
            inserts.append(r)
        elif ver and str(r[ver] or "") > existing[rid]:
            updates.append(r)

    if inserts:
        sql = "INSERT INTO [%s] (%s) VALUES (%s)" % (
            table, ",".join("[%s]" % f for f in fields), ",".join("?" * len(fields)))
        data = [tuple(_value(table, f, r) for f in fields) for r in inserts]
        for i in range(0, len(data), 100):
            cur.executemany(sql, data[i:i + 100])
            ac.commit()

    if updates:
        set_fields = [f for f in fields if f != "id"]
        sql = "UPDATE [%s] SET %s WHERE [id]=?" % (
            table, ",".join("[%s]=?" % f for f in set_fields))
        data = [tuple(_value(table, f, r) for f in set_fields) + (str(r["id"]),) for r in updates]
        for i in range(0, len(data), 50):
            cur.executemany(sql, data[i:i + 50])
            ac.commit()

    return len(inserts), len(updates), ""


def sync(sqlite_path: str, accdb_path: str) -> Dict[str, Any]:
    """执行一次增量同步，返回各表新增/更新条数。"""
    pyodbc = _import_pyodbc()
    if pyodbc is None:
        return {"ok": False, "reason": "pyodbc 不可用（自动安装失败），本次跳过 Access 同步"}

    if not os.path.exists(accdb_path):
        return {"ok": False, "reason": "Access 文件不存在: %s" % accdb_path}
    if not os.path.exists(sqlite_path):
        return {"ok": False, "reason": "运行库不存在: %s" % sqlite_path}

    result: Dict[str, Any] = {"ok": True, "inserted": {}, "updated": {}, "errors": []}
    with _LOCK:
        src = sqlite3.connect(sqlite_path)
        src.row_factory = sqlite3.Row
        try:
            ac = pyodbc.connect("DRIVER=%s;DBQ=%s;" % (DRIVER, accdb_path),
                                autocommit=False, timeout=10)
        except Exception as exc:
            src.close()
            return {"ok": False, "reason": "无法连接 Access（可能正被独占打开）: %s" % exc}
        try:
            for table in TABLES:
                try:
                    ins, upd, _ = _sync_table(src, ac, table)
                    result["inserted"][table] = ins
                    result["updated"][table] = upd
                except Exception as exc:
                    ac.rollback()
                    result["errors"].append("%s: %s" % (table, str(exc)[:120]))
        finally:
            try:
                ac.close()
            except Exception:
                pass
            src.close()
    if result["errors"]:
        result["ok"] = False
    return result


def sync_after_execution(db=None) -> Dict[str, Any]:
    """执行完成后的钩子：按配置同步，失败只记录日志。"""
    if not CONFIG.get("access_sync_enabled"):
        return {"ok": False, "reason": "disabled"}

    accdb = CONFIG.get("access_sync_path") or ""
    if not accdb:
        return {"ok": False, "reason": "未配置 access_sync_path"}
    # 相对路径解析到项目根目录，保证整个交付文件夹换位置后仍能同步
    accdb = str(resolve_path(accdb))

    sqlite_path = str(resolve_path(CONFIG.get("db_path", "data/app.db")))
    try:
        info = sync(sqlite_path, accdb)
    except Exception as exc:  # 兜底：绝不影响任务执行
        info = {"ok": False, "reason": "%s: %s" % (type(exc).__name__, exc)}

    if db is not None:
        try:
            if info.get("ok"):
                total_in = sum(info["inserted"].values())
                total_up = sum(info["updated"].values())
                if total_in or total_up:
                    db.log("access_sync",
                           "Access 归档库已同步：新增 %d 条 / 更新 %d 条" % (total_in, total_up),
                           {"inserted": info["inserted"], "updated": info["updated"]})
            else:
                db.log("access_sync_failed", "Access 同步未完成",
                       {"reason": str(info.get("reason") or info.get("errors"))[:300]})
        except Exception:
            pass
    return info
