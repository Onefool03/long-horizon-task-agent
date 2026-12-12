"""执行记录子系统：自动采集、规范化存储、人工标注与多维检索。

设计要点
--------
* execution_records 与 executions 一对一，机器事实（输入快照 / 输出 / 错误）与
  人工标注（重要部分总结 / 备注 / 标签）分列存储，互不覆盖。
* 输入快照在「执行实例创建时」固化，任务后续被编辑或删除都不影响历史记录。
* 每次状态流转调用 sync() 幂等重建，可随时用 sync_all() 回填历史数据。
* search_text 冗余列 + 可选 FTS5 提供关键词检索，LIKE 永远兜底（中文子串友好）。
* schema_version / extra_json 预留字段演进，新增维度只需加列或加关联表。
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, time as dtime
from typing import Any, Dict, List, Optional, Sequence

from .config import CONFIG
from .db import Database, get_db, new_id
from .timeutil import TZ, fmt, now, parse

RECORD_SCHEMA_VERSION = 1
SORT_FIELDS = {"scheduled_at", "started_at", "finished_at", "duration_ms", "status", "task_name", "updated_at"}
DATE_FIELDS = {"scheduled_at", "started_at", "finished_at", "created_at"}
DEFAULT_TAG_COLORS = ["#3b6cf6", "#18a058", "#d98a00", "#d03a3a", "#8b5cf6", "#0ea5e9", "#ec4899"]


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _loads(raw: Any, default: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return default


def _flatten(value: Any, limit: int = 4000) -> str:
    """把任意 JSON 结构摊成可检索纯文本，避免把结构化数据直接塞进 LIKE。"""
    parts: List[str] = []

    def walk(node: Any, depth: int = 0) -> None:
        if len(" ".join(parts)) > limit or depth > 6:
            return
        if isinstance(node, dict):
            for k, v in node.items():
                parts.append(str(k))
                walk(v, depth + 1)
        elif isinstance(node, (list, tuple)):
            for v in node:
                walk(v, depth + 1)
        elif node is not None:
            parts.append(str(node))

    walk(value)
    return " ".join(parts)[:limit]


def _split_error(raw: str) -> tuple[str, str]:
    text = (raw or "").strip()
    if ":" in text:
        head, tail = text.split(":", 1)
        if head and len(head) <= 40 and " " not in head and "/" not in head:
            return head.strip(), tail.strip()
    return "", text


def _normalize_bound(value: Optional[str], end: bool = False) -> Optional[str]:
    """支持 YYYY-MM-DD 与完整 ISO 时间；纯日期自动补齐当天起止时刻。"""
    if not value:
        return None
    text = value.strip()
    if len(text) == 10:
        d = date.fromisoformat(text)
        dt = datetime.combine(d, dtime(23, 59, 59) if end else dtime(0, 0, 0), tzinfo=TZ)
        return fmt(dt)
    return fmt(parse(text))


def _trigger_source(ex: dict) -> str:
    meta = _loads(ex.get("metadata_json"), {})
    if meta.get("manual"):
        return "manual"
    if meta.get("merged") or meta.get("late_seconds") is not None:
        return "misfire"
    if meta.get("restart"):
        return "restart"
    if meta.get("dedupe_test") or meta.get("restart_test"):
        return "test"
    return "schedule"


class ExecutionRecorder:
    """无状态轻量封装；每次 get_recorder() 新建实例，避免切换数据库后持旧连接。"""

    def __init__(self, db: Database):
        self.db = db

    # ------------------------------------------------------------------ 采集
    def _build_input(self, ex: dict, task: Optional[dict]) -> Dict[str, Any]:
        meta = _loads(ex.get("metadata_json"), {})
        snapshot: Dict[str, Any] = {}
        if task:
            snapshot = {
                "id": task.get("id"),
                "name": task.get("name"),
                "type": task.get("type"),
                "instruction": task.get("instruction", ""),
                "source_config": _loads(task.get("source_config"), {}),
                "time_of_day": task.get("time_of_day"),
                "repeat_type": task.get("repeat_type"),
                "weekdays": task.get("weekdays", ""),
                "month_day": task.get("month_day"),
                "start_date": task.get("start_date"),
                "end_date": task.get("end_date"),
                "timezone": task.get("timezone") or CONFIG.get("timezone"),
                "conversation_mode": task.get("conversation_mode"),
                "conversation_id": task.get("conversation_id"),
                "delivery": task.get("delivery"),
                "timeout_seconds": task.get("timeout_seconds"),
                "max_retries": task.get("max_retries"),
                "misfire_policy": task.get("misfire_policy"),
                "task_status": task.get("status"),
            }
        return {
            "schema_version": RECORD_SCHEMA_VERSION,
            "captured_at": fmt(now()),
            "task_snapshot": snapshot,
            "parameters": {
                "instruction": snapshot.get("instruction", ""),
                "source_config": snapshot.get("source_config", {}),
                "timeout_seconds": snapshot.get("timeout_seconds"),
                "max_retries": snapshot.get("max_retries"),
                "misfire_policy": snapshot.get("misfire_policy"),
            },
            "schedule": {
                "scheduled_at": ex.get("scheduled_at"),
                "attempt": ex.get("attempt"),
                "trigger_source": _trigger_source(ex),
                "timezone": CONFIG.get("timezone"),
                "metadata": meta,
            },
        }

    def _build_output(self, execution_id: str) -> Dict[str, Any]:
        results = self.db.query("SELECT * FROM results WHERE execution_id=?", (execution_id,))
        messages = self.db.query(
            "SELECT content FROM messages WHERE execution_id=? AND role='assistant' ORDER BY created_at LIMIT 1",
            (execution_id,),
        )
        sources = self.db.query(
            "SELECT kind,title,url,published_at FROM sources WHERE execution_id=? ORDER BY id",
            (execution_id,),
        )
        learning = self.db.query(
            "SELECT word,status,feedback FROM learning_records WHERE execution_id=? ORDER BY id",
            (execution_id,),
        )
        payload = _loads(results[0]["payload_json"], {}) if results else {}
        return {
            "result": payload,
            "message": messages[0]["content"] if messages else "",
            "sources": sources,
            "learning_records": learning,
            "counts": {
                "results": len(results),
                "sources": len(sources),
                "learning_records": len(learning),
            },
        }

    def _build_error(self, ex: dict) -> tuple[str, str, str]:
        raw = ex.get("error") or ""
        error_type, error_message = _split_error(raw)
        log = self.db.one(
            "SELECT traceback FROM error_logs WHERE execution_id=? ORDER BY id DESC LIMIT 1",
            (ex["id"],),
        )
        return error_type, error_message, (log or {}).get("traceback", "") or ""

    def _auto_summary(self, ex: dict, output: Dict[str, Any], error_message: str, task_name: str) -> str:
        status = ex.get("status")
        if status == "success":
            payload = output.get("result") or {}
            text = payload.get("summary") or (output.get("message") or "").strip() or payload.get("title") or ""
            if not text:
                text = f"{task_name} 执行成功，已归档 {output['counts']['sources']} 条来源"
        elif status == "failed":
            text = f"执行失败：{error_message or '未提供错误信息'}"
        else:
            text = f"{status}：{task_name} 计划于 {ex.get('scheduled_at')} 执行"
        return " ".join(str(text).split())[:300]

    # ------------------------------------------------------------------ 同步
    def sync(self, execution_id: str) -> Optional[dict]:
        """从 executions / results / messages / sources / error_logs 幂等重建一条记录。

        人工标注字段（summary / notes / 标签 / annotated_*）永不被覆盖；
        输入快照只在首次生成，保证「执行当时的参数」不被后续任务编辑污染。
        """
        ex = self.db.one("SELECT * FROM executions WHERE id=?", (execution_id,))
        if not ex:
            return None
        task = self.db.one("SELECT * FROM tasks WHERE id=?", (ex["task_id"],))
        existing = self.db.one("SELECT * FROM execution_records WHERE execution_id=?", (execution_id,))
        stamp = fmt(now())
        meta = _loads(ex.get("metadata_json"), {})

        if existing and (existing.get("input_json") or "{}") not in ("", "{}"):
            input_json, input_text = existing["input_json"], existing.get("input_text", "")
        else:
            input_payload = self._build_input(ex, task)
            input_json = _dumps(input_payload)
            input_text = _flatten(input_payload)

        output = self._build_output(execution_id)
        output_json = _dumps(output)
        output_text = " ".join(
            [
                str((output.get("result") or {}).get("title", "")),
                str((output.get("result") or {}).get("summary", "")),
                " ".join(str(t) for t in (output.get("result") or {}).get("tips", []) or []),
                output.get("message", ""),
                " ".join(str(s.get("title", "")) for s in output.get("sources", [])),
                " ".join(str(l.get("word", "")) for l in output.get("learning_records", [])),
            ]
        ).strip()[:8000]

        error_type, error_message, error_traceback = self._build_error(ex)
        task_name = meta.get("task_name") or (task or {}).get("name") or (existing or {}).get("task_name") or ""
        task_type = meta.get("task_type") or (task or {}).get("type") or (existing or {}).get("task_type") or ""
        auto_summary = self._auto_summary(ex, output, error_message, task_name)
        payload = output.get("result") or {}
        engine = str(payload.get("engine") or meta.get("engine") or "")
        counts = output.get("counts") or {}

        if existing:
            summary = auto_summary if existing.get("summary_source") == "auto" else existing.get("summary", "")
            summary_source = existing.get("summary_source", "auto")
            notes = existing.get("notes", "")
            annotated_at = existing.get("annotated_at")
            annotated_by = existing.get("annotated_by", "")
            created_at = existing["created_at"]
            record_id = existing["id"]
            schema_version = existing.get("schema_version", RECORD_SCHEMA_VERSION)
            extra_json = existing.get("extra_json", "{}")
        else:
            summary, summary_source, notes = auto_summary, "auto", ""
            annotated_at, annotated_by = None, ""
            created_at = stamp
            record_id = new_id("rec")
            schema_version = RECORD_SCHEMA_VERSION
            extra_json = "{}"

        tag_names = [r["name"] for r in self.db.query(
            """SELECT t.name FROM execution_record_tags rt JOIN record_tags t ON t.id=rt.tag_id
               WHERE rt.record_id=? ORDER BY t.name""",
            (record_id,),
        )]
        search_text = " ".join(
            str(p) for p in [
                task_name, task_type, ex.get("status"), _trigger_source(ex),
                input_text, output_text, error_type, error_message,
                auto_summary, summary, notes, ",".join(tag_names),
            ] if p
        )[:20000]

        data: Dict[str, Any] = {
            "id": record_id,
            "execution_id": execution_id,
            "task_id": ex["task_id"],
            "task_name": task_name,
            "task_type": task_type,
            "scheduled_at": ex["scheduled_at"],
            "started_at": ex.get("started_at"),
            "finished_at": ex.get("finished_at"),
            "duration_ms": ex.get("duration_ms"),
            "status": ex.get("status"),
            "attempt": ex.get("attempt"),
            "trigger_source": _trigger_source(ex),
            "conversation_id": ex.get("conversation_id"),
            "input_json": input_json,
            "input_text": input_text,
            "output_json": output_json,
            "output_text": output_text,
            "error_type": error_type,
            "error_message": error_message,
            "error_traceback": error_traceback,
            "engine": engine,
            "source_count": counts.get("sources", 0),
            "result_count": counts.get("results", 0),
            "learning_count": counts.get("learning_records", 0),
            "auto_summary": auto_summary,
            "summary": summary,
            "summary_source": summary_source,
            "notes": notes,
            "search_text": search_text,
            "schema_version": schema_version,
            "extra_json": extra_json,
            "created_at": created_at,
            "updated_at": stamp,
            "annotated_at": annotated_at,
            "annotated_by": annotated_by,
        }
        columns = list(data.keys())
        updates = [c for c in columns if c not in {"id", "execution_id", "created_at"}]
        sql = (
            f"INSERT INTO execution_records ({','.join(columns)}) "
            f"VALUES ({','.join('?' for _ in columns)}) "
            f"ON CONFLICT(execution_id) DO UPDATE SET "
            + ",".join(f"{c}=excluded.{c}" for c in updates)
        )
        with self.db.transaction():
            # 事务内重读人工标注：整个事务持有数据库锁，
            # 避免「sync 读到旧标注 → 并发编辑 → sync 覆盖人工编辑」的竞态。
            fresh = self.db.one(
                "SELECT * FROM execution_records WHERE execution_id=?", (execution_id,)
            )
            if fresh:
                record_id = fresh["id"]
                data["id"] = record_id
                data["created_at"] = fresh["created_at"]
                data["schema_version"] = fresh["schema_version"]
                data["extra_json"] = fresh["extra_json"]
                data["annotated_at"] = fresh["annotated_at"]
                data["annotated_by"] = fresh["annotated_by"]
                data["summary_source"] = fresh["summary_source"]
                data["summary"] = auto_summary if fresh["summary_source"] == "auto" else fresh["summary"]
                data["notes"] = fresh["notes"]
                tag_names = [r["name"] for r in self.db.query(
                    """SELECT t.name FROM execution_record_tags rt JOIN record_tags t ON t.id=rt.tag_id
                       WHERE rt.record_id=? ORDER BY t.name""", (record_id,))]
                search_text = " ".join(
                    str(p) for p in [
                        task_name, task_type, ex.get("status"), _trigger_source(ex),
                        input_text, output_text, error_type, error_message,
                        auto_summary, data["summary"], data["notes"], ",".join(tag_names),
                    ] if p
                )[:20000]
                data["search_text"] = search_text
            self.db.execute(sql, tuple(data.values()))
            self._sync_fts(record_id, search_text)
        return self.get_record(record_id)

    def sync_all(self) -> int:
        """回填全部历史执行实例，返回处理条数。"""
        rows = self.db.query("SELECT id FROM executions ORDER BY scheduled_at, id")
        for row in rows:
            self.sync(row["id"])
        return len(rows)

    def _sync_fts(self, record_id: str, content: str) -> None:
        if not self.db.fts_enabled:
            return
        try:
            self.db.execute("DELETE FROM execution_record_fts WHERE record_id=?", (record_id,))
            self.db.execute(
                "INSERT INTO execution_record_fts(record_id,content) VALUES(?,?)",
                (record_id, content),
            )
        except sqlite3.OperationalError:
            self.db.fts_enabled = False

    # ------------------------------------------------------------------ 标注
    def _ensure_tags(self, names: Sequence[str]) -> Dict[str, str]:
        clean: List[str] = []
        for raw in names:
            name = str(raw).strip()
            if not name or len(name) > 32 or name in clean:
                continue
            clean.append(name)
        stamp = fmt(now())
        result: Dict[str, str] = {}
        for name in clean:
            row = self.db.one("SELECT id FROM record_tags WHERE name=?", (name,))
            if row:
                result[name] = row["id"]
                continue
            tag_id = new_id("tag")
            color = DEFAULT_TAG_COLORS[sum(ord(c) for c in name) % len(DEFAULT_TAG_COLORS)]
            self.db.execute(
                "INSERT INTO record_tags(id,name,color,description,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                (tag_id, name, color, "", stamp, stamp),
            )
            result[name] = tag_id
        return result

    def create_tag(self, name: str, color: str = "", description: str = "") -> dict:
        name = str(name).strip()
        if not name or len(name) > 32:
            raise ValueError("标签名不能为空且不超过 32 个字符")
        stamp = fmt(now())
        row = self.db.one("SELECT * FROM record_tags WHERE name=?", (name,))
        if row:
            return row
        tag_id = new_id("tag")
        self.db.execute(
            "INSERT INTO record_tags(id,name,color,description,created_at,updated_at) VALUES(?,?,?,?,?,?)",
            (tag_id, name, color or DEFAULT_TAG_COLORS[sum(ord(c) for c in name) % len(DEFAULT_TAG_COLORS)],
             description, stamp, stamp),
        )
        return self.db.one("SELECT * FROM record_tags WHERE id=?", (tag_id,))

    def set_annotation(
        self,
        record_id: str,
        *,
        summary: Optional[str] = None,
        notes: Optional[str] = None,
        tags: Optional[List[str]] = None,
        add_tags: Optional[List[str]] = None,
        remove_tags: Optional[List[str]] = None,
        operator: str = "user",
    ) -> dict:
        """编辑重要部分总结 / 备注 / 标签；每次变更写入审计历史。"""
        row = self.db.one("SELECT * FROM execution_records WHERE id=?", (record_id,))
        if not row:
            raise KeyError("执行记录不存在")
        stamp = fmt(now())
        changes: List[tuple[str, str, str]] = []
        if summary is not None and summary != row["summary"]:
            changes.append(("summary", row["summary"] or "", summary))
        if notes is not None and notes != row["notes"]:
            changes.append(("notes", row["notes"] or "", notes))

        with self.db.transaction():
            for field, old, new in changes:
                self.db.execute(
                    """INSERT INTO record_annotation_history(record_id,field,old_value,new_value,operator,created_at)
                       VALUES(?,?,?,?,?,?)""",
                    (record_id, field, old, new, operator or "user", stamp),
                )
                self.db.execute(
                    f"UPDATE execution_records SET {field}=?, annotated_at=?, annotated_by=?, updated_at=? WHERE id=?",
                    (new, stamp, operator or "user", stamp, record_id),
                )
            if summary is not None:
                self.db.execute(
                    "UPDATE execution_records SET summary_source='manual', updated_at=? WHERE id=?",
                    (stamp, record_id),
                )

            if tags is not None:
                old_tags = [r["name"] for r in self.db.query(
                    """SELECT t.name FROM execution_record_tags rt JOIN record_tags t ON t.id=rt.tag_id
                       WHERE rt.record_id=? ORDER BY t.name""", (record_id,))]
                wanted = self._ensure_tags(tags[:20])
                self.db.execute("DELETE FROM execution_record_tags WHERE record_id=?", (record_id,))
                for name, tag_id in wanted.items():
                    self.db.execute(
                        "INSERT OR IGNORE INTO execution_record_tags(record_id,tag_id,created_at) VALUES(?,?,?)",
                        (record_id, tag_id, stamp),
                    )
                if sorted(old_tags) != sorted(wanted.keys()):
                    self.db.execute(
                        """INSERT INTO record_annotation_history(record_id,field,old_value,new_value,operator,created_at)
                           VALUES(?,?,?,?,?,?)""",
                        (record_id, "tags", ",".join(old_tags), ",".join(wanted.keys()), operator or "user", stamp),
                    )
            else:
                if add_tags:
                    for name, tag_id in self._ensure_tags(add_tags[:20]).items():
                        self.db.execute(
                            "INSERT OR IGNORE INTO execution_record_tags(record_id,tag_id,created_at) VALUES(?,?,?)",
                            (record_id, tag_id, stamp),
                        )
                if remove_tags:
                    names = [str(n).strip() for n in remove_tags if str(n).strip()]
                    for name in names:
                        self.db.execute(
                            """DELETE FROM execution_record_tags WHERE record_id=? AND tag_id IN
                               (SELECT id FROM record_tags WHERE name=?)""",
                            (record_id, name),
                        )
                if add_tags or remove_tags:
                    current = [r["name"] for r in self.db.query(
                        """SELECT t.name FROM execution_record_tags rt JOIN record_tags t ON t.id=rt.tag_id
                           WHERE rt.record_id=? ORDER BY t.name""", (record_id,))]
                    self.db.execute(
                        """INSERT INTO record_annotation_history(record_id,field,old_value,new_value,operator,created_at)
                           VALUES(?,?,?,?,?,?)""",
                        (record_id, "tags", "", ",".join(current), operator or "user", stamp),
                    )
            if tags is not None or add_tags or remove_tags:
                self.db.execute(
                    "UPDATE execution_records SET annotated_at=?, annotated_by=?, updated_at=? WHERE id=?",
                    (stamp, operator or "user", stamp, record_id),
                )
            self._refresh_search_text(record_id)

        return self.get_record(record_id)

    def _refresh_search_text(self, record_id: str) -> None:
        row = self.db.one("SELECT * FROM execution_records WHERE id=?", (record_id,))
        if not row:
            return
        tag_names = [r["name"] for r in self.db.query(
            """SELECT t.name FROM execution_record_tags rt JOIN record_tags t ON t.id=rt.tag_id
               WHERE rt.record_id=? ORDER BY t.name""", (record_id,))]
        text = " ".join(
            str(p) for p in [
                row["task_name"], row["task_type"], row["status"], row["trigger_source"],
                row["input_text"], row["output_text"], row["error_type"], row["error_message"],
                row["auto_summary"], row["summary"], row["notes"], ",".join(tag_names),
            ] if p
        )[:20000]
        self.db.execute(
            "UPDATE execution_records SET search_text=?, updated_at=? WHERE id=?",
            (text, fmt(now()), record_id),
        )
        self._sync_fts(record_id, text)

    # ------------------------------------------------------------------ 检索
    def _where(
        self,
        *,
        q: str,
        task_id: str,
        task_type: str,
        status: str,
        tags: str,
        tag_mode: str,
        date_from: str,
        date_to: str,
        date_field: str,
        execution_id: str,
        has_summary: Optional[bool],
        has_notes: Optional[bool],
        summary_source: str,
    ) -> tuple[str, List[Any]]:
        clauses: List[str] = ["1=1"]
        params: List[Any] = []

        if task_id:
            clauses.append("r.task_id=?")
            params.append(task_id)
        if task_type:
            clauses.append("r.task_type=?")
            params.append(task_type)
        if execution_id:
            clauses.append("r.execution_id=?")
            params.append(execution_id)
        if status:
            values = [s.strip() for s in status.split(",") if s.strip()]
            if values:
                clauses.append(f"r.status IN ({','.join('?' for _ in values)})")
                params.extend(values)
        if date_field not in DATE_FIELDS:
            date_field = "scheduled_at"
        start = _normalize_bound(date_from, end=False)
        end = _normalize_bound(date_to, end=True)
        if start:
            clauses.append(f"r.{date_field} >= ?")
            params.append(start)
        if end:
            clauses.append(f"r.{date_field} <= ?")
            params.append(end)
        if has_summary is True:
            clauses.append("r.summary <> ''")
        elif has_summary is False:
            clauses.append("r.summary = ''")
        if has_notes is True:
            clauses.append("r.notes <> ''")
        elif has_notes is False:
            clauses.append("r.notes = ''")
        if summary_source in {"auto", "manual"}:
            clauses.append("r.summary_source=?")
            params.append(summary_source)

        if tags:
            names = [t.strip() for t in tags.split(",") if t.strip()]
            if names:
                placeholders = ",".join("?" for _ in names)
                if tag_mode == "all":
                    clauses.append(
                        f"(SELECT COUNT(DISTINCT t.name) FROM execution_record_tags rt "
                        f"JOIN record_tags t ON t.id=rt.tag_id WHERE rt.record_id=r.id "
                        f"AND t.name IN ({placeholders})) = ?"
                    )
                    params.extend(names + [len(names)])
                else:
                    clauses.append(
                        f"EXISTS (SELECT 1 FROM execution_record_tags rt "
                        f"JOIN record_tags t ON t.id=rt.tag_id WHERE rt.record_id=r.id "
                        f"AND t.name IN ({placeholders}))"
                    )
                    params.extend(names)

        terms = [t for t in str(q or "").split() if t][:5]
        for term in terms:
            like = f"%{term}%"
            if self.db.fts_enabled and len(term) >= 3:
                phrase = '"' + term.replace('"', '""') + '"'
                clauses.append(
                    "(r.search_text LIKE ? OR r.id IN "
                    "(SELECT record_id FROM execution_record_fts WHERE execution_record_fts MATCH ?))"
                )
                params.extend([like, phrase])
            else:
                clauses.append("r.search_text LIKE ?")
                params.append(like)
        return " AND ".join(clauses), params

    def list_records(
        self,
        *,
        q: str = "",
        task_id: str = "",
        task_type: str = "",
        status: str = "",
        tags: str = "",
        tag_mode: str = "any",
        date_from: str = "",
        date_to: str = "",
        date_field: str = "scheduled_at",
        execution_id: str = "",
        has_summary: Optional[bool] = None,
        has_notes: Optional[bool] = None,
        summary_source: str = "",
        sort: str = "scheduled_at",
        order: str = "desc",
        limit: int = 50,
        offset: int = 0,
    ) -> Dict[str, Any]:
        if sort not in SORT_FIELDS:
            sort = "scheduled_at"
        order_sql = "ASC" if str(order).lower() == "asc" else "DESC"
        limit = max(1, min(int(limit or 50), 500))
        offset = max(0, int(offset or 0))
        where, params = self._where(
            q=q, task_id=task_id, task_type=task_type, status=status, tags=tags,
            tag_mode=tag_mode, date_from=date_from, date_to=date_to, date_field=date_field,
            execution_id=execution_id, has_summary=has_summary, has_notes=has_notes,
            summary_source=summary_source,
        )
        total = self.db.one(f"SELECT COUNT(*) c FROM execution_records r WHERE {where}", params)["c"]
        rows = self.db.query(
            f"""SELECT r.*,
                       (SELECT GROUP_CONCAT(t.name, ',') FROM execution_record_tags rt
                          JOIN record_tags t ON t.id=rt.tag_id WHERE rt.record_id=r.id) AS tag_names
                FROM execution_records r WHERE {where}
                ORDER BY r.{sort} {order_sql}, r.id {order_sql} LIMIT ? OFFSET ?""",
            params + [limit, offset],
        )
        for row in rows:
            row["tags"] = [t for t in (row.pop("tag_names") or "").split(",") if t]
        return {
            "items": rows,
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(rows) < total,
            "query": {
                "q": q, "task_id": task_id, "task_type": task_type, "status": status,
                "tags": tags, "tag_mode": tag_mode, "date_from": date_from, "date_to": date_to,
                "date_field": date_field, "sort": sort, "order": order_sql.lower(),
                "summary_source": summary_source, "fts_enabled": bool(self.db.fts_enabled),
            },
        }

    def get_record(self, record_id: str, *, by_execution: bool = False) -> Optional[dict]:
        key = "execution_id" if by_execution else "id"
        row = self.db.one(f"SELECT * FROM v_execution_record_detail WHERE {key}=?", (record_id,))
        if not row:
            return None
        for field in ("input_json", "output_json", "extra_json"):
            row[field.replace("_json", "")] = _loads(row.pop(field), {})
        row["tags"] = [t for t in (row.pop("tag_names") or "").split(",") if t]
        row["tag_count"] = len(row["tags"])
        row["history"] = self.db.query(
            "SELECT * FROM record_annotation_history WHERE record_id=? ORDER BY id DESC LIMIT 50",
            (row["id"],),
        )
        return row

    def tags(self) -> List[dict]:
        return self.db.query(
            """SELECT t.*, COUNT(rt.record_id) AS usage_count FROM record_tags t
               LEFT JOIN execution_record_tags rt ON rt.tag_id=t.id
               GROUP BY t.id ORDER BY usage_count DESC, t.name"""
        )

    def facets(self) -> Dict[str, Any]:
        def group(field: str) -> List[dict]:
            return self.db.query(
                f"SELECT {field} AS value, COUNT(*) AS count FROM execution_records "
                f"GROUP BY {field} ORDER BY count DESC"
            )

        return {
            "total": self.db.one("SELECT COUNT(*) c FROM execution_records")["c"],
            "by_status": group("status"),
            "by_task_type": group("task_type"),
            "by_trigger_source": group("trigger_source"),
            "by_tag": self.db.query(
                """SELECT t.name AS value, t.color, COUNT(rt.record_id) AS count FROM record_tags t
                   LEFT JOIN execution_record_tags rt ON rt.tag_id=t.id
                   GROUP BY t.id HAVING count > 0 ORDER BY count DESC"""
            ),
            "annotated": self.db.one("SELECT COUNT(*) c FROM execution_records WHERE summary_source='manual'")["c"],
            "with_notes": self.db.one("SELECT COUNT(*) c FROM execution_records WHERE notes <> ''")["c"],
            "date_range": self.db.one(
                "SELECT MIN(scheduled_at) AS earliest, MAX(scheduled_at) AS latest FROM execution_records"
            ),
        }

    def stats(self) -> Dict[str, Any]:
        total_exec = self.db.one("SELECT COUNT(*) c FROM executions")["c"]
        total_rec = self.db.one("SELECT COUNT(*) c FROM execution_records")["c"]
        with_input = self.db.one("SELECT COUNT(*) c FROM execution_records WHERE input_json <> '{}'")["c"]
        with_output = self.db.one("SELECT COUNT(*) c FROM execution_records WHERE output_json <> '{}'")["c"]
        with_error = self.db.one("SELECT COUNT(*) c FROM execution_records WHERE error_message <> ''")["c"]
        failed = self.db.one("SELECT COUNT(*) c FROM execution_records WHERE status='failed'")["c"]
        failed_with_error = self.db.one(
            "SELECT COUNT(*) c FROM execution_records WHERE status='failed' AND error_message <> ''"
        )["c"]
        return {
            "total_executions": total_exec,
            "total_records": total_rec,
            "coverage": round(total_rec / total_exec, 4) if total_exec else 0,
            "input_captured": with_input,
            "output_captured": with_output,
            # 含重试中间态 / 恢复标记等所有带错误信息的记录
            "error_captured": with_error,
            "failed_records": failed,
            "failed_with_error": failed_with_error,
            # 口径：最终失败记录中成功采集到错误信息的比例，恒 <= 100%
            "error_capture_rate": round(failed_with_error / failed, 4) if failed else None,
            "fts_enabled": bool(self.db.fts_enabled),
            "schema_version": RECORD_SCHEMA_VERSION,
        }

    def export_rows(self, **filters) -> List[dict]:
        filters.pop("limit", None)
        data = self.list_records(limit=500, offset=0, **filters)
        rows = data["items"]
        if data["has_more"]:
            data = self.list_records(limit=500, offset=500, **filters)
            rows += data["items"]
        return rows


def get_recorder(db: Optional[Database] = None) -> ExecutionRecorder:
    return ExecutionRecorder(db or get_db())
