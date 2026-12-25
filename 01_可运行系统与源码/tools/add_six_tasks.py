"""向 data/app.db 补齐 6 个任务（T05–T10），使任务总数达到 10 个。

设计依据见 D:/Deepseek/毕业设计/论文规划参考/补充任务设计_6个任务.md。
全部复用系统已有适配器，字段与 app/adapters/* 的实际 source_config 对齐。
幂等：按任务名去重，重复执行不会重复建任务。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("GRAD_DB_PATH", str(ROOT / "data" / "app.db"))
sys.path.insert(0, str(ROOT))

from app.db import get_db, new_id  # noqa: E402
from app.service import create_task, list_tasks  # noqa: E402
from app.timeutil import fmt, now  # noqa: E402

db = get_db()
existing_names = {t["name"] for t in list_tasks(db)}


def _ensure_conversation(db, title: str) -> str:
    """确保存在一个指定标题的共享固定对话，返回其 id。"""
    row = db.one("SELECT id FROM conversations WHERE title = ?", (title,))
    if row:
        return row["id"]
    conv_id = new_id("conv")
    db.execute(
        "INSERT INTO conversations(id,title,mode,created_at,summary) VALUES(?,?,?,?,?)",
        (conv_id, title, "fixed", fmt(now()), ""),
    )
    return conv_id


# 共享对话：
#  - T05/T07 共享「固定对话-学习助手」
#  - T09 复用已有英语对话（标题为「固定对话-英语单词」）
shared_study_conv = _ensure_conversation(db, "固定对话-学习助手")
english_conv = db.one(
    "SELECT id FROM conversations WHERE title = ?",
    ("固定对话-英语单词",),
)
english_conv_id = english_conv["id"] if english_conv else _ensure_conversation(
    db, "固定对话-英语单词"
)

NEW_TASKS = [
    {
        "name": "课程群作业检查",
        "type": "homework",
        "instruction": "检查群内新增教师消息，提取课程、作业内容与截止时间并按 source_message_id 去重；字段缺失时原样列出，不编造。",
        "time_of_day": "22:00",
        "repeat_type": "weekly",
        "weekdays": "1,2,3,4,5",  # 周一至周五
        "start_date": "2026-12-12",
        "end_date": "2099-12-31",
        "conversation_mode": "fixed",
        "conversation_id": shared_study_conv,
        "misfire_policy": "merge",
        "max_retries": 2,
        "timeout_seconds": 60,
        "source_config": {
            "source": "import",
            "source_file": "data/group_messages.json",
            "teacher_names": ["王老师", "李老师", "张老师"],
        },
    },
    {
        "name": "每周新闻简报",
        "type": "news",
        "instruction": "汇总本周国内新闻，按 URL 去重，生成带来源、发布时间与原文链接的一周要闻简报。",
        "time_of_day": "20:00",
        "repeat_type": "weekly",
        "weekdays": "7",  # 周日
        "start_date": "2026-12-12",
        "end_date": "2099-12-31",
        "conversation_mode": "new",
        "misfire_policy": "skip",
        "max_retries": 2,
        "timeout_seconds": 90,
        "source_config": {
            "source": "mock",
            "topic": "国内新闻",
            "max_items": 5,
            "lookback_days": 7,
        },
    },
    {
        "name": "月度天气回顾",
        "type": "weather",
        "instruction": "查询合肥当月天气数据，生成月度天气趋势回顾与出行建议。",
        "time_of_day": "08:30",
        "repeat_type": "monthly",
        "month_day": 1,
        "start_date": "2026-12-12",
        "end_date": "2099-12-31",
        "conversation_mode": "fixed",
        "conversation_id": shared_study_conv,
        "misfire_policy": "merge",
        "max_retries": 1,
        "timeout_seconds": 60,
        "source_config": {
            "source": "mock",
            "city": "合肥",
            "date_mode": "today",
        },
    },
    {
        "name": "历史上的今天·周末版",
        "type": "history",
        "instruction": "查询今天的历史事件，给出年份、事件与简要背景；未收录日期回退到最近日期并如实标注。",
        "time_of_day": "09:00",
        "repeat_type": "weekly",
        "weekdays": "6",  # 周六
        "start_date": "2026-12-12",
        "end_date": "2099-12-31",
        "conversation_mode": "new",
        "misfire_policy": "skip",
        "max_retries": 1,
        "timeout_seconds": 60,
        "source_config": {
            "source": "fixture",
            "fixture_file": "data/history_fixture.json",
            "max_items": 3,
            "fallback": "nearest",
        },
    },
    {
        "name": "英语单词周测",
        "type": "english",
        "instruction": "从词库抽取本周单词生成小测验并记录答题反馈；采用抽查模式，不影响每日艾宾浩斯学习计划。",
        "time_of_day": "21:00",
        "repeat_type": "weekly",
        "weekdays": "7",  # 周日
        "start_date": "2026-12-12",
        "end_date": "2099-12-31",
        "conversation_mode": "fixed",
        "conversation_id": english_conv_id,
        "misfire_policy": "manual",
        "max_retries": 2,
        "timeout_seconds": 90,
        "source_config": {
            "source": "word_bank",
            "source_file": "data/word_bank.json",
            "mode": "legacy",
            "word_count": 10,
            "quiz": True,
        },
    },
    {
        "name": "答辩日单次天气提醒",
        "type": "weather",
        "instruction": "查询答辩当日天气，生成出行提示。",
        "time_of_day": "07:00",
        "repeat_type": "once",
        "start_date": "2027-05-20",
        "end_date": "2027-05-20",
        "conversation_mode": "new",
        "misfire_policy": "skip",
        "max_retries": 2,
        "timeout_seconds": 60,
        "source_config": {
            "source": "mock",
            "city": "合肥",
            "date_mode": "today",
        },
    },
]

created = []
skipped = []
for payload in NEW_TASKS:
    if payload["name"] in existing_names:
        skipped.append(payload["name"])
        continue
    t = create_task(db, payload)
    created.append(t["name"])

total = len(list_tasks(db))
print(f"导入完成：任务总数 {total} 个；本次新增 {len(created)} 个，跳过已存在 {len(skipped)} 个。")
for name in created:
    print("  +", name)
for name in skipped:
    print("  = 已存在跳过", name)

# 打印最终任务清单核对
print("\n=== 当前全部任务 ===")
for t in list_tasks(db):
    print(
        f"{t['name']} | {t['type']} | {t['repeat_type']} | {t['time_of_day']} "
        f"| {t['conversation_mode']} | {t['status']} | next={t['next_run_at']}"
    )
