"""历史上的今天适配器：按当天月日取本地样例库事件，未收录时按策略回退并如实标注。"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Tuple

from ..config import resolve_path
from ..models import AdapterResult, SourceItem
from .base import BaseAdapter, ExecutionContext, registry


def _to_date(month_day: str) -> date:
    """把 MM-DD 转成闰年基准日期，用于计算环形距离。"""
    month, day = (int(x) for x in month_day.split("-"))
    return date(2000, month, day)


def _nearest_key(keys: List[str], target: date) -> str:
    """在已收录日期中找与 target 最接近的一个（按年内环形距离）。"""
    best_key, best_gap = "", 366
    for key in keys:
        try:
            gap = abs((_to_date(key) - target).days)
        except ValueError:
            continue
        gap = min(gap, 366 - gap)
        if gap < best_gap:
            best_key, best_gap = key, gap
    return best_key


class HistoryAdapter(BaseAdapter):
    type_name = "history"

    def fetch(self, task: dict, context: ExecutionContext) -> AdapterResult:
        cfg: Dict[str, Any] = json.loads(task.get("source_config") or "{}")
        max_items = int(cfg.get("max_items", 3))
        fallback = str(cfg.get("fallback", "nearest"))
        fixture_path = resolve_path(cfg.get("fixture_file", "data/history_fixture.json"))
        payload = json.loads(Path(fixture_path).read_text(encoding="utf-8"))
        events: Dict[str, List[Dict[str, Any]]] = payload.get("events", {})

        day = context.scheduled_at.date()
        month_day = day.strftime("%m-%d")
        matched, coverage = month_day, "exact"
        picked: List[Dict[str, Any]] = list(events.get(month_day, []))

        if not picked and fallback == "nearest" and events:
            matched = _nearest_key(sorted(events), date(2000, day.month, day.day))
            picked = list(events.get(matched, []))
            coverage = "nearest" if picked else "missing"

        picked = sorted(picked[:max_items], key=lambda e: int(e.get("year") or 0))

        items: List[Dict[str, Any]] = []
        sources: List[SourceItem] = []
        for ev in picked:
            year = ev.get("year")
            title = str(ev.get("title", ""))
            item = {
                "year": year,
                "title": title,
                "detail": str(ev.get("detail", "")),
                "category": str(ev.get("category", "")),
                "date": matched,
            }
            items.append(item)
            sources.append(
                SourceItem(
                    kind="history",
                    title=f"{matched} {title}",
                    url=f"https://history.example.edu.cn/{matched}/{year}",
                    published_at=matched,
                    raw=dict(ev, month_day=matched),
                )
            )

        missing: List[str] = []
        if not items:
            missing.append(f"本地样例库未收录 {month_day} 的历史事件，也未找到可回退的日期。")
        elif coverage == "nearest" and matched != month_day:
            missing.append(
                f"本地样例库未收录 {month_day}，以下为最接近的 {matched} 事件，仅作样例展示，不代表今日历史。"
            )

        return AdapterResult(
            title=f"历史上的今天（{month_day}）",
            data={
                "date": day.isoformat(),
                "month_day": month_day,
                "matched_month_day": matched,
                "coverage": coverage,
                "items": items,
                "item_count": len(items),
            },
            sources=sources,
            missing_fields=missing,
            metadata={
                "source_mode": "fixture",
                "fallback": fallback,
                "fixture_file": fixture_path.name,
                "data_note": "本地样例库，覆盖 12 月全部日期与其余月份代表性日期",
            },
        )


registry.register(HistoryAdapter())
