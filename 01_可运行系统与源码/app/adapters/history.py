"""历史上的今天适配器：支持真实在线中文历史接口，也保留英文接口与本地样例库。"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Tuple

from ..config import resolve_path
from ..models import AdapterResult, SourceItem
from .base import BaseAdapter, ExecutionContext, registry
from .online import fetch_json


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


CN_EVENT_RE = re.compile(r"^(\d{4})年(\d{1,2})月(\d{1,2})日\s*(.+)$")


class HistoryAdapter(BaseAdapter):
    type_name = "history"

    def _fetch_cn_online(
        self, cfg: Dict[str, Any], day: date, max_items: int
    ) -> Tuple[List[Dict[str, Any]], List[SourceItem], str]:
        """读取 api.brtl.cn 真实中文「历史上的今天」接口（只返回接口服务器当天的事件）。"""
        url = str(cfg.get("source") or "https://api.brtl.cn/api/history").strip()
        payload = fetch_json(url, int(cfg.get("timeout_seconds", 15)))
        rows = payload.get("data") or []
        if payload.get("code") not in (None, 200) or not isinstance(rows, list) or not rows:
            raise RuntimeError(f"中文历史接口未返回可用事件（{url}）：{str(payload)[:160]}")

        items: List[Dict[str, Any]] = []
        sources: List[SourceItem] = []
        for raw in rows[:max_items]:
            text_raw = str(raw).strip()
            m = CN_EVENT_RE.match(text_raw)
            if not m:
                continue
            year, mm, dd, event = m.group(1), int(m.group(2)), int(m.group(3)), m.group(4).strip()
            if not event:
                continue
            items.append(
                {
                    "year": year,
                    "title": event[:90] + ("…" if len(event) > 90 else ""),
                    "detail": event,
                    "category": "历史事件",
                    "date": f"{mm:02d}-{dd:02d}",
                    "url": url,
                }
            )
            sources.append(
                SourceItem(
                    kind="history",
                    title=f"{year} · {event[:60]}",
                    url=url,
                    published_at=f"{year}-{mm:02d}-{dd:02d}",
                    raw={"source": url, "text": text_raw},
                )
            )
        if not items:
            raise RuntimeError(f"中文历史接口返回的条目均不可解析（{url}）")

        return items, sources, url

    def _fetch_online(self, cfg: Dict[str, Any], day: date, max_items: int) -> Tuple[List[Dict[str, Any]], List[SourceItem], str]:
        """读取 history.muffinlabs.com 真实历史事件接口（基于维基百科，含原文链接）。"""
        base = str(cfg.get("source") or "https://history.muffinlabs.com/date").strip().rstrip("/")
        url = f"{base}/{day.month}/{day.day}"
        payload = fetch_json(url, int(cfg.get("timeout_seconds", 15)))
        events = ((payload.get("data") or {}).get("Events")) or []
        if not events:
            raise RuntimeError(f"在线历史接口未返回 {day.month}-{day.day} 的事件（{url}）")
        picked = list(events[-max_items:])
        items: List[Dict[str, Any]] = []
        sources: List[SourceItem] = []
        for ev in picked:
            year = str(ev.get("year", ""))
            text = str(ev.get("text", "")).strip()
            if not text:
                continue
            links = ev.get("links") or []
            link = links[0].get("link") if links else ""
            link = link or str(payload.get("url") or url)
            items.append(
                {
                    "year": year,
                    "title": text[:90] + ("…" if len(text) > 90 else ""),
                    "detail": text,
                    "category": "历史事件",
                    "date": day.strftime("%m-%d"),
                }
            )
            sources.append(
                SourceItem(
                    kind="history",
                    title=f"{year} · {text[:60]}",
                    url=link,
                    published_at=day.isoformat(),
                    raw=ev,
                )
            )
        if not items:
            raise RuntimeError(f"在线历史接口返回的条目均不可解析（{url}）")
        return items, sources, url

    def fetch(self, task: dict, context: ExecutionContext) -> AdapterResult:
        cfg: Dict[str, Any] = json.loads(task.get("source_config") or "{}")
        source = cfg.get("source", "fixture")
        max_items = int(cfg.get("max_items", 3))
        day = context.scheduled_at.date()
        month_day = day.strftime("%m-%d")

        if source == "brtl_cn" or (isinstance(source, str) and "api.brtl.cn" in source):
            items, sources, api_url = self._fetch_cn_online(cfg, day, max_items)
            # 该接口没有日期参数，只返回它服务器侧的“今天”。零点刚过时上游可能
            # 仍停留在前一天；此时按计划日期入库会把 24 号的事件标成 25 号。
            # 事件正文自带月日，必须先核对，不能把旧日期数据包一层“今日”标题就保存。
            item_dates = sorted({str(item.get("date") or "") for item in items} - {""})
            if month_day not in item_dates:
                actual = "、".join(item_dates) or "未知日期"
                raise RuntimeError(
                    f"api.brtl.cn 当前仍返回 {actual} 的历史事件，不是计划日期 {month_day}。"
                    f"为避免把旧日期数据记成 {day.isoformat()}，本次不保存；"
                    "该接口只提供服务器当前日期且不接受日期参数，请待其切换后再执行。"
                )
            return AdapterResult(
                title=f"历史上的今天（{month_day}）",
                data={
                    "date": day.isoformat(),
                    "month_day": month_day,
                    "matched_month_day": month_day,
                    "coverage": "exact",
                    "items": items,
                    "item_count": len(items),
                },
                sources=sources,
                missing_fields=[],
                metadata={
                    "source_mode": "history_api_cn",
                    "api_url": api_url,
                    "data_note": "api.brtl.cn 真实中文历史事件接口（已核对事件日期与计划日期一致）",
                },
            )

        if str(source).startswith(("http://", "https://")):
            items, sources, api_url = self._fetch_online(cfg, day, max_items)
            return AdapterResult(
                title=f"历史上的今天（{month_day}）",
                data={
                    "date": day.isoformat(),
                    "month_day": month_day,
                    "matched_month_day": month_day,
                    "coverage": "exact",
                    "items": items,
                    "item_count": len(items),
                },
                sources=sources,
                missing_fields=[],
                metadata={
                    "source_mode": "history_api",
                    "api_url": api_url,
                    "data_note": "history.muffinlabs.com 真实历史事件接口（英文原文，来源链接指向维基百科）",
                },
            )

        fallback = str(cfg.get("fallback", "nearest"))
        fixture_path = resolve_path(cfg.get("fixture_file", "data/history_fixture.json"))
        payload = json.loads(Path(fixture_path).read_text(encoding="utf-8"))
        events: Dict[str, List[Dict[str, Any]]] = payload.get("events", {})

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
