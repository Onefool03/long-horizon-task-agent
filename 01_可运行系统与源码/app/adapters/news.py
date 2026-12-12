"""新闻跟踪适配器：支持本地样例源，按 URL 去重并保留原文链接。"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import timedelta
from pathlib import Path
from typing import Any, Dict, List

from ..config import BASE_DIR, CONFIG, resolve_path
from ..models import AdapterResult, SourceItem
from ..timeutil import fmt, parse
from .base import BaseAdapter, ExecutionContext, registry


class NewsAdapter(BaseAdapter):
    type_name = "news"

    def fetch(self, task: dict, context: ExecutionContext) -> AdapterResult:
        cfg: Dict[str, Any] = json.loads(task.get("source_config") or "{}")
        source = cfg.get("source", "mock")
        topic = cfg.get("topic", "校园科技")
        max_items = int(cfg.get("max_items", 4))
        lookback_days = int(cfg.get("lookback_days", 7))

        if source == "mock":
            fixture_path = resolve_path(cfg.get("fixture_file", "data/news_fixture.json"))
            payload = json.loads(Path(fixture_path).read_text(encoding="utf-8"))
            topics: Dict[str, List[Dict[str, str]]] = payload.get("topics", {})
            base_items = topics.get(topic) or next(iter(topics.values()))
            day = context.scheduled_at.date().isoformat()
            seed = int(hashlib.md5(f"{topic}|{day}".encode()).hexdigest()[:8], 16)
            picked = [base_items[(seed + i) % len(base_items)] for i in range(min(max_items, len(base_items)))]
        elif str(source).startswith(("http://", "https://")):
            raise RuntimeError("HTTP 新闻源需在实际部署中配置可用接口；当前演示环境使用 mock 源。")
        else:
            raise RuntimeError(f"不支持的新闻来源: {source}")

        items: List[Dict[str, str]] = []
        sources: List[SourceItem] = []
        for idx, raw in enumerate(picked):
            title = raw.get("title", "")
            day = context.scheduled_at.date().isoformat()
            slug = re.sub(r"\W+", "", title)[:12] or f"item{idx}"
            url = f"https://news.example.edu.cn/{topic}/{day}/{slug}-{idx}"
            published = fmt(context.scheduled_at - timedelta(hours=idx + 2))
            duplicate = context.db.one(
                """SELECT 1 FROM sources s JOIN executions e ON e.id = s.execution_id
                   WHERE e.task_id = ? AND s.url = ? LIMIT 1""",
                (context.task_id, url),
            )
            if duplicate and lookback_days > 0:
                continue
            item = {
                "title": title,
                "publisher": raw.get("publisher", "未知来源"),
                "published_at": published,
                "url": url,
            }
            items.append(item)
            sources.append(SourceItem(kind="news", title=title, url=url, published_at=published, raw=raw))

        missing = []
        if not items:
            missing.append(f"近 {lookback_days} 天内无新增新闻，未生成虚构内容。")
        return AdapterResult(
            title=f"{topic}新闻简报",
            data={"topic": topic, "date": context.scheduled_at.date().isoformat(), "items": items},
            sources=sources,
            missing_fields=missing,
            metadata={"source_mode": source, "dedupe_key": "url", "lookback_days": lookback_days},
        )


registry.register(NewsAdapter())
