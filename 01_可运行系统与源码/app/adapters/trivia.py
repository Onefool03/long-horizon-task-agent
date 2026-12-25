"""每日冷知识适配器：支持真实在线中文知乎日报与 RSS 趣味科普源，也保留本地样例库。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List

from ..config import resolve_path
from ..models import AdapterResult, SourceItem
from .base import BaseAdapter, ExecutionContext, registry
from .online import clean_text, fetch_json, fetch_rss

ZHIHU_DAILY_API = "https://daily.zhihu.com/api/4/news/latest"


class TriviaAdapter(BaseAdapter):
    type_name = "trivia"

    def _fetch_zhihu_daily(
        self, cfg: Dict[str, Any], day: Any, max_items: int
    ) -> tuple[List[Dict[str, Any]], List[SourceItem], str]:
        """读取知乎日报真实中文文章与正文摘要，不改写原意。"""
        api = str(cfg.get("feed_url") or ZHIHU_DAILY_API)
        timeout = int(cfg.get("timeout_seconds", 15))
        payload = fetch_json(api, timeout)
        stories = payload.get("stories") or []
        if not stories:
            raise RuntimeError(f"知乎日报接口未返回可用文章（{api}）")
        # 知乎日报的 latest 是“最近一期”，不是在零点准时切换的日历。
        # 例如 12-25 00:28 接口的 date 仍是 20261224。必须先核对期号日期，
        # 否则会把前一天的冷知识贴上今天的标题并保存。
        published_date = str(payload.get("date") or "").strip()
        expected_date = day.strftime("%Y%m%d")
        if published_date != expected_date:
            actual = (
                f"{published_date[:4]}-{published_date[4:6]}-{published_date[6:8]}"
                if len(published_date) == 8 and published_date.isdigit()
                else (published_date or "未知")
            )
            raise RuntimeError(
                f"知乎日报最新一期仍是 {actual}（接口 date={published_date or '空'}），"
                f"尚未发布 {day.isoformat()} 的内容；为避免把前一天文章标成今天，"
                "本次不保存。知乎日报不是零点换期，请待其更新后再执行。"
            )
        items: List[Dict[str, Any]] = []
        sources: List[SourceItem] = []
        for story in stories[:max_items]:
            sid = story.get("id")
            title = clean_text(str(story.get("title") or ""))
            hint = clean_text(str(story.get("hint") or ""))
            link = str(story.get("url") or (f"https://daily.zhihu.com/story/{sid}" if sid else ""))
            if not title or not link:
                continue
            detail = hint or title
            raw: Dict[str, Any] = {"id": sid, "title": title, "hint": hint, "url": link}
            if sid and cfg.get("fetch_body", True):
                try:
                    article = fetch_json(f"https://daily.zhihu.com/api/4/news/{sid}", timeout)
                    raw_body = re.sub(
                        r"<(script|style)[^>]*>.*?</\1>",
                        "",
                        str(article.get("body") or ""),
                        flags=re.S | re.I,
                    )
                    body = clean_text(raw_body)
                    marker = "查看知乎原文"
                    if marker in body:
                        body = body.split(marker, 1)[1].strip()
                    if body:
                        detail = body
                        raw["body_excerpt"] = body[:200]
                except Exception:
                    # 正文接口不可用时保留标题与作者提示，不编造正文
                    pass
            items.append(
                {
                    "title": title,
                    "category": "知乎日报 · 冷知识",
                    "detail": detail,
                    "date": day.isoformat(),
                    "url": link,
                    "published_at": published_date,
                }
            )
            sources.append(
                SourceItem(
                    kind="trivia",
                    title=title,
                    url=link,
                    published_at=published_date,
                    raw=raw,
                )
            )
        if not items:
            raise RuntimeError(f"知乎日报接口返回的条目均不可解析（{api}）")
        return items, sources, api

    def fetch(self, task: dict, context: ExecutionContext) -> AdapterResult:
        cfg: Dict[str, Any] = json.loads(task.get("source_config") or "{}")
        source = cfg.get("source", "fixture")
        day = context.scheduled_at.date()
        day_key = day.strftime("%d")
        max_items = int(cfg.get("max_items", 3))

        if source == "zhihu_daily" or (isinstance(source, str) and "daily.zhihu.com" in source):
            items, sources, api_url = self._fetch_zhihu_daily(cfg, day, max_items)
            return AdapterResult(
                title=f"每日冷知识（{day.month} 月 {day.day} 日）",
                data={"date": day.isoformat(), "day_key": day_key, "items": items, "item_count": len(items)},
                sources=sources,
                missing_fields=[],
                metadata={
                    "source_mode": "zhihu_daily",
                    "feed_url": api_url,
                    "publisher": "知乎日报",
                    "data_note": "知乎日报真实中文文章与正文摘要，保留原文链接与发布日期",
                },
            )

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
                        "category": publisher or "趣味知识",
                        "detail": detail,
                        "date": day.isoformat(),
                        "url": row["link"],
                        "published_at": row["published_at"],
                    }
                )
                sources.append(
                    SourceItem(
                        kind="trivia",
                        title=row["title"],
                        url=row["link"],
                        published_at=row["published_at"],
                        raw=row,
                    )
                )
            return AdapterResult(
                title=f"每日冷知识（{day.month} 月 {day.day} 日）",
                data={"date": day.isoformat(), "day_key": day_key, "items": items, "item_count": len(items)},
                sources=sources,
                missing_fields=[],
                metadata={
                    "source_mode": "rss",
                    "feed_url": feed_url,
                    "publisher": publisher,
                    "data_note": "真实在线 RSS 趣味科普，保留原文链接与发布时间",
                },
            )

        fixture_path = resolve_path(cfg.get("fixture_file", "data/trivia_fixture.json"))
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
                    kind="trivia",
                    title=f"{day_key} 冷知识 · {fact.get('title', '')}",
                    url=f"https://trivia.example.edu.cn/facts/{day_key}",
                    published_at=day.isoformat(),
                    raw=dict(fact, day_key=day_key),
                )
            )
        else:
            missing.append(f"本地冷知识样例库未收录日号 {day_key} 的条目。")

        return AdapterResult(
            title=f"每日冷知识（{day.month} 月 {day.day} 日）",
            data={"date": day.isoformat(), "day_key": day_key, "items": items, "item_count": len(items)},
            sources=sources,
            missing_fields=missing,
            metadata={
                "source_mode": "fixture",
                "fixture_file": fixture_path.name,
                "data_note": "本地冷知识样例库，01-31 每日一条，按日号轮换",
            },
        )


registry.register(TriviaAdapter())
