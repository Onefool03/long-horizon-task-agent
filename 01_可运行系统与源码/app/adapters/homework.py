"""群内作业检查适配器：读取导入消息，提取作业清单并标记已处理消息。"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from ..config import resolve_path
from ..models import AdapterResult, SourceItem
from ..timeutil import fmt, parse
from .base import BaseAdapter, ExecutionContext, registry


class HomeworkAdapter(BaseAdapter):
    type_name = "homework"

    @staticmethod
    def _extract_course(content: str) -> str:
        m = re.search(r"【([^】]+)】", content)
        if m:
            return m.group(1).strip()
        m = re.search(r"课程[:：]\s*([^\s，,。；;]+)", content)
        return m.group(1).strip() if m else ""

    @staticmethod
    def _extract_deadline(content: str) -> str:
        m = re.search(r"截止[:：]?\s*([^\n。；;]+)", content)
        if not m:
            m = re.search(r"(\d{1,2}月\d{1,2}日(?:\d{1,2}[:：]\d{2})?)", content)
        return m.group(1).strip() if m else ""

    def fetch(self, task: dict, context: ExecutionContext) -> AdapterResult:
        cfg: Dict[str, Any] = json.loads(task.get("source_config") or "{}")
        source = cfg.get("source", "import")
        if source != "import":
            raise RuntimeError("当前演示环境仅启用导入群消息记录，实际部署可替换为授权接口。")

        path = resolve_path(cfg.get("source_file", "data/group_messages.json"))
        messages: List[Dict[str, Any]] = json.loads(Path(path).read_text(encoding="utf-8"))
        teachers = set(cfg.get("teacher_names") or [])

        progress = context.db.one(
            "SELECT last_processed_at FROM task_progress WHERE task_id = ?", (context.task_id,)
        )
        last_at = parse(progress["last_processed_at"]) if progress and progress.get("last_processed_at") else None

        fresh: List[Dict[str, Any]] = []
        for msg in messages:
            if msg.get("role") != "teacher":
                continue
            if teachers and msg.get("sender") not in teachers:
                continue
            ts = parse(msg["timestamp"])
            if ts > context.scheduled_at:
                continue
            if last_at and ts <= last_at:
                continue
            fresh.append(msg)

        fresh.sort(key=lambda m: parse(m["timestamp"]))
        items: List[Dict[str, Any]] = []
        missing: List[str] = []
        for msg in fresh:
            course = self._extract_course(msg.get("content", ""))
            deadline = self._extract_deadline(msg.get("content", ""))
            content = re.sub(r"^【[^】]+】", "", msg.get("content", "")).strip()
            if not course:
                missing.append(f"{msg['id']}：课程字段未提供")
            if not deadline:
                missing.append(f"{msg['id']}：截止时间内未提供")
            items.append(
                {
                    "message_id": msg["id"],
                    "sender": msg.get("sender", ""),
                    "timestamp": msg["timestamp"],
                    "course": course or "未提供",
                    "content": content,
                    "deadline": deadline or "未提供",
                    "original_message": msg.get("content", ""),
                }
            )

        if not items:
            missing.append("本次无新增教师消息，未生成重复提醒。")

        last_processed = max((parse(m["timestamp"]) for m in fresh), default=last_at)
        source_item = SourceItem(
            kind="group_message",
            title="导入的群消息记录",
            url=f"file:///{path.as_posix()}",
            published_at=fmt(last_processed) if last_processed else "",
            raw={"new_message_ids": [m["id"] for m in fresh]},
        )
        return AdapterResult(
            title="群内作业检查清单",
            data={
                "items": items,
                "last_processed_at": fmt(last_processed) if last_processed else "",
                "new_count": len(items),
            },
            sources=[source_item],
            missing_fields=missing,
            metadata={
                "source_mode": "import",
                "processed_message_ids": [m["id"] for m in fresh],
                "deduplication": "processed_messages(task_id, source_message_id)",
            },
        )


registry.register(HomeworkAdapter())
