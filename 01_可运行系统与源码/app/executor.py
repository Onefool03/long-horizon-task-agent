"""执行器：与调度器解耦，负责一次执行的重试、超时、对话投递与归档。"""
from __future__ import annotations

import json
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import timedelta
from typing import Any, Dict, Optional

from .adapters import ExecutionContext, registry
from .config import CONFIG
from .db import Database, new_id
from .domain_store import clear_for_execution, save_domain_rows
from .llm import llm
from .models import AdapterResult
from .records import get_recorder
from .timeutil import fmt, now, parse


class Executor:
    def __init__(self, db: Database, max_workers: Optional[int] = None):
        self.db = db
        self.max_workers = int(max_workers or CONFIG.get("max_workers", 4))
        self._pool = ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="exec")

    def process_queue(self, limit: int = 20) -> int:
        """把 queued 执行实例投递到线程池；返回本次投递数量。"""
        rows = self.db.query(
            "SELECT * FROM executions WHERE status = 'queued' ORDER BY scheduled_at, id LIMIT ?",
            (limit,),
        )
        dispatched = 0
        for ex in rows:
            running = self.db.one(
                "SELECT 1 FROM executions WHERE task_id = ? AND status = 'running' AND id <> ? LIMIT 1",
                (ex["task_id"], ex["id"]),
            )
            if running:
                continue
            started = now()
            self.db.execute(
                "UPDATE executions SET status='running', started_at=?, updated_at=? WHERE id=? AND status='queued'",
                (fmt(started), fmt(started), ex["id"]),
            )
            # running 为中间态：started_at 会在最终 sync 时从 executions 带出，
            # 此处不再单独同步，避免与执行线程的最终 sync 互相覆盖。
            self._pool.submit(self._run, ex["id"])
            dispatched += 1
        return dispatched

    def _sync_record(self, execution_id: str, stage: str) -> None:
        """记录同步失败不影响执行链路，只留可核查日志。"""
        try:
            get_recorder(self.db).sync(execution_id)
        except Exception as exc:  # pragma: no cover - 防御性分支
            self.db.log(
                "record_error",
                f"执行记录同步失败（{stage}）",
                {"execution_id": execution_id, "error": f"{type(exc).__name__}: {exc}"},
                fmt(now()),
            )

    def _run(self, execution_id: str) -> None:
        ex = self.db.one("SELECT * FROM executions WHERE id = ?", (execution_id,))
        if not ex or ex["status"] != "running":
            return
        task = self.db.one("SELECT * FROM tasks WHERE id = ?", (ex["task_id"],))
        if not task:
            self._persist_failure(ex, None, "任务不存在，无法执行")
            return

        started_wall = time.monotonic()
        conv_id = self._ensure_conversation(ex, task)
        if conv_id != ex.get("conversation_id"):
            self.db.execute(
                "UPDATE executions SET conversation_id = ?, updated_at = ? WHERE id = ?",
                (conv_id, fmt(now()), execution_id),
            )
            ex["conversation_id"] = conv_id

        try:
            adapter = registry.get(task["type"])
            context = ExecutionContext(
                execution_id=execution_id,
                task_id=task["id"],
                scheduled_at=parse(ex["scheduled_at"]),
                db=self.db,
            )
            timeout = int(task.get("timeout_seconds") or 30)
            result = self._call_with_timeout(adapter.fetch, task, context, timeout=timeout)
            enhanced = llm.enhance(result, task, context.scheduled_at)
            context_info = self._build_context(conv_id)
            self._persist_success(ex, task, conv_id, result, enhanced, context_info, started_wall)
        except Exception as exc:
            self._persist_failure(ex, task, f"{type(exc).__name__}: {exc}")

    def _call_with_timeout(self, func, *args, timeout: int):
        one = ThreadPoolExecutor(max_workers=1, thread_name_prefix="adapter")
        try:
            future = one.submit(func, *args)
            return future.result(timeout=timeout)
        except FutureTimeout:
            future.cancel()
            raise TimeoutError(f"适配器执行超过 {timeout} 秒") from None
        finally:
            one.shutdown(wait=False, cancel_futures=True)

    def _ensure_conversation(self, ex: dict, task: dict) -> str:
        if ex.get("conversation_id"):
            return ex["conversation_id"]
        stamp = fmt(parse(ex["scheduled_at"]))
        created = fmt(now())
        if task.get("conversation_mode") == "fixed":
            conv_id = task.get("conversation_id")
            if conv_id and self.db.one("SELECT 1 FROM conversations WHERE id = ?", (conv_id,)):
                return conv_id
            conv_id = new_id("conv")
            self.db.execute(
                "INSERT INTO conversations(id,title,mode,created_at,summary) VALUES(?,?,?,?,?)",
                (conv_id, f"固定对话-{task['name']}", "fixed", created, ""),
            )
            self.db.execute(
                "UPDATE tasks SET conversation_id = ?, updated_at = ? WHERE id = ?",
                (conv_id, created, task["id"]),
            )
            return conv_id

        conv_id = new_id("conv")
        self.db.execute(
            "INSERT INTO conversations(id,title,mode,created_at,summary) VALUES(?,?,?,?,?)",
            (conv_id, f"{task['name']}-{stamp}", "new", created, ""),
        )
        return conv_id

    def _build_context(self, conv_id: str) -> Dict[str, Any]:
        limit = int(CONFIG.get("conversation_context_limit", 12))
        rows = self.db.query(
            "SELECT role,content,created_at FROM messages WHERE conversation_id = ? ORDER BY created_at DESC LIMIT ?",
            (conv_id, limit),
        )
        rows.reverse()
        summary = " | ".join(f"{r['role']}:{r['content'][:40]}" for r in rows)
        return {"context_messages": len(rows), "context_summary": summary[:600], "limit": limit}

    def _persist_success(
        self,
        ex: dict,
        task: dict,
        conv_id: str,
        result: AdapterResult,
        enhanced,
        context_info: Dict[str, Any],
        started_wall: float,
    ) -> None:
        finished = now()
        duration_ms = int((time.monotonic() - started_wall) * 1000)
        stamp = fmt(finished)
        metadata: Dict[str, Any] = dict(result.metadata)
        metadata.update(
            {
                "engine": enhanced.engine,
                "summary": enhanced.summary,
                "tips": enhanced.tips,
                "warnings": enhanced.warnings,
                "missing_fields": result.missing_fields,
                **context_info,
            }
        )
        message_meta = {
            "task_id": task["id"],
            "task_name": task["name"],
            "execution_id": ex["id"],
            "scheduled_at": ex["scheduled_at"],
            "summary": enhanced.summary,
            "engine": enhanced.engine,
        }
        full_markdown = enhanced.markdown
        if enhanced.tips:
            full_markdown += "\n\n### 出行提示\n\n" + "\n".join(f"- {t}" for t in enhanced.tips)
        if enhanced.warnings:
            full_markdown += "\n\n> " + "；".join(enhanced.warnings)

        payload = {
            "title": result.title,
            "data": result.data,
            "summary": enhanced.summary,
            "tips": enhanced.tips,
            "missing_fields": result.missing_fields,
            "engine": enhanced.engine,
        }
        result_json = json.dumps(payload, ensure_ascii=False)
        message_json = json.dumps(message_meta, ensure_ascii=False)
        sources_json = json.dumps([s.__dict__ for s in result.sources], ensure_ascii=False)

        with self.db.transaction():
            self.db.execute("DELETE FROM messages WHERE execution_id = ? AND role = 'assistant'", (ex["id"],))
            self.db.execute(
                """INSERT INTO messages(id,conversation_id,execution_id,task_id,role,content,metadata_json,created_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (
                    new_id("msg"),
                    conv_id,
                    ex["id"],
                    task["id"],
                    "assistant",
                    full_markdown,
                    json.dumps(message_meta, ensure_ascii=False),
                    stamp,
                ),
            )
            self.db.execute("DELETE FROM results WHERE execution_id = ?", (ex["id"],))
            self.db.execute(
                "INSERT INTO results(id,execution_id,task_id,result_type,payload_json,created_at) VALUES(?,?,?,?,?,?)",
                (new_id("res"), ex["id"], task["id"], task["type"], result_json, stamp),
            )
            self.db.execute("DELETE FROM sources WHERE execution_id = ?", (ex["id"],))
            for src in result.sources:
                self.db.execute(
                    """INSERT INTO sources(id,execution_id,kind,title,url,published_at,raw_json)
                       VALUES(?,?,?,?,?,?,?)""",
                    (
                        new_id("src"),
                        ex["id"],
                        src.kind,
                        src.title,
                        src.url,
                        src.published_at,
                        json.dumps(src.raw, ensure_ascii=False),
                    ),
                )

            # 分任务类型的结构化投影（天气/新闻/历史），与结果归档同事务
            clear_for_execution(self.db, ex["id"])
            save_domain_rows(self.db, task, ex["id"], result.data, stamp)

            if task["type"] == "english":
                self.db.execute("DELETE FROM learning_records WHERE execution_id = ?", (ex["id"],))
                for row in metadata.get("learning_records", []):
                    self.db.execute(
                        """INSERT INTO learning_records(id,execution_id,task_id,word,meaning,example,quiz_json,status,created_at,updated_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?)""",
                        (
                            new_id("learn"),
                            ex["id"],
                            task["id"],
                            row["word"],
                            row.get("meaning", ""),
                            row.get("example", ""),
                            json.dumps(row.get("quiz_json", {}), ensure_ascii=False),
                            "pending",
                            stamp,
                            stamp,
                        ),
                    )
                for row in metadata.get("word_schedule", []):
                    self._upsert_word_schedule(task["id"], row, stamp)

            if task["type"] == "todo":
                from .todo_service import ingest_todo_result

                ingest_todo_result(self.db, task, ex["id"], result.data, stamp)

            if task["type"] == "homework":
                processed_ids = metadata.get("processed_message_ids", [])
                for mid in processed_ids:
                    self.db.execute(
                        "INSERT OR IGNORE INTO processed_messages(id,task_id,source_message_id,processed_at) VALUES(?,?,?,?)",
                        (new_id("proc"), task["id"], mid, stamp),
                    )
                last_at = result.data.get("last_processed_at", "")
                if last_at:
                    progress = self.db.one("SELECT * FROM task_progress WHERE task_id = ?", (task["id"],))
                    if progress:
                        self.db.execute(
                            "UPDATE task_progress SET last_processed_at=?, updated_at=? WHERE task_id=?",
                            (last_at, stamp, task["id"]),
                        )
                    else:
                        self.db.execute(
                            "INSERT INTO task_progress(task_id,last_processed_at,cursor,stats_json,updated_at) VALUES(?,?,?,?,?)",
                            (task["id"], last_at, "", "{}", stamp),
                        )

            self.db.execute(
                """UPDATE executions
                   SET status='success', finished_at=?, duration_ms=?, result_json=?, message_json=?, sources_json=?,
                       metadata_json=?, error=NULL, updated_at=?
                   WHERE id=?""",
                (stamp, duration_ms, result_json, message_json, sources_json, json.dumps(metadata, ensure_ascii=False), stamp, ex["id"]),
            )
            self.db.execute(
                "UPDATE tasks SET last_status='success', last_run_at=?, updated_at=? WHERE id=?",
                (ex["scheduled_at"], stamp, task["id"]),
            )
            self.db.log(
                "delivery",
                f"{task['name']} 结果投递成功",
                {"execution_id": ex["id"], "conversation_id": conv_id, "engine": enhanced.engine},
                stamp,
            )
            # 与状态更新处于同一事务：外部读到 success 时记录必然已同步完成
            self._sync_record(ex["id"], "success")

        self._sync_access()

    def _upsert_word_schedule(self, task_id: str, row: Dict[str, Any], stamp: str) -> None:
        """维护艾宾浩斯复习计划：新词建行，复习行只前进不后退（重复执行幂等）。"""
        word = row.get("word")
        if not word:
            return
        stage = int(row.get("stage") or 0)
        existing = self.db.one(
            "SELECT stage FROM word_review_schedule WHERE task_id = ? AND word = ?",
            (task_id, word),
        )
        if existing is None:
            if row.get("kind") == "review":
                # 复习行必须有既有计划行；计划被外部清空时不凭空生成学习记录
                return
            self.db.execute(
                """INSERT INTO word_review_schedule
                   (id,task_id,word,first_learned_on,stage,last_reviewed_on,next_review_on,status,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (
                    new_id("wrs"),
                    task_id,
                    word,
                    row.get("first_learned_on") or stamp[:10],
                    stage,
                    row.get("last_reviewed_on"),
                    row.get("next_review_on"),
                    row.get("status", "learning"),
                    stamp,
                    stamp,
                ),
            )
            return
        self.db.execute(
            """UPDATE word_review_schedule
               SET stage=?, last_reviewed_on=COALESCE(?, last_reviewed_on), next_review_on=?,
                   status=?, updated_at=?
               WHERE task_id=? AND word=? AND stage < ?""",
            (
                stage,
                row.get("last_reviewed_on"),
                row.get("next_review_on"),
                row.get("status", "learning"),
                stamp,
                task_id,
                word,
                stage,
            ),
        )

    def _persist_failure(self, ex: dict, task: Optional[dict], error: str) -> None:
        stamp = fmt(now())
        attempt = int(ex.get("attempt") or 1)
        max_retries = int((task or {}).get("max_retries", 0) or 0)
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO error_logs(id,execution_id,task_id,level,message,traceback,created_at) VALUES(?,?,?,?,?,?,?)",
                (new_id("err"), ex["id"], ex["task_id"], "ERROR", error, traceback.format_exc(limit=3), stamp),
            )
            if attempt <= max_retries:
                self.db.execute(
                    """UPDATE executions SET status='queued', attempt=?, error=?, updated_at=?
                       WHERE id=? AND status IN ('running','queued')""",
                    (attempt + 1, error, stamp, ex["id"]),
                )
                self.db.log(
                    "retry",
                    f"执行失败，安排第 {attempt + 1} 次尝试",
                    {"execution_id": ex["id"], "task_id": ex["task_id"], "error": error},
                    stamp,
                )
            else:
                self.db.execute(
                    "UPDATE executions SET status='failed', error=?, finished_at=?, updated_at=? WHERE id=?",
                    (error, stamp, stamp, ex["id"]),
                )
                if task:
                    self.db.execute(
                        "UPDATE tasks SET last_status='failed', last_run_at=?, updated_at=? WHERE id=?",
                        (ex["scheduled_at"], stamp, task["id"]),
                    )
                self.db.log(
                    "failure",
                    f"{ex['task_id']} 执行最终失败",
                    {"execution_id": ex["id"], "error": error},
                    stamp,
                )
            self._sync_record(ex["id"], "failure")

        self._sync_access()

    def _sync_access(self) -> None:
        """执行完成后增量写入 Access 归档库；失败只记日志，不影响任务执行。"""
        try:
            from .access_sync import sync_after_execution

            sync_after_execution(self.db)
        except Exception:
            pass

    def shutdown(self, wait: bool = True) -> None:
        self._pool.shutdown(wait=wait)
