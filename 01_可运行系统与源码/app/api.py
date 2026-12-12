"""FastAPI 接口层：任务管理、对话查看、归档查询、导出与统计。"""
from __future__ import annotations

import csv
import io
import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response

from .adapters import registry
from .db import get_db
from .records import get_recorder
from .service import (
    create_task,
    dashboard_stats,
    get_task,
    list_tasks,
    manual_run,
    set_task_status,
    update_task,
)
from .templates import TASK_TEMPLATES
from .timeutil import fmt, now

router = APIRouter(prefix="/api")


@router.get("/health")
def health() -> Dict[str, Any]:
    db = get_db()
    return {
        "status": "ok",
        "now": fmt(now()),
        "db_path": str(db.path),
        "adapters": registry.types(),
    }


@router.get("/meta")
def meta() -> Dict[str, Any]:
    return {"templates": TASK_TEMPLATES, "adapters": registry.types()}


@router.get("/tasks")
def tasks(include_deleted: bool = False):
    return {"items": list_tasks(get_db(), include_deleted=include_deleted)}


@router.post("/tasks", status_code=201)
async def create_task_api(request: Request):
    payload = await request.json()
    try:
        return create_task(get_db(), payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/tasks/{task_id}")
def get_task_api(task_id: str):
    task = get_task(get_db(), task_id)
    if not task:
        raise HTTPException(404, "任务不存在")
    return task


@router.put("/tasks/{task_id}")
async def update_task_api(task_id: str, request: Request):
    payload = await request.json()
    try:
        task = update_task(get_db(), task_id, payload)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not task:
        raise HTTPException(404, "任务不存在")
    return task


@router.post("/tasks/{task_id}/status")
def change_status(task_id: str, status: str = Query(...)):
    task = set_task_status(get_db(), task_id, status)
    if not task:
        raise HTTPException(404, "任务不存在")
    return task


@router.delete("/tasks/{task_id}")
def delete_task(task_id: str):
    task = set_task_status(get_db(), task_id, "deleted")
    if not task:
        raise HTTPException(404, "任务不存在")
    return {"deleted": True, "task_id": task_id}


@router.post("/tasks/{task_id}/run")
def run_task(task_id: str, scheduled_at: Optional[str] = None):
    try:
        return manual_run(get_db(), task_id, scheduled_at)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/conversations", status_code=201)
async def create_conversation(request: Request):
    payload = await request.json()
    from .db import new_id
    from .timeutil import fmt, now

    db = get_db()
    conv_id = new_id("conv")
    db.execute(
        "INSERT INTO conversations(id,title,mode,created_at,summary) VALUES(?,?,?,?,?)",
        (
            conv_id,
            str(payload.get("title") or "新对话"),
            str(payload.get("mode") or "manual"),
            fmt(now()),
            "",
        ),
    )
    return db.one("SELECT * FROM conversations WHERE id=?", (conv_id,))


@router.get("/conversations")
def conversations():
    db = get_db()
    rows = db.query(
        """SELECT c.*, COUNT(m.id) message_count FROM conversations c
           LEFT JOIN messages m ON m.conversation_id = c.id
           GROUP BY c.id ORDER BY c.created_at DESC"""
    )
    return {"items": rows}


@router.get("/conversations/{conversation_id}/messages")
def conversation_messages(conversation_id: str, limit: int = 100):
    db = get_db()
    return {
        "items": db.query(
            "SELECT * FROM messages WHERE conversation_id=? ORDER BY created_at, id LIMIT ?",
            (conversation_id, limit),
        )
    }


@router.post("/conversations/{conversation_id}/messages", status_code=201)
async def post_message(conversation_id: str, request: Request):
    payload = await request.json()
    content = str(payload.get("content", "")).strip()
    if not content:
        raise HTTPException(400, "消息内容不能为空")
    db = get_db()
    if not db.one("SELECT 1 FROM conversations WHERE id=?", (conversation_id,)):
        raise HTTPException(404, "对话不存在")
    from .db import new_id
    from .timeutil import fmt, now

    msg_id = new_id("msg")
    db.execute(
        """INSERT INTO messages(id,conversation_id,role,content,metadata_json,created_at)
           VALUES(?,?,?,?,?,?)""",
        (msg_id, conversation_id, "user", content, "{}", fmt(now())),
    )
    return db.one("SELECT * FROM messages WHERE id=?", (msg_id,))


@router.get("/executions")
def executions(
    task_id: Optional[str] = None,
    status: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    limit: int = 200,
):
    db = get_db()
    clauses: List[str] = []
    params: List[Any] = []
    if task_id:
        clauses.append("task_id=?")
        params.append(task_id)
    if status:
        clauses.append("status=?")
        params.append(status)
    if date_from:
        clauses.append("scheduled_at>=?")
        params.append(date_from)
    if date_to:
        clauses.append("scheduled_at<=?")
        params.append(date_to)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(limit)
    rows = db.query(f"SELECT * FROM executions{where} ORDER BY scheduled_at DESC LIMIT ?", params)
    return {"items": rows}


@router.post("/executions/{execution_id}/retry")
def retry_execution(execution_id: str):
    db = get_db()
    ex = db.one("SELECT * FROM executions WHERE id=?", (execution_id,))
    if not ex:
        raise HTTPException(404, "执行实例不存在")
    if ex["status"] not in {"failed", "manual"}:
        raise HTTPException(400, "仅失败或人工补跑实例可以重试")
    db.execute(
        "UPDATE executions SET status='queued', attempt=1, error=NULL, updated_at=? WHERE id=?",
        (fmt(now()), execution_id),
    )
    get_recorder(db).sync(execution_id)
    return {"retried": True, "execution_id": execution_id}


@router.get("/results")
def results(task_id: Optional[str] = None, date_from: Optional[str] = None, date_to: Optional[str] = None, status: Optional[str] = None, limit: int = 200):
    db = get_db()
    clauses: List[str] = ["1=1"]
    params: List[Any] = []
    if task_id:
        clauses.append("r.task_id=?")
        params.append(task_id)
    if date_from:
        clauses.append("e.scheduled_at>=?")
        params.append(date_from)
    if date_to:
        clauses.append("e.scheduled_at<=?")
        params.append(date_to)
    if status:
        clauses.append("e.status=?")
        params.append(status)
    params.append(limit)
    rows = db.query(
        f"""SELECT r.*, e.scheduled_at, e.status execution_status, e.conversation_id
            FROM results r JOIN executions e ON e.id=r.execution_id
            WHERE {' AND '.join(clauses)} ORDER BY e.scheduled_at DESC LIMIT ?""",
        params,
    )
    for row in rows:
        try:
            row["payload"] = json.loads(row.pop("payload_json"))
        except json.JSONDecodeError:
            row["payload"] = {}
    return {"items": rows}


@router.get("/archive/export")
def export_archive(format: str = "csv", task_id: Optional[str] = None, status: Optional[str] = None):
    db = get_db()
    clauses: List[str] = []
    params: List[Any] = []
    if task_id:
        clauses.append("e.task_id=?")
        params.append(task_id)
    if status:
        clauses.append("e.status=?")
        params.append(status)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = db.query(
        f"""SELECT e.id, e.task_id, t.name task_name, t.type, e.scheduled_at, e.status, e.attempt,
                   e.conversation_id, e.started_at, e.finished_at, e.duration_ms, e.error,
                   r.payload_json, (SELECT COUNT(*) FROM sources s WHERE s.execution_id=e.id) source_count
            FROM executions e LEFT JOIN tasks t ON t.id=e.task_id
            LEFT JOIN results r ON r.execution_id=e.id{where}
            ORDER BY e.scheduled_at DESC""",
        params,
    )
    if format == "json":
        return Response(
            json.dumps(rows, ensure_ascii=False, indent=2),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=archive.json"},
        )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["execution_id", "task_id", "task_name", "type", "scheduled_at", "status", "attempt", "conversation_id", "started_at", "finished_at", "duration_ms", "source_count", "error", "result_json"]
    )
    for r in rows:
        writer.writerow(
            [r.get(k, "") for k in ["id", "task_id", "task_name", "type", "scheduled_at", "status", "attempt", "conversation_id", "started_at", "finished_at", "duration_ms", "source_count", "error"]]
            + [r.get("payload_json", "")]
        )
    return Response(
        "\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=archive.csv"},
    )


@router.post("/learning/{record_id}/feedback")
async def learning_feedback(record_id: str, request: Request):
    payload = await request.json()
    status = payload.get("status", "correct")
    feedback = str(payload.get("feedback", ""))
    if status not in {"correct", "wrong", "pending"}:
        raise HTTPException(400, "status 必须为 correct/wrong/pending")
    db = get_db()
    row = db.one("SELECT * FROM learning_records WHERE id=?", (record_id,))
    if not row:
        raise HTTPException(404, "学习记录不存在")
    db.execute(
        "UPDATE learning_records SET status=?, feedback=?, updated_at=? WHERE id=?",
        (status, feedback, fmt(now()), record_id),
    )
    return {"updated": True, "record_id": record_id}


@router.get("/learning")
def learning_records(task_id: Optional[str] = None, limit: int = 100):
    db = get_db()
    where = " WHERE task_id=?" if task_id else ""
    params: List[Any] = [task_id] if task_id else []
    params.append(limit)
    return {"items": db.query(f"SELECT * FROM learning_records{where} ORDER BY created_at DESC LIMIT ?", params)}


@router.get("/stats")
def stats():
    return dashboard_stats(get_db())


@router.get("/logs")
def logs(kind: Optional[str] = None, limit: int = 200):
    db = get_db()
    if kind:
        return {"items": db.query("SELECT * FROM run_logs WHERE kind=? ORDER BY id DESC LIMIT ?", (kind, limit))}
    return {"items": db.query("SELECT * FROM run_logs ORDER BY id DESC LIMIT ?", (limit,))}


# ======================= 执行记录子系统 =======================
# 注意：静态路径必须定义在 /records/{record_id} 之前，避免被动态路由吞掉。

def _record_filters(
    q: str = "", task_id: str = "", task_type: str = "", status: str = "",
    tags: str = "", tag_mode: str = "any", date_from: str = "", date_to: str = "",
    date_field: str = "scheduled_at", execution_id: str = "",
    has_summary: Optional[bool] = None, has_notes: Optional[bool] = None,
    sort: str = "scheduled_at", order: str = "desc",
) -> Dict[str, Any]:
    return {
        "q": q, "task_id": task_id, "task_type": task_type, "status": status,
        "tags": tags, "tag_mode": tag_mode, "date_from": date_from, "date_to": date_to,
        "date_field": date_field, "execution_id": execution_id,
        "has_summary": has_summary, "has_notes": has_notes, "sort": sort, "order": order,
    }


@router.get("/records")
def list_records_api(
    q: str = "", task_id: str = "", task_type: str = "", status: str = "",
    tags: str = "", tag_mode: str = "any", date_from: str = "", date_to: str = "",
    date_field: str = "scheduled_at", execution_id: str = "",
    has_summary: Optional[bool] = None, has_notes: Optional[bool] = None,
    summary_source: str = "", sort: str = "scheduled_at", order: str = "desc",
    limit: int = 50, offset: int = 0,
):
    """按时间 / 状态 / 任务 / 关键词 / 标签 / 标注情况检索执行记录。"""
    rec = get_recorder(get_db())
    filters = _record_filters(q, task_id, task_type, status, tags, tag_mode, date_from,
                              date_to, date_field, execution_id, has_summary, has_notes, sort, order)
    filters["summary_source"] = summary_source
    return rec.list_records(limit=limit, offset=offset, **filters)


@router.get("/records/facets")
def record_facets():
    return get_recorder(get_db()).facets()


@router.get("/records/stats")
def record_stats():
    return get_recorder(get_db()).stats()


@router.get("/records/tags")
def record_tags():
    return {"items": get_recorder(get_db()).tags()}


@router.post("/records/tags", status_code=201)
async def create_record_tag(request: Request):
    payload = await request.json()
    try:
        return get_recorder(get_db()).create_tag(
            str(payload.get("name", "")),
            str(payload.get("color", "")),
            str(payload.get("description", "")),
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/records/sync")
def sync_records():
    """全量回填：从既有 executions / results / error_logs 重建执行记录。"""
    rec = get_recorder(get_db())
    count = rec.sync_all()
    return {"synced": count, "stats": rec.stats()}


@router.get("/records/export")
def export_records(
    format: str = "csv", q: str = "", task_id: str = "", task_type: str = "", status: str = "",
    tags: str = "", tag_mode: str = "any", date_from: str = "", date_to: str = "",
    date_field: str = "scheduled_at", has_summary: Optional[bool] = None,
    has_notes: Optional[bool] = None, summary_source: str = "",
    sort: str = "scheduled_at", order: str = "desc",
):
    rec = get_recorder(get_db())
    filters = _record_filters(q, task_id, task_type, status, tags, tag_mode, date_from,
                              date_to, date_field, "", has_summary, has_notes, sort, order)
    filters["summary_source"] = summary_source
    rows: List[Dict[str, Any]] = []
    offset = 0
    while True:
        data = rec.list_records(limit=500, offset=offset, **filters)
        rows.extend(data["items"])
        if not data["has_more"] or offset >= 5000:
            break
        offset += 500
    columns = [
        "id", "execution_id", "task_name", "task_type", "scheduled_at", "started_at",
        "finished_at", "duration_ms", "status", "attempt", "trigger_source", "engine",
        "source_count", "result_count", "error_type", "error_message", "auto_summary",
        "summary", "summary_source", "notes", "tags", "annotated_at", "annotated_by",
    ]
    if format == "json":
        return Response(
            json.dumps(rows, ensure_ascii=False, indent=2),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=execution_records.json"},
        )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(columns)
    for r in rows:
        writer.writerow([",".join(r.get("tags") or []) if k == "tags" else r.get(k, "") for k in columns])
    return Response(
        "\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=execution_records.csv"},
    )


@router.get("/records/by-execution/{execution_id}")
def record_by_execution(execution_id: str):
    row = get_recorder(get_db()).get_record(execution_id, by_execution=True)
    if not row:
        raise HTTPException(404, "该执行实例尚无记录，可调用 POST /api/records/sync 回填")
    return row


@router.get("/records/{record_id}")
def record_detail(record_id: str):
    row = get_recorder(get_db()).get_record(record_id)
    if not row:
        raise HTTPException(404, "执行记录不存在")
    return row


@router.patch("/records/{record_id}")
async def update_record_annotation(record_id: str, request: Request):
    """编辑重要部分总结 / 备注 / 标签，所有变更写入审计历史。"""
    payload = await request.json()
    allowed = {"summary", "notes", "tags", "add_tags", "remove_tags", "operator"}
    kwargs: Dict[str, Any] = {k: v for k, v in payload.items() if k in allowed}
    for key in ("tags", "add_tags", "remove_tags"):
        if key in kwargs and not isinstance(kwargs[key], list):
            raise HTTPException(400, f"{key} 必须为字符串数组")
    for key in ("summary", "notes"):
        if key in kwargs and kwargs[key] is not None:
            kwargs[key] = str(kwargs[key])
    try:
        return get_recorder(get_db()).set_annotation(record_id, **kwargs)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
