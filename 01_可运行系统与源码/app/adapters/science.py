"""每日科普适配器：支持真实在线 RSS 科普源，也保留本地样例库用于离线验收。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from ..config import resolve_path
from ..models import AdapterResult, SourceItem
from .base import BaseAdapter, ExecutionContext, registry
from .online import fetch_rss


class ScienceAdapter(BaseAdapter):
    type_name = "science"

    def fetch(self, task: dict, context: ExecutionContext) -> AdapterResult:
        cfg: Dict[str, Any] = json.loads(task.get("source_config") or "{}")
        source = cfg.get("source", "fixture")
        day = context.scheduled_at.date()
        day_key = day.strftime("%d")
        max_items = int(cfg.get("max_items", 3))

        if str(source).startswith(("http://", "https://")) or source == "rss":
            feed_url = str(cfg.get("feed_url") or source)
            rows, publisher = fetch_rss(feed_url, int(cfg.get("timeout_seconds", 15)))
            items: List[Dict[str, Any]] = []
            sources: List[SourceItem] = []
            for row in rows[:max_items]:
                detail = row["description"] or row["title"]
                items.append(
                    {
                        "title": row["title"],
                        "category": publisher or "科普资讯",
                        "detail": detail,
                        "date": day.isoformat(),
                        "url": row["link"],
                        "published_at": row["published_at"],
                    }
                )
                sources.append(
                    SourceItem(
                        kind="science",
                        title=row["title"],
                        url=row["link"],
                        published_at=row["published_at"],
                        raw=row,
                    )
                )
            return AdapterResult(
                title=f"每日科普（{day.month} 月 {day.day} 日）",
                data={"date": day.isoformat(), "day_key": day_key, "items": items, "item_count": len(items)},
                sources=sources,
                missing_fields=[],
                metadata={
                    "source_mode": "rss",
                    "feed_url": feed_url,
                    "publisher": publisher,
                    "data_note": "真实在线 RSS 科普资讯，保留原文链接与发布时间",
                },
            )

        fixture_path = resolve_path(cfg.get("fixture_file", "data/science_fixture.json"))
        payload = json.loads(Path(fixture_path).read_text(encoding="utf-8"))
        facts: Dict[str, Dict[str, Any]] = payload.get("facts", {})
        fact = facts.get(day_key)
        items = []
        sources = []
        missing: List[str] = []

        if fact:
            item = {
                "title": str(fact.get("title", "")),
                "category": str(fact.get("category", "")),
                "detail": str(fact.get("detail", "")),
                "date": day.isoformat(),
            }
            items.append(item)
            sources.append(
                SourceItem(
                    kind="science",
                    title=f"{day_key} 科普 · {fact.get('title', '')}",
                    url=f"https://science.example.edu.cn/facts/{day_key}",
                    published_at=day.isoformat(),
                    raw=dict(fact, day_key=day_key),
                )
            )
        else:
            missing.append(f"本地科普样例库未收录日号 {day_key} 的条目。")

        return AdapterResult(
            title=f"每日科普（{day.month} 月 {day.day} 日）",
            data={"date": day.isoformat(), "day_key": day_key, "items": items, "item_count": len(items)},
            sources=sources,
            missing_fields=missing,
            metadata={
                "source_mode": "fixture",
                "fixture_file": fixture_path.name,
                "data_note": "本地科普样例库，01-31 每日一条，按日号轮换",
            },
        )


registry.register(ScienceAdapter())
