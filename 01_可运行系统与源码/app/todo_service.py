"""每日待办提醒的交互状态：把技能采集结果落为可勾选事项，并持久化完成状态。"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Optional

from .db import Database, new_id
from .timeutil import fmt, now

APP_LABELS = {"wechat": "微信", "dingtalk": "钉钉", "qq": "QQ"}


def _source_key(item: Dict[str, Any], index: int) -> str:
    app = str(item.get("app") or "unknown").strip().lower()
    source_id = str(item.get("message_id") or item.get("id") or "").strip()
    if source_id:
        return f"{app}:{source_id}"
    raw = "|".join(str(item.get(k, "")) for k in ("app", "sender", "timestamp", "content", "deadline"))
    return f"{app}:sha1:{hashlib.sha1(f'{raw}|{index}'.encode('utf-8')).hexdigest()[:20]}"


def ingest_todo_result(db: Database, task: dict, execution_id: str, data: Dict[str, Any], stamp: str) -> int:
    """写入/刷新本次执行发现的待办；同一条源消息的已完成状态跨执行保留。"""
    count = 0
    for index, item in enumerate(data.get("items") or []):
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        app = str(item.get("app") or "unknown").strip().lower()
        label = str(item.get("app_label") or APP_LABELS.get(app, app))
        due = str(item.get("deadline") or item.get("due") or "").strip()
        db.execute(
            """INSERT INTO todo_items
                   (id,task_id,execution_id,source_key,app,app_label,account,scope,sender,message_timestamp,
                    kind,content,due,status,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,'pending',?,?)
               ON CONFLICT(task_id,source_key) DO UPDATE SET
                    execution_id=excluded.execution_id, app=excluded.app, app_label=excluded.app_label,
                    account=excluded.account, scope=excluded.scope, sender=excluded.sender,
                    message_timestamp=excluded.message_timestamp, kind=excluded.kind,
                    content=excluded.content, due=excluded.due, updated_at=excluded.updated_at""",
            (
                new_id("todo"), task["id"], execution_id, _source_key(item, index), app, label,
                str(item.get("account") or ""), str(item.get("scope") or ""), str(item.get("sender") or ""),
                str(item.get("timestamp") or ""), str(item.get("kind") or "todo"), content, due, stamp, stamp,
            ),
        )
        count += 1
    return count


def _serialize(row: Dict[str, Any], latest_id: str) -> Dict[str, Any]:
    item = {k: row.get(k) for k in (
        "id", "task_id", "execution_id", "app", "app_label", "account", "scope", "sender",
        "message_timestamp", "kind", "content", "due", "status", "created_at", "updated_at",
    )}
    item["is_current_scan"] = row.get("execution_id") == latest_id
    item["done"] = row.get("status") == "done"
    return item


def get_todo_board(db: Database, task_id: str) -> Optional[Dict[str, Any]]:
    task = db.one("SELECT id,name,type,time_of_day,repeat_type,status,next_run_at,last_run_at,last_status FROM tasks WHERE id=?", (task_id,))
    if not task or task.get("type") != "todo":
        return None
    latest = db.one(
        """SELECT e.id,e.scheduled_at,e.started_at,e.finished_at,e.result_json
           FROM executions e JOIN results r ON r.execution_id=e.id AND r.result_type='todo'
           WHERE e.task_id=? AND e.status='success' AND e.result_json IS NOT NULL
           ORDER BY e.finished_at DESC, e.scheduled_at DESC LIMIT 1""",
        (task_id,),
    )
    payload: Dict[str, Any] = {}
    data: Dict[str, Any] = {}
    if latest:
        try:
            payload = json.loads(latest.get("result_json") or "{}")
            data = payload.get("data") or {}
        except (json.JSONDecodeError, TypeError, AttributeError):
            payload, data = {}, {}
    rows = db.query(
        """SELECT * FROM todo_items WHERE task_id=?
           ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END,
                    CASE WHEN message_timestamp='' THEN 1 ELSE 0 END,
                    message_timestamp DESC, created_at DESC, id""",
        (task_id,),
    )
    latest_id = latest["id"] if latest else ""
    items = [_serialize(row, latest_id) for row in rows]
    latest_status = db.one("SELECT status,error,finished_at FROM executions WHERE task_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1", (task_id,))
    counts = {
        "total": len(items),
        "pending": sum(1 for item in items if item["status"] == "pending"),
        "done": sum(1 for item in items if item["status"] == "done"),
        "new": sum((1 for item in items if item["execution_id"] == latest_id), 0),
        "carried_over": sum((1 for item in items if item["status"] == "pending" and item["execution_id"] != latest_id), 0),
    }
    channels: List[Dict[str, Any]] = data.get("channels") or []
    for ch in channels:
        app = ch.get("app", "")
        ch["label"] = APP_LABELS.get(app, app)
        ch["todo_count"] = sum((1 for item in items if item["app"] == app and item["status"] == "pending"), 0)
        ch["total_count"] = sum((1 for item in items if item["app"] == app), 0)
    return {
        "task": task,
        "latest_execution": {
            "id": latest["id"], "scheduled_at": latest["scheduled_at"], "started_at": latest.get("started_at"),
            "finished_at": latest.get("finished_at"),
        } if latest else None,
        "latest_attempt": latest_status,
        "reminder_date": data.get("reminder_date") or (latest["scheduled_at"][:10] if latest else ""),
        "scanned_at": data.get("reviewed_at") or (latest.get("finished_at") if latest else ""),
        "collection_status": data.get("collection_status") or ("not_run" if not latest else "ok"),
        "skill": data.get("skill") or "wechat-conversation-review",
        "data_origin": data.get("data_origin") or "dsh_skill_export",
        "data_age_seconds": data.get("data_age_seconds"),
        "stale_after_seconds": data.get("stale_after_seconds"),
        "channels": channels,
        "items": items,
        "counts": counts,
        "warnings": payload.get("missing_fields") or [],
        "generated_at": fmt(now()),
    }


def set_todo_done(db: Database, todo_id: str, done: bool) -> Optional[Dict[str, Any]]:
    row = db.one("SELECT * FROM todo_items WHERE id=?", (todo_id,))
    if not row:
        return None
    stamp = fmt(now())
    db.execute(
        "UPDATE todo_items SET status=?, updated_at=? WHERE id=?",
        ("done" if done else "pending", stamp, todo_id),
    )
    updated = db.one("SELECT * FROM todo_items WHERE id=?", (todo_id,))
    return _serialize(updated, latest_todo_execution_id(db, row["task_id"]))


def latest_todo_execution_id(db: Database, task_id: str) -> str:
    row = db.one(
        "SELECT e.id FROM executions e JOIN results r ON r.execution_id=e.id AND r.result_type='todo' WHERE e.task_id=? AND e.status='success' ORDER BY e.finished_at DESC LIMIT 1",
        (task_id,),
    )
    return row["id"] if row else ""
