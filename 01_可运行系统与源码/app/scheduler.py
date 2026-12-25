"""持久化调度引擎：APScheduler 驱动扫描，SQLite 保存计划与幂等键。"""
from __future__ import annotations

import json
import math
import os
from typing import Any, Dict, List, Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from .config import CONFIG
from .db import Database, new_id
from .executor import Executor
from .records import get_recorder
from .timeutil import compute_next_run, fmt, now, parse, TZ


class SchedulerEngine:
    def __init__(self, db: Database, executor: Executor):
        self.db = db
        self.executor = executor
        self.grace_seconds = int(CONFIG.get("misfire_grace_seconds", 600))
        self._scheduler: Optional[BackgroundScheduler] = None

    def start(self) -> None:
        if self._scheduler and self._scheduler.running:
            return
        self.recover_on_start()
        scheduler = BackgroundScheduler(timezone=TZ)
        scheduler.add_job(
            self.scan_due,
            IntervalTrigger(seconds=int(CONFIG.get("scan_interval_seconds", 10))),
            id="scan_due",
            max_instances=1,
            coalesce=True,
            replace_existing=True,
        )
        scheduler.add_job(
            self.executor.process_queue,
            IntervalTrigger(seconds=int(CONFIG.get("process_interval_seconds", 2))),
            id="process_queue",
            max_instances=1,
            coalesce=True,
            replace_existing=True,
        )
        scheduler.add_job(
            self.heartbeat,
            IntervalTrigger(seconds=int(CONFIG.get("heartbeat_interval_seconds", 60))),
            id="heartbeat",
            max_instances=1,
            coalesce=True,
            replace_existing=True,
        )
        scheduler.start()
        self._scheduler = scheduler

    def shutdown(self, wait: bool = True) -> None:
        if self._scheduler:
            self._scheduler.shutdown(wait=wait)
            self._scheduler = None

    def heartbeat(self) -> None:
        self.db.log("heartbeat", "service alive", {"pid": os.getpid(), "now": fmt(now())})

    def recover_on_start(self) -> None:
        """重启恢复：运行中实例按重试策略补跑或标记失败；排队实例保留。"""
        stamp = fmt(now())
        running = self.db.query("SELECT * FROM executions WHERE status='running'")
        requeued = failed = 0
        for ex in running:
            task = self.db.one("SELECT max_retries FROM tasks WHERE id=?", (ex["task_id"],)) or {}
            if int(ex.get("attempt") or 1) <= int(task.get("max_retries") or 0):
                self.db.execute(
                    "UPDATE executions SET status='queued', attempt=attempt+1, error=?, updated_at=? WHERE id=?",
                    ("服务重启导致中断，已自动补跑", stamp, ex["id"]),
                )
                requeued += 1
            else:
                self.db.execute(
                    "UPDATE executions SET status='failed', finished_at=?, error=?, updated_at=? WHERE id=?",
                    (stamp, "服务重启导致中断且重试次数已用尽", stamp, ex["id"]),
                )
                failed += 1
            self._sync_record(ex["id"], "restart")

        tasks = self.db.query("SELECT * FROM tasks WHERE status='enabled' AND (next_run_at IS NULL OR next_run_at='')")
        for task in tasks:
            next_run = compute_next_run(task, now())
            self.db.execute(
                "UPDATE tasks SET next_run_at=?, updated_at=? WHERE id=?",
                (fmt(next_run) if next_run else None, stamp, task["id"]),
            )
        self.db.log(
            "restart",
            "调度器启动并完成恢复",
            {"requeued": requeued, "failed": failed, "tasks_without_next_run": len(tasks)},
            stamp,
        )

    def scan_due(self, now_value: Optional[str] = None) -> int:
        now_dt = parse(now_value) if now_value else now()
        stamp_now = fmt(now_dt)
        due = self.db.query(
            """SELECT * FROM tasks
               WHERE status='enabled' AND next_run_at IS NOT NULL AND next_run_at <> ''
                 AND next_run_at <= ?""",
            (stamp_now,),
        )
        created = 0
        for task in due:
            scheduled_at = parse(task["next_run_at"])
            lateness = (now_dt - scheduled_at).total_seconds()
            if lateness > self.grace_seconds:
                created += self._handle_missed(task, scheduled_at, now_dt)
                advance_from = now_dt
            else:
                created += self._create_execution(task, scheduled_at, "queued", {})
                advance_from = scheduled_at

            next_run = compute_next_run(task, advance_from)
            if next_run:
                self.db.execute(
                    "UPDATE tasks SET next_run_at=?, updated_at=? WHERE id=?",
                    (fmt(next_run), stamp_now, task["id"]),
                )
            else:
                self.db.execute(
                    "UPDATE tasks SET status='ended', next_run_at=NULL, updated_at=? WHERE id=?",
                    (stamp_now, task["id"]),
                )
                self.db.log("expiry", f"任务 {task['name']} 已到期结束", {"task_id": task["id"]}, stamp_now)
        return created

    def _handle_missed(self, task: dict, scheduled_at, now_dt) -> int:
        policy = task.get("misfire_policy", "skip")
        missed = self._missed_slots(task, scheduled_at, now_dt)
        payload = {"scheduled_at": fmt(scheduled_at), "late_seconds": int((now_dt - scheduled_at).total_seconds()), "missed_slots": missed}
        if policy == "skip":
            self.db.log("misfire", f"{task['name']} 跳过过期计划", payload, fmt(now_dt))
            return 0
        if policy == "manual":
            self.db.log("misfire", f"{task['name']} 转入人工补跑", payload, fmt(now_dt))
            return self._create_execution(task, scheduled_at, "manual", payload)
        # merge 策略：小时任务改为「逐槽补偿」，服务停机/休眠恢复后把错过的每个整点
        # 都补成一条真实执行实例，避免 next_run_at 直接跳到当前整点导致整段小时计划丢失。
        # 其他周期仍保持原来的「合并为一条」语义。
        if task.get("repeat_type") == "hourly":
            limit = int(CONFIG.get("hourly_catchup_limit", 24))
            slots = [scheduled_at] + [parse(s) for s in missed]
            created = 0
            seen = set()
            for slot in slots:
                if created >= limit:
                    break
                key = fmt(slot)
                if key in seen or slot > now_dt:
                    continue
                seen.add(key)
                created += self._create_execution(
                    task, slot, "queued", {**payload, "catch_up": True, "catch_up_total": min(len(slots), limit)}
                )
            self.db.log(
                "misfire",
                f"{task['name']} 逐小时补偿执行",
                {"task_id": task["id"], "slots": len(seen), "created": created, "limit": limit},
                fmt(now_dt),
            )
            return created
        return self._create_execution(task, scheduled_at, "queued", {**payload, "merged": True})

    def _missed_slots(self, task: dict, start, end, limit: int = 50) -> List[str]:
        slots: List[str] = []
        cursor = start
        while len(slots) < limit:
            nxt = compute_next_run(task, cursor)
            if not nxt or nxt > end:
                break
            slots.append(fmt(nxt))
            cursor = nxt
        return slots

    def _create_execution(self, task: dict, scheduled_at, status: str, metadata: Dict[str, Any]) -> int:
        ex_id = new_id("exec")
        stamp = fmt(now())
        meta = dict(metadata)
        meta["task_name"] = task["name"]
        meta["task_type"] = task["type"]
        try:
            self.db.execute(
                """INSERT INTO executions(id,task_id,scheduled_at,status,attempt,conversation_id,created_at,updated_at,metadata_json)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    ex_id,
                    task["id"],
                    fmt(scheduled_at),
                    status,
                    1,
                    task.get("conversation_id") if task.get("conversation_mode") == "fixed" else None,
                    stamp,
                    stamp,
                    json.dumps(meta, ensure_ascii=False),
                ),
            )
        except Exception:
            # UNIQUE(task_id, scheduled_at)：同一计划时刻只触发一次
            return 0
        self.db.log(
            "dispatch",
            f"生成执行实例 {task['name']}",
            {"execution_id": ex_id, "task_id": task["id"], "scheduled_at": fmt(scheduled_at), "status": status},
            stamp,
        )
        # 创建即固化输入快照，保证任务后续被编辑/删除也不影响历史记录
        self._sync_record(ex_id, "dispatch")
        return 1

    def _sync_record(self, execution_id: str, stage: str) -> None:
        """记录同步失败不影响主调度链路，只留可核查日志。"""
        try:
            get_recorder(self.db).sync(execution_id)
        except Exception as exc:  # pragma: no cover - 防御性分支
            self.db.log(
                "record_error",
                f"执行记录同步失败（{stage}）",
                {"execution_id": execution_id, "error": f"{type(exc).__name__}: {exc}"},
                fmt(now()),
            )
