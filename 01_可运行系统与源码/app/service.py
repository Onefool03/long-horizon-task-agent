"""任务管理业务层：创建、编辑、启停、删除与手动触发。"""
from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from .config import CONFIG
from .db import Database, new_id
from .records import get_recorder
from .templates import template_for
from .timeutil import compute_next_run, fmt, now, parse


def _sync_record(db: Database, execution_id: str, stage: str) -> None:
    """记录同步失败不影响主业务链路，只留可核查日志。"""
    try:
        get_recorder(db).sync(execution_id)
    except Exception as exc:  # pragma: no cover - 防御性分支
        db.log(
            "record_error",
            f"执行记录同步失败（{stage}）",
            {"execution_id": execution_id, "error": f"{type(exc).__name__}: {exc}"},
            fmt(now()),
        )


def _json(value: Any, default: Dict[str, Any]) -> Dict[str, Any]:
    if isinstance(value, dict):
        return value
    if not value:
        return dict(default)
    return json.loads(value)


def normalize_task_payload(payload: Dict[str, Any], existing: Optional[dict] = None) -> Dict[str, Any]:
    """校验并补齐任务字段；返回可直接写库的字典片段。"""
    task_type = payload.get("type") or (existing or {}).get("type")
    if not task_type:
        raise ValueError("任务类型不能为空")
    tpl = template_for(task_type)

    result: Dict[str, Any] = {
        "name": str(payload.get("name") or (existing or {}).get("name") or "").strip(),
        "type": task_type,
        "instruction": str(payload.get("instruction") or (existing or {}).get("instruction") or tpl["default_instruction"]),
        "time_of_day": str(payload.get("time_of_day") or (existing or {}).get("time_of_day") or tpl["default_time"]),
        "repeat_type": str(payload.get("repeat_type") or (existing or {}).get("repeat_type") or "daily"),
        "weekdays": str(payload.get("weekdays") if "weekdays" in payload else (existing or {}).get("weekdays") or ""),
        "month_day": int(payload.get("month_day") if payload.get("month_day") not in (None, "") else (existing or {}).get("month_day") or 1),
        "start_date": str(payload.get("start_date") or (existing or {}).get("start_date") or date.today().isoformat()),
        "end_date": str(payload.get("end_date") or (existing or {}).get("end_date") or date.today().isoformat()),
        "timezone": str(payload.get("timezone") or (existing or {}).get("timezone") or CONFIG["timezone"]),
        "conversation_mode": str(payload.get("conversation_mode") or (existing or {}).get("conversation_mode") or "fixed"),
        "conversation_id": payload.get("conversation_id") if "conversation_id" in payload else (existing or {}).get("conversation_id"),
        "delivery": str(payload.get("delivery") or (existing or {}).get("delivery") or "conversation"),
        "timeout_seconds": int(payload.get("timeout_seconds") if payload.get("timeout_seconds") not in (None, "") else (existing or {}).get("timeout_seconds") or 30),
        "max_retries": int(payload.get("max_retries") if payload.get("max_retries") not in (None, "") else (existing or {}).get("max_retries") or 2),
        "misfire_policy": str(payload.get("misfire_policy") or (existing or {}).get("misfire_policy") or "skip"),
    }

    if not result["name"]:
        raise ValueError("任务名称不能为空")
    if result["repeat_type"] not in {"once", "hourly", "daily", "weekly", "monthly"}:
        raise ValueError("repeat_type 必须为 once/hourly/daily/weekly/monthly")
    if result["conversation_mode"] not in {"fixed", "new"}:
        raise ValueError("conversation_mode 必须为 fixed/new")
    if result["misfire_policy"] not in {"skip", "merge", "manual"}:
        raise ValueError("misfire_policy 必须为 skip/merge/manual")
    if result["timeout_seconds"] <= 0 or result["max_retries"] < 0:
        raise ValueError("超时时间与重试次数不合法")
    try:
        start = date.fromisoformat(result["start_date"])
        end = date.fromisoformat(result["end_date"])
        datetime.strptime(result["time_of_day"], "%H:%M")
    except (ValueError, TypeError) as exc:
        raise ValueError("日期或执行时刻格式不合法（应为 YYYY-MM-DD / HH:MM）") from exc
    if start > end:
        raise ValueError("开始日期不能晚于结束日期")
    if result["repeat_type"] == "monthly" and not 1 <= result["month_day"] <= 31:
        raise ValueError("month_day 必须在 1~31 之间")

    source_default = tpl.get("default_source_config", {})
    source_cfg = _json(payload.get("source_config") if "source_config" in payload else (existing or {}).get("source_config"), source_default)
    merged_source = dict(source_default)
    merged_source.update(source_cfg)
    if task_type == "exchange":
        # 人民币基准固定不可变：即使外部请求传入其他 base，也强制回写 CNY
        merged_source["base"] = "CNY"
    if task_type == "sports":
        # 仅允许已接入真实接口的联赛，非法值过滤后回退默认列表
        valid_leagues = ("eng.1", "esp.1", "nba", "chn.1")
        raw_leagues = merged_source.get("leagues")
        if isinstance(raw_leagues, str):
            raw_leagues = [s.strip() for s in raw_leagues.replace("，", ",").split(",") if s.strip()]
        leagues = [str(c).strip().lower() for c in (raw_leagues or []) if str(c).strip().lower() in valid_leagues]
        merged_source["leagues"] = list(dict.fromkeys(leagues)) or list(valid_leagues)
    result["source_config"] = json.dumps(merged_source, ensure_ascii=False)
    if result["conversation_mode"] == "new":
        result["conversation_id"] = None
    return result


def task_to_dict(row: dict) -> Dict[str, Any]:
    item = dict(row)
    try:
        item["source_config"] = json.loads(item.get("source_config") or "{}")
    except json.JSONDecodeError:
        item["source_config"] = {}
    return item


def list_tasks(db: Database, include_deleted: bool = False) -> List[Dict[str, Any]]:
    sql = "SELECT * FROM tasks"
    if not include_deleted:
        sql += " WHERE status <> 'deleted'"
    sql += " ORDER BY CASE WHEN next_run_at IS NULL THEN 1 ELSE 0 END, next_run_at, created_at"
    return [task_to_dict(r) for r in db.query(sql)]


def get_task(db: Database, task_id: str) -> Optional[Dict[str, Any]]:
    row = db.one("SELECT * FROM tasks WHERE id = ?", (task_id,))
    return task_to_dict(row) if row else None


def create_task(db: Database, payload: Dict[str, Any], status: str = "enabled") -> Dict[str, Any]:
    data = normalize_task_payload(payload)
    task_id = new_id("task")
    stamp = fmt(now())
    data.update({"id": task_id, "status": status, "created_at": stamp, "updated_at": stamp})
    next_run = compute_next_run(data, now()) if status == "enabled" else None
    data["next_run_at"] = fmt(next_run) if next_run else None

    if data["conversation_mode"] == "fixed" and not data.get("conversation_id"):
        conv_id = new_id("conv")
        db.execute(
            "INSERT INTO conversations(id,title,mode,created_at,summary) VALUES(?,?,?,?,?)",
            (conv_id, f"固定对话-{data['name']}", "fixed", stamp, ""),
        )
        data["conversation_id"] = conv_id

    columns = ",".join(data.keys())
    placeholders = ",".join("?" for _ in data)
    db.execute(f"INSERT INTO tasks({columns}) VALUES({placeholders})", tuple(data.values()))
    db.log("task", f"创建任务 {data['name']}", {"task_id": task_id, "status": status}, stamp)
    return get_task(db, task_id)


def update_task(db: Database, task_id: str, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    existing = db.one("SELECT * FROM tasks WHERE id = ?", (task_id,))
    if not existing:
        return None
    data = normalize_task_payload(payload, existing)
    schedule_keys = {"time_of_day", "repeat_type", "weekdays", "month_day", "start_date", "end_date"}
    schedule_changed = any(k in payload for k in schedule_keys)
    if existing.get("status") in {"deleted", "ended"}:
        data["next_run_at"] = None
    elif schedule_changed or existing.get("next_run_at") is None:
        next_run = compute_next_run(data, now())
        data["next_run_at"] = fmt(next_run) if next_run else None
    data["updated_at"] = fmt(now())
    sets = ",".join(f"{k}=?" for k in data)
    db.execute(f"UPDATE tasks SET {sets} WHERE id=?", (*data.values(), task_id))
    return get_task(db, task_id)


def set_task_status(db: Database, task_id: str, status: str) -> Optional[Dict[str, Any]]:
    if status not in {"enabled", "disabled", "deleted", "ended"}:
        raise ValueError("不支持的任务状态")
    task = db.one("SELECT * FROM tasks WHERE id = ?", (task_id,))
    if not task:
        return None
    stamp = fmt(now())
    if status == "deleted":
        affected = db.query("SELECT id FROM executions WHERE task_id=? AND status='queued'", (task_id,))
        db.execute(
            "UPDATE tasks SET status='deleted', next_run_at=NULL, updated_at=? WHERE id=?",
            (stamp, task_id),
        )
        db.execute(
            "UPDATE executions SET status='failed', error='任务已删除，取消排队执行', finished_at=?, updated_at=? WHERE task_id=? AND status='queued'",
            (stamp, stamp, task_id),
        )
        for row in affected:
            _sync_record(db, row["id"], "task_deleted")
    elif status == "enabled":
        next_run = compute_next_run(task, now())
        db.execute(
            "UPDATE tasks SET status='enabled', next_run_at=?, updated_at=? WHERE id=?",
            (fmt(next_run) if next_run else None, stamp, task_id),
        )
    else:
        db.execute("UPDATE tasks SET status=?, next_run_at=NULL, updated_at=? WHERE id=?", (status, stamp, task_id))
    db.log("task", f"任务状态变更为 {status}", {"task_id": task_id, "status": status}, stamp)
    return get_task(db, task_id)


def manual_run(db: Database, task_id: str, scheduled_at: Optional[str] = None) -> Dict[str, Any]:
    task = db.one("SELECT * FROM tasks WHERE id = ?", (task_id,))
    if not task:
        raise ValueError("任务不存在")
    if task["status"] in {"deleted", "ended"}:
        raise ValueError("任务已删除或已结束，不能手动触发")
    stamp_at = scheduled_at or fmt(now())
    existing = db.one(
        "SELECT * FROM executions WHERE task_id=? AND scheduled_at=?", (task_id, stamp_at)
    )
    if existing:
        return dict(existing)
    stamp = fmt(now())
    ex_id = new_id("exec")
    db.execute(
        """INSERT INTO executions(id,task_id,scheduled_at,status,attempt,conversation_id,created_at,updated_at,metadata_json)
           VALUES(?,?,?,?,?,?,?,?,?)""",
        (
            ex_id,
            task_id,
            stamp_at,
            "queued",
            1,
            task.get("conversation_id") if task["conversation_mode"] == "fixed" else None,
            stamp,
            stamp,
            json.dumps({"manual": True, "task_name": task["name"], "task_type": task["type"]}, ensure_ascii=False),
        ),
    )
    db.log("manual", f"手动触发任务 {task['name']}", {"task_id": task_id, "execution_id": ex_id}, stamp)
    _sync_record(db, ex_id, "manual")
    return db.one("SELECT * FROM executions WHERE id=?", (ex_id,))


def dashboard_stats(db: Database) -> Dict[str, Any]:
    total_tasks = db.one("SELECT COUNT(*) c FROM tasks WHERE status <> 'deleted'")["c"]
    total_exec = db.one("SELECT COUNT(*) c FROM executions")["c"]
    success = db.one("SELECT COUNT(*) c FROM executions WHERE status='success'")["c"]
    failed = db.one("SELECT COUNT(*) c FROM executions WHERE status='failed'")["c"]
    archived = db.one(
        """SELECT COUNT(*) c FROM executions e
           WHERE e.status='success'
             AND EXISTS(SELECT 1 FROM results r WHERE r.execution_id=e.id)
             AND EXISTS(SELECT 1 FROM messages m WHERE m.execution_id=e.id)
             AND EXISTS(SELECT 1 FROM sources s WHERE s.execution_id=e.id)"""
    )["c"]
    return {
        "total_tasks": total_tasks,
        "total_executions": total_exec,
        "success_executions": success,
        "failed_executions": failed,
        "success_rate": round(success / total_exec, 4) if total_exec else 0,
        "archive_completeness": round(archived / success, 4) if success else 0,
        "conversations": db.one("SELECT COUNT(*) c FROM conversations")["c"],
        "messages": db.one("SELECT COUNT(*) c FROM messages")["c"],
    }
