"""每日待办提醒适配器：通过 DSH ``wechat-conversation-review`` skill 的导出结果取数。

与 ``homework`` 的区别：
- 只认真实通道 ``dsbridge``；三端均不可用或导出过期时诚实返回"未采集到待办"，
  绝不用 local fixture 冒充真实群聊，避免提醒过期/演示事项。
- 保留每个通道的 ok / blocked / error / stale 状态与原因，供交互界面展示。
- 只读：不登录、不发送、不确认、不下载；采集由 DSH skill 完成，本适配器只消费
  部署方导出的只读结果（``data/real_group_messages.json``）。
"""
from __future__ import annotations

import json
from typing import Any, Dict

from ..models import AdapterResult
from ..timeutil import fmt
from .base import BaseAdapter, ExecutionContext, registry
from .homework import HomeworkAdapter

ACTIONABLE_KINDS = {"todo", "deadline", "homework"}


class TodoReminderAdapter(BaseAdapter):
    type_name = "todo"
    _reader = HomeworkAdapter()

    def fetch(self, task: dict, context: ExecutionContext) -> AdapterResult:
        cfg: Dict[str, Any] = json.loads(task.get("source_config") or "{}")
        source = cfg.get("source", "dsbridge")
        if source != "dsbridge":
            raise ValueError(
                f"未知的 todo 数据源 {source!r}；每日待办提醒仅使用 dsbridge（DSH skill 导出），不回退本地样例。"
            )

        # 复用已验证的桥接调用与字段规整，但允许 blocked 形成可展示的结果。
        self._reader.accept_blocked_review = True
        self._reader.result_title = "每日待办提醒"
        try:
            result = self._reader._fetch_dsbridge(cfg, context)
        except Exception as exc:  # 桥接缺失 / 超时 / 异常：保留失败信息给交互界面
            return AdapterResult(
                title="每日待办提醒",
                data={
                    "items": [],
                    "channels": [],
                    "new_count": 0,
                    "todo_count": 0,
                    "reminder_date": fmt(context.scheduled_at).split("T")[0],
                    "skill": "wechat-conversation-review",
                    "data_origin": "dsh_skill_export",
                    "collection_status": "error",
                    "error": f"{type(exc).__name__}: {exc}",
                },
                sources=[],
                missing_fields=[f"三端只读总结暂不可用：{type(exc).__name__}: {exc}"],
                metadata={
                    "source_mode": "dsbridge",
                    "bridge_status": "error",
                    "bridge_error": f"{type(exc).__name__}: {exc}",
                    "skill": "wechat-conversation-review",
                },
            )

        result.title = "每日待办提醒"
        data = result.data
        allowed = set(cfg.get("include_kinds") or ACTIONABLE_KINDS)
        items = [item for item in data.get("items", []) if item.get("kind", "todo") in allowed]
        data["items"] = items
        data["new_count"] = len(items)
        data["todo_count"] = len(items)
        data["reminder_date"] = fmt(context.scheduled_at).split("T")[0]
        data["collection_status"] = result.metadata.get("bridge_status", "ok")
        data["skill"] = "wechat-conversation-review"
        data["channels"] = data.get("channels", [])
        if not items:
            ok_channels = [c.get("app") for c in data["channels"] if c.get("status") == "ok"]
            if not ok_channels:
                result.missing_fields.append(
                    "本次没有可用通道：微信/钉钉/QQ 的只读总结未接入、未授权、未登录，或上次技能导出已过期。"
                    "请先在 DSH 中授予桌面读取权限并重新运行『查看QQ、微信、钉钉』技能。"
                )
            else:
                result.missing_fields.append("本次已读取的通道没有发现可行动待办。")
        result.metadata["skill"] = "wechat-conversation-review"
        return result


registry.register(TodoReminderAdapter())
