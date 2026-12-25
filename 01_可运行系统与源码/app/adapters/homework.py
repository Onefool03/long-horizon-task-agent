"""群聊待办总结适配器：真实三端群聊只读总结优先，本地 fixture 兜底。

数据来源分两路，由 source_config.source 决定：

1. ``dsbridge`` —— 真实通道（首选）
   调用本地桥接脚本 ``tools/dsh_chat_review_bridge.py``，逐端读取当前电脑可见的
   微信 / 钉钉 / QQ 群聊，提取「与当前登录账号有关」的待办 / 截止时间 / 作业通知，
   聚合为「今晚需要完成的事情」清单。未登录 / 未接入的端如实标注跳过。

2. ``import`` —— 本地 fixture 兜底
   读取 ``data/group_messages.json``（离线演示用）。仅当真实通道未配置、桥接失败
   或桌面不可用时回退，结果通过 ``metadata.source_mode`` 标注，不与真实结果混用。

无论哪一路，适配器都遵循只读边界：不发送 / 转发 / 删除 / 下载，不点击业务按钮，
字段缺失时原样列入 missing_fields，不编造。
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List

from ..config import resolve_path
from ..models import AdapterResult, SourceItem
from ..timeutil import fmt, parse
from .base import BaseAdapter, ExecutionContext, registry

DEFAULT_BRIDGE_SCRIPT = "tools/dsh_chat_review_bridge.py"

APP_LABELS = {"wechat": "微信", "dingtalk": "钉钉", "qq": "QQ"}


class HomeworkAdapter(BaseAdapter):
    type_name = "homework"
    # Subclasses such as TodoReminderAdapter may render a blocked/unavailable
    # result as an honest interactive status instead of falling back to fixture.
    accept_blocked_review = False
    result_title = "今晚待办总结"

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

    # ------------------------------------------------------------------ #
    # 真实通道：委托 DSH 三端只读总结
    # ------------------------------------------------------------------ #
    def _run_dsbridge(self, cfg: Dict[str, Any], context: ExecutionContext) -> Dict[str, Any]:
        script = resolve_path(cfg.get("dsh_bridge", DEFAULT_BRIDGE_SCRIPT))
        if not script.exists():
            raise RuntimeError(f"DSH 桥接脚本不存在：{script}")

        python = str(Path(".").resolve() / ".venv_runtime" / "python.exe")
        cmd = [
            python, str(script),
            "--scheduled-at", context.scheduled_at.isoformat(),
            "--task-id", context.task_id,
            "--max-age-seconds", str(int(cfg.get("max_export_age_seconds", 86400))),
        ]
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, encoding="utf-8",
                timeout=int(cfg.get("bridge_timeout_seconds", 120)),
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"DSH 桥接脚本超时（>{cfg.get('bridge_timeout_seconds', 120)}s）") from exc
        if proc.returncode != 0:
            raise RuntimeError(f"DSH 桥接脚本退出码 {proc.returncode}: {proc.stderr.strip()[:300]}")

        try:
            result = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"DSH 桥接脚本输出非 JSON: {proc.stdout.strip()[:200]}") from exc

        status = result.get("status")
        if status not in ("ok", "partial", "blocked", "error"):
            raise RuntimeError(f"DSH 桥接脚本返回未知状态: {status}")
        allowed = ("ok", "partial", "blocked") if self.accept_blocked_review else ("ok", "partial")
        if status not in allowed:
            raise RuntimeError(f"三端群聊不可用（{status}）: {result.get('reason')}")
        return result

    def _fetch_dsbridge(self, cfg: Dict[str, Any], context: ExecutionContext) -> AdapterResult:
        result = self._run_dsbridge(cfg, context)
        channels: List[Dict[str, Any]] = result.get("channels") or []
        teachers = set(cfg.get("teacher_names") or [])

        items: List[Dict[str, Any]] = []
        missing: List[str] = []
        channel_summary: List[Dict[str, Any]] = []
        scheduled_at = parse(context.scheduled_at)

        for ch in channels:
            app = ch.get("app", "")
            label = APP_LABELS.get(app, app)
            channel_status = ch.get("status", "blocked")
            if channel_status not in ("ok",):
                reason = ch.get("reason") or ("未登录或未接入自动读取" if channel_status == "blocked" else "读取不可用")
                channel_summary.append({"app": app, "status": channel_status,
                                        "account": ch.get("account", ""),
                                        "scope": ch.get("scope", ""),
                                        "reason": reason})
                if channel_status == "error":
                    missing.append(f"{label}：读取失败（{reason}），本次跳过。")
                else:
                    missing.append(f"{label}：{reason}，本次跳过。")
                continue

            msgs = ch.get("messages") or []
            fresh: List[Dict[str, Any]] = []
            for msg in msgs:
                # 若限定发送者（teacher_names）则过滤，默认不限
                if teachers and msg.get("sender") not in teachers:
                    continue
                ts = parse(msg.get("timestamp", "")) if msg.get("timestamp") else None
                if ts and ts > scheduled_at:
                    continue
                fresh.append(msg)
            fresh.sort(key=lambda m: parse(m.get("timestamp", "")))

            for msg in fresh:
                content = msg.get("content", "")
                course = self._extract_course(content)
                deadline = msg.get("due") or self._extract_deadline(content)
                body = re.sub(r"^【[^】]+】", "", content).strip()
                items.append({
                    "message_id": msg.get("id", ""),
                    "app": app,
                    "app_label": label,
                    "sender": msg.get("sender", ""),
                    "timestamp": msg.get("timestamp", ""),
                    "kind": msg.get("kind", "other"),
                    "account": ch.get("account", ""),
                    "scope": ch.get("scope", ""),
                    "course": course or "",
                    "content": body,
                    "deadline": deadline,
                    "original_message": content,
                })
            channel_summary.append({"app": app, "status": "ok",
                                    "account": ch.get("account", ""),
                                    "scope": ch.get("scope", ""),
                                    "count": len(fresh),
                                    "exported_at": ch.get("exported_at", "")})

        # 待办项排序：有截止时间的在前，再按时间升序
        items.sort(key=lambda i: (i["deadline"] == "", parse(i["timestamp"])))

        source_item = SourceItem(
            kind="chat_review",
            title="三端群聊只读总结（DSH wechat-conversation-review）",
            url="",
            published_at=result.get("reviewed_at", ""),
            raw={"channels": channel_summary},
        )
        return AdapterResult(
            title=self.result_title,
            data={
                "items": items,
                "channels": channel_summary,
                "new_count": len(items),
                "todo_count": sum(1 for i in items if i["kind"] in ("todo", "deadline", "homework")),
                "reviewed_at": result.get("reviewed_at", ""),
                "data_origin": result.get("data_origin", "dsh_skill_export"),
                "data_age_seconds": result.get("data_age_seconds"),
                "stale_after_seconds": result.get("stale_after_seconds"),
                "skill": "wechat-conversation-review",
            },
            sources=[source_item],
            missing_fields=missing,
            metadata={
                "source_mode": "dsbridge",
                "bridge_status": result.get("status"),
                "deduplication": "processed_messages(task_id, source_message_id)",
            },
        )

    # ------------------------------------------------------------------ #
    # 兜底通道：本地 fixture
    # ------------------------------------------------------------------ #
    def _fetch_import(self, cfg: Dict[str, Any], context: ExecutionContext) -> AdapterResult:
        path = resolve_path(cfg.get("source_file", "data/group_messages.json"))
        messages: List[Dict[str, Any]] = json.loads(Path(path).read_text(encoding="utf-8"))
        teachers = set(cfg.get("teacher_names") or [])

        progress = context.db.one(
            "SELECT last_processed_at FROM task_progress WHERE task_id = ?", (context.task_id,)
        )
        last_at = parse(progress["last_processed_at"]) if progress and progress.get("last_processed_at") else None

        fresh: List[Dict[str, Any]] = []
        scheduled_at = parse(context.scheduled_at)
        for msg in messages:
            if msg.get("role") != "teacher":
                continue
            if teachers and msg.get("sender") not in teachers:
                continue
            ts = parse(msg["timestamp"])
            if ts > scheduled_at:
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
                missing.append(f"{msg['id']}：截止时间未提供")
            items.append({
                "message_id": msg["id"],
                "app": "fixture",
                "app_label": "本地样例",
                "sender": msg.get("sender", ""),
                "timestamp": msg["timestamp"],
                "kind": "homework",
                "course": course or "未提供",
                "content": content,
                "deadline": deadline or "未提供",
                "original_message": msg.get("content", ""),
            })

        if not items:
            missing.append("本次无新增待办消息，未生成重复提醒。")

        last_processed = max((parse(m["timestamp"]) for m in fresh), default=last_at)
        source_item = SourceItem(
            kind="group_message",
            title="本地演示群消息（fixture 兜底）",
            url=f"file:///{path.as_posix()}",
            published_at=fmt(last_processed) if last_processed else "",
            raw={"new_message_ids": [m["id"] for m in fresh]},
        )
        return AdapterResult(
            title="今晚待办总结",
            data={
                "items": items,
                "last_processed_at": fmt(last_processed) if last_processed else "",
                "new_count": len(items),
                "todo_count": len(items),
            },
            sources=[source_item],
            missing_fields=missing,
            metadata={
                "source_mode": "import",
                "processed_message_ids": [m["id"] for m in fresh],
                "deduplication": "processed_messages(task_id, source_message_id)",
            },
        )

    # ------------------------------------------------------------------ #
    # 入口
    # ------------------------------------------------------------------ #
    def fetch(self, task: dict, context: ExecutionContext) -> AdapterResult:
        cfg: Dict[str, Any] = json.loads(task.get("source_config") or "{}")
        source = cfg.get("source", "import")

        if source == "dsbridge":
            try:
                return self._fetch_dsbridge(cfg, context)
            except Exception as exc:  # 真实通道失败 → 回退 fixture
                fallback = self._fetch_import(cfg, context)
                fallback.missing_fields.append(
                    f"三端群聊读取失败，已回退本地 fixture：{type(exc).__name__}: {exc}"
                )
                fallback.metadata["source_mode"] = "import_fallback"
                fallback.metadata["bridge_error"] = f"{type(exc).__name__}: {exc}"
                return fallback

        if source == "import":
            return self._fetch_import(cfg, context)

        raise RuntimeError(
            f"未知的 homework 数据源 {source!r}；可选 'dsbridge'（三端群聊只读总结）或 'import'（本地 fixture）。"
        )


registry.register(HomeworkAdapter())
