"""五大联赛赛事速览适配器：通过 ESPN 公开 Scoreboard 真实接口查询所选联赛赛程与赛果。"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from ..models import AdapterResult, SourceItem
from ..timeutil import fmt, now
from .base import BaseAdapter, ExecutionContext, registry
from .online import fetch_json

DEFAULT_SOURCE = "https://site.api.espn.com/apis/site/v2/sports"
DEFAULT_LEAGUES = ["eng.1", "esp.1", "nba", "chn.1"]
LEAGUES: Dict[str, Dict[str, str]] = {
    "eng.1": {"name": "英超", "full": "英格兰足球超级联赛", "path": "soccer/eng.1"},
    "esp.1": {"name": "西甲", "full": "西班牙足球甲级联赛", "path": "soccer/esp.1"},
    "nba": {"name": "NBA", "full": "美国职业篮球联赛", "path": "basketball/nba"},
    "chn.1": {"name": "中超", "full": "中国足球协会超级联赛", "path": "soccer/chn.1"},
}
CST = timezone(timedelta(hours=8))


def _to_cst(value: str) -> str:
    """把 ESPN 的 UTC 时间转换为北京时间字符串。"""
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.astimezone(CST).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return value


def _parse_match(event: dict, code: str) -> Dict[str, Any]:
    comp = (event.get("competitions") or [{}])[0]
    teams = {c.get("homeAway"): c for c in comp.get("competitors", []) if c.get("type") == "team"}
    home = teams.get("home") or {}
    away = teams.get("away") or {}
    status = event.get("status") or comp.get("status") or {}
    stype = status.get("type") or {}
    state = stype.get("state") or "pre"
    links = event.get("links") or []
    return {
        "id": str(event.get("id") or ""),
        "league": code,
        "league_name": LEAGUES[code]["name"],
        "home": (home.get("team") or {}).get("displayName") or home.get("team", {}).get("name") or "待定",
        "away": (away.get("team") or {}).get("displayName") or away.get("team", {}).get("name") or "待定",
        "home_score": home.get("score", ""),
        "away_score": away.get("score", ""),
        "score": f"{home.get('score', '-')} : {away.get('score', '-')}" if state in ("in", "post") else "",
        "state": state,
        "status": stype.get("shortDetail") or stype.get("description") or "",
        "start_time": _to_cst(event.get("date") or comp.get("date") or ""),
        "venue": (comp.get("venue") or {}).get("fullName") or "",
        "link": links[0].get("href", "") if links else "",
        "display": (
            f"{(home.get('team') or {}).get('displayName', '待定')} "
            f"{home.get('score', '-')} : {away.get('score', '-')} "
            f"{(away.get('team') or {}).get('displayName', '待定')}"
            if state in ("in", "post")
            else f"{(away.get('team') or {}).get('displayName', '待定')} @ "
                 f"{(home.get('team') or {}).get('displayName', '待定')}"
        ),
    }


class SportsAdapter(BaseAdapter):
    """按所选联赛获取真实赛程与比分；接口异常或暂无赛程均如实标注，不生成模拟数据。"""

    type_name = "sports"

    def fetch(self, task: dict, context: ExecutionContext) -> AdapterResult:
        cfg: Dict[str, Any] = json.loads(task.get("source_config") or "{}")
        source = str(cfg.get("source") or DEFAULT_SOURCE).strip().rstrip("/")
        timeout = int(cfg.get("timeout_seconds") or 15)
        max_items = int(cfg.get("max_items_per_league") or 5)
        requested = cfg.get("leagues") or DEFAULT_LEAGUES
        if isinstance(requested, str):
            requested = [s.strip() for s in requested.replace("，", ",").split(",") if s.strip()]
        codes: List[str] = []
        for code in requested:
            key = str(code).strip().lower()
            if key not in LEAGUES:
                raise ValueError(f"不支持的联赛: {code}")
            if key not in codes:
                codes.append(key)
        if not codes:
            raise ValueError("至少选择一个联赛")

        local_now = now().astimezone(CST)
        today_label = local_now.strftime("%Y-%m-%d")
        sources: List[SourceItem] = []
        missing: List[str] = []
        groups: List[Dict[str, Any]] = []
        empty_leagues: List[str] = []
        failed_leagues: List[str] = []
        total = 0

        for code in codes:
            path = LEAGUES[code]["path"]
            url = f"{source}/{path}/scoreboard"
            try:
                payload = fetch_json(url, timeout)
                events = sorted(payload.get("events") or [], key=lambda e: e.get("date") or "")
            except RuntimeError as exc:
                missing.append(f"{LEAGUES[code]['name']}（接口不可用：{exc}）")
                failed_leagues.append(code)
                sources.append(SourceItem(
                    kind="sports",
                    title=f"{LEAGUES[code]['name']}赛事（接口不可用）",
                    url=url,
                    published_at=today_label,
                    raw={"events": []},
                ))
                continue

            # 优先展示今日（北京时间）赛事；当日休赛时如实展示 ESPN 当前赛程窗口并标注日期
            today_events = [e for e in events if _to_cst(e.get("date") or "").startswith(today_label)]
            if today_events:
                window, picked = "today", today_events
                date_label = today_label
            elif events:
                window, picked = "latest", events
                first = _to_cst(events[0].get("date") or "")[:10]
                last = _to_cst(events[-1].get("date") or "")[:10]
                date_label = first if first == last else f"{first} ~ {last}"
            else:
                window, picked, date_label = "empty", [], today_label
                empty_leagues.append(code)
                sources.append(SourceItem(
                    kind="sports",
                    title=f"{LEAGUES[code]['name']}赛事（暂无赛程）",
                    url=url,
                    published_at=today_label,
                    raw={"events": []},
                ))
                continue

            matches = [_parse_match(e, code) for e in picked][:max_items]
            total += len(matches)
            groups.append({
                "code": code,
                "name": LEAGUES[code]["name"],
                "full": LEAGUES[code]["full"],
                "window": window,
                "date": date_label,
                "matches": matches,
            })
            sources.append(SourceItem(
                kind="sports",
                title=f"{LEAGUES[code]['name']}赛事（{date_label}，{len(matches)} 场）",
                url=url,
                published_at=date_label,
                raw=payload,
            ))

        if total == 0:
            raise RuntimeError("所选联赛接口均未返回可用赛程数据，请检查网络或稍后重试")

        all_matches = [m for g in groups for m in g["matches"]]
        data = {
            "date": local_now.strftime("%Y-%m-%d"),
            "leagues": codes,
            "league_names": {c: LEAGUES[c]["name"] for c in codes},
            "groups": groups,
            "matches": all_matches,
            "total_matches": total,
            "empty_leagues": empty_leagues,
            "failed_leagues": failed_leagues,
            "source_mode": "espn_scoreboard",
            "updated_at": fmt(now()),
        }
        title = f"每日五大联赛赛事速览（{' / '.join(LEAGUES[c]['name'] for c in codes)}）"
        return AdapterResult(
            title=title,
            data=data,
            sources=sources,
            missing_fields=missing,
            metadata={
                "source_mode": "espn_scoreboard",
                "leagues": codes,
                "total_matches": total,
                "data_note": "ESPN 公开 Scoreboard 真实赛程与比分，比赛时间为北京时间（UTC+8）",
            },
        )


registry.register(SportsAdapter())
