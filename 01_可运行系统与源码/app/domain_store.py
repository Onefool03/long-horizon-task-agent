"""分任务类型的结构化结果写入。

`results.payload_json` 保存完整结果（不可变归档）；这里把同一份结果投影到
weather_daily / news_items / history_events 三张专表，便于按业务维度检索与导出。
写入与结果归档处于同一事务，重复执行按 execution_id 先删后插，保证幂等。
"""
from __future__ import annotations

import json
from typing import Any, Dict, List

from .db import Database, new_id


def clear_for_execution(db: Database, execution_id: str) -> None:
    for table in ("weather_daily", "news_items", "history_events"):
        db.execute(f"DELETE FROM {table} WHERE execution_id = ?", (execution_id,))


def save_domain_rows(db: Database, task: dict, execution_id: str, data: Dict[str, Any], stamp: str) -> None:
    """按任务类型写专表；未知类型直接跳过。"""
    task_type = task.get("type", "")
    task_id = task.get("id", "")
    if task_type == "weather":
        _save_weather(db, task_id, execution_id, data, stamp)
    elif task_type == "news":
        _save_news(db, task_id, execution_id, data, stamp)
    elif task_type == "history":
        _save_history(db, task_id, execution_id, data, stamp)


def _save_weather(db: Database, task_id: str, execution_id: str, data: Dict[str, Any], stamp: str) -> None:
    if not data.get("city"):
        return
    db.execute(
        """INSERT INTO weather_daily
           (id,execution_id,task_id,city,target_date,condition,temp_min,temp_max,
            precipitation_mm,humidity,wind,update_time,source_mode,created_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            new_id("wx"),
            execution_id,
            task_id,
            str(data.get("city", "")),
            str(data.get("date", "")),
            str(data.get("condition", "")),
            _temp_int(data.get("temp_min")),
            _temp_int(data.get("temp_max")),
            _temp_int(data.get("precipitation_mm")) or 0,
            _int(data.get("humidity")),
            str(data.get("wind", "")),
            str(data.get("update_time", "")),
            str(data.get("source_mode", "mock")),
            stamp,
        ),
    )


def _save_news(db: Database, task_id: str, execution_id: str, data: Dict[str, Any], stamp: str) -> None:
    topic = str(data.get("topic", ""))
    for idx, item in enumerate(data.get("items", [])):
        db.execute(
            """INSERT INTO news_items
               (id,execution_id,task_id,topic,item_index,title,publisher,published_at,url,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                new_id("news"),
                execution_id,
                task_id,
                topic,
                idx,
                str(item.get("title", "")),
                str(item.get("publisher", "")),
                str(item.get("published_at", "")),
                str(item.get("url", "")),
                stamp,
            ),
        )


def _save_history(db: Database, task_id: str, execution_id: str, data: Dict[str, Any], stamp: str) -> None:
    month_day = str(data.get("matched_month_day") or data.get("month_day") or "")
    coverage = str(data.get("coverage", "exact"))
    for item in data.get("items", []):
        db.execute(
            """INSERT OR IGNORE INTO history_events
               (id,execution_id,task_id,month_day,event_year,title,detail,category,coverage,url,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (
                new_id("hist"),
                execution_id,
                task_id,
                month_day,
                _int(item.get("year")),
                str(item.get("title", "")),
                str(item.get("detail", "")),
                str(item.get("category", "")),
                coverage,
                f"https://history.example.edu.cn/{month_day}/{item.get('year')}",
                stamp,
            ),
        )


def _int(value: Any):
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _temp_int(value: Any):
    """温度/降水量四舍五入到整数（weather_daily 的温度、降水列是 INTEGER）。"""
    if value is None or value == "":
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def summarize(db: Database) -> Dict[str, int]:
    """返回三张专表的行数，供统计与自检使用。"""
    return {
        table: db.one(f"SELECT COUNT(*) c FROM {table}")["c"]
        for table in ("weather_daily", "news_items", "history_events")
    }
