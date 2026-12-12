"""艾宾浩斯间隔重复：新词学习与复习节点计算。

口径
- 新词当天记为 stage=0；之后按 1、2、4、7、15、30 天的间隔安排 6 次复习。
- 每次复习成功后 stage 加 1，下一次复习日 = 本次复习日 + 对应间隔（不按首次学习日累加，
  避免长时间停机后出现连续补复习的堆积）。
- stage 达到 6 次即视为已掌握，不再进入复习队列。
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

EBBINGHAUS_INTERVALS: Tuple[int, ...] = (1, 2, 4, 7, 15, 30)
MAX_STAGE = len(EBBINGHAUS_INTERVALS)


def normalize_intervals(raw: Any) -> Tuple[int, ...]:
    """把任务配置里的间隔（天）规整为正整数元组，非法输入回退默认值。"""
    if not raw:
        return EBBINGHAUS_INTERVALS
    if isinstance(raw, str):
        raw = [x for x in raw.replace("，", ",").split(",")]
    try:
        values = tuple(int(x) for x in raw)
    except (TypeError, ValueError):
        return EBBINGHAUS_INTERVALS
    if not values or any(v <= 0 for v in values):
        return EBBINGHAUS_INTERVALS
    return values


def next_review_date(reviewed_on: date, stage: int, intervals: Iterable[int] = EBBINGHAUS_INTERVALS) -> Optional[date]:
    """给出下一次复习日期；stage 为已完成复习次数，超出区间返回 None（已掌握）。"""
    seq = tuple(intervals)
    if stage < 0 or stage >= len(seq):
        return None
    return reviewed_on + timedelta(days=seq[stage])


def stage_label(stage: int) -> str:
    """新学语境：stage 为已完成的复习次数。"""
    return "新学" if stage <= 0 else f"第 {stage} 次复习"


def review_label(stage: int) -> str:
    """复习语境：stage 为已完成的复习次数，本次是第 stage+1 次复习。"""
    return f"第 {stage + 1} 次复习"


def due_rows(rows: List[Dict[str, Any]], today: date) -> List[Dict[str, Any]]:
    """筛出今天到期的复习词，按到期日与阶段升序。"""
    due: List[Dict[str, Any]] = []
    for row in rows:
        if row.get("status") != "learning":
            continue
        raw = row.get("next_review_on") or ""
        try:
            due_on = date.fromisoformat(raw)
        except (ValueError, TypeError):
            continue
        if due_on <= today:
            due.append(dict(row, _due=due_on, _late=(today - due_on).days))
    due.sort(key=lambda r: (r["_due"], int(r.get("stage") or 0), r.get("word", "")))
    return due
