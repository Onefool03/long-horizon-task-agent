"""时区与重复计划计算：默认 Asia/Shanghai，支持一次性/每小时/天/周/月。"""
from __future__ import annotations

import calendar
from datetime import date, datetime, time, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from .config import CONFIG

TZ = ZoneInfo(CONFIG.get("timezone", "Asia/Shanghai"))


def now() -> datetime:
    return datetime.now(TZ)


def parse(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=TZ)
    dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=TZ)


def fmt(value: datetime) -> str:
    return parse(value).astimezone(TZ).isoformat(timespec="seconds")


def today() -> date:
    return now().date()


def combine(d: date, hhmm: str) -> datetime:
    hour, minute = (int(x) for x in hhmm.split(":")[:2])
    return datetime.combine(d, time(hour=hour, minute=minute), tzinfo=TZ)


def parse_weekdays(raw: str) -> set[int]:
    """ISO 星期：1=周一 ... 7=周日。空值表示每天。"""
    if not raw:
        return set()
    return {int(x) for x in raw.replace("，", ",").split(",") if x.strip().isdigit()}


def _last_day(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def _next_month(year: int, month: int) -> tuple[int, int]:
    return (year + 1, 1) if month == 12 else (year, month + 1)


def compute_next_run(task: dict, after: datetime | str) -> Optional[datetime]:
    """返回严格晚于 after 的下一次执行时刻；到期后返回 None。"""
    after_dt = parse(after)
    start = date.fromisoformat(task["start_date"])
    end = date.fromisoformat(task["end_date"])
    if start > end:
        return None

    repeat = task.get("repeat_type", "daily")
    hhmm = task.get("time_of_day", "07:30")

    if repeat == "once":
        candidate = combine(start, hhmm)
        return candidate if candidate > after_dt and start <= end else None

    if after_dt.date() > end:
        return None
    cursor = max(start, after_dt.date())

    if repeat == "daily":
        d = cursor
        while d <= end:
            candidate = combine(d, hhmm)
            if candidate > after_dt:
                return candidate
            d += timedelta(days=1)
        return None

    if repeat == "hourly":
        # time_of_day 的“时”仅作创建时的默认值，实际按“分”每小时重复。
        # 例如 time_of_day=08:00、now=08:31 => 下一次 09:00。
        minute = int(hhmm.split(":")[1]) if ":" in hhmm else 0
        candidate = after_dt.replace(minute=minute, second=0, microsecond=0)
        if candidate <= after_dt:
            candidate += timedelta(hours=1)
        earliest = combine(start, hhmm)
        if candidate < earliest:
            candidate = earliest
        if candidate.date() > end:
            return None
        return candidate

    if repeat == "weekly":
        weekdays = parse_weekdays(task.get("weekdays", ""))
        if not weekdays:
            weekdays = {1, 2, 3, 4, 5, 6, 7}
        d = cursor
        while d <= end:
            if d.isoweekday() in weekdays:
                candidate = combine(d, hhmm)
                if candidate > after_dt:
                    return candidate
            d += timedelta(days=1)
        return None

    if repeat == "monthly":
        day = int(task.get("month_day") or 1)
        y, m = cursor.year, cursor.month
        while date(y, m, 1) <= end:
            d = date(y, m, min(day, _last_day(y, m)))
            if d >= cursor and d <= end:
                candidate = combine(d, hhmm)
                if candidate > after_dt:
                    return candidate
            y, m = _next_month(y, m)
        return None

    raise ValueError(f"未知重复类型: {repeat}")


def describe_repeat(task: dict) -> str:
    repeat = task.get("repeat_type", "daily")
    if repeat == "once":
        return "一次性"
    if repeat == "daily":
        return "每天"
    if repeat == "hourly":
        minute = int(str(task.get("time_of_day") or "00:00").split(":")[1])
        return "每小时" if minute == 0 else f"每小时第{minute:02d}分"
    if repeat == "weekly":
        names = ["一", "二", "三", "四", "五", "六", "日"]
        days = parse_weekdays(task.get("weekdays", ""))
        if not days or days == set(range(1, 8)):
            return "每周每天"
        return "每周" + "、".join(names[d - 1] for d in sorted(days))
    if repeat == "monthly":
        return f"每月{int(task.get('month_day') or 1)}日"
    return repeat
